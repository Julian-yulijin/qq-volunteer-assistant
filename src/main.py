"""QQ 志愿报名助手 —— 命令行入口。

用法：
  python src/main.py check                 环境自检（QQ 是否可读、Edge/CDP 是否就绪）
  python src/main.py snapshot              打印当前群最后几条消息（验证读取是否正常）
  python src/main.py learn  <url>          抓一次表单结构，输出题目清单（不改任何东西）
  python src/main.py fill   <url>          填一遍（默认不提交）
  python src/main.py watch                主力：盯群 -> 填表 -> 等待确认
  python src/main.py watch --dry-run      同上但只填不提交
  python src/main.py selftest             离线自测（本地仿制页面，不联网）
"""
from __future__ import annotations

from pathlib import Path
import argparse
import secrets
import json
import os
import re
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import consent
import direct
import features
import filler  # noqa: E402
import hotkey  # noqa: E402
import msgparse  # noqa: E402
import notify  # noqa: E402
import popup  # noqa: E402
from cdp import Browser, CDPError  # noqa: E402
from filler import fill_form  # noqa: E402
from qqwatch import QQWatcher  # noqa: E402

CONFIG_PATH = os.path.join(ROOT, "config.json")


def load_config(path: str = CONFIG_PATH) -> dict:
    if not os.path.exists(path):
        raise SystemExit(f"缺少配置文件：{path}（可复制 config.example.json）")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def make_watcher(cfg: dict) -> QQWatcher:
    q = cfg["qq"]
    groups = q.get("groups") or [q["group_name"]]
    w = QQWatcher(groups[0], cfg["link"].get("pattern", "") or
                  r"https?://v\.wjx\.cn/vm/[A-Za-z0-9]+\.aspx",
                  cfg["link"].get("keywords"), extras=groups[1:])
    w.sec_min_interval = float(q.get("secondary_min_interval_s", 1.0))
    return w


def ensure_browser(cfg: dict, headless: bool = False) -> Browser:
    e = cfg.get("edge", {})
    port = int(e.get("port", 9333))
    b = Browser(port=port, profile_dir=os.path.join(ROOT, e.get("profile_dir", ".edge-profile")))
    if Browser.is_running(port):
        b.wait_ready(timeout=5)
    else:
        b.launch(headless=headless)
    b.connect_page()
    if b.window_id() is None:
        print("[浏览器] 当前实例没有窗口，请关闭助手专用 Edge 后重试")
        raise CDPError("关闭助手专用 Edge 后重试，或检查端口占用")
    if cfg.get("edge", {}).get("minimize", True) and not headless:
        b.minimize_window()
    return b


def cmd_check(cfg: dict) -> int:
    ok = True
    w = make_watcher(cfg)
    win = w.window()
    if not win:
        print("[FAIL] 没找到 QQ 窗口，先打开 QQ")
        ok = False
    else:
        print(f"[ OK ] QQ 窗口 hwnd={win.NativeWindowHandle}")
        if w.group_name not in w.current_chat():
            print("[FAIL] 当前会话不是主群，请在 QQ 中打开设置第一行的群")
            ok = False
        if cfg.get("notify",{}).get("enabled") and not w.chat_preview("我的手机"):
            print("[FAIL] 找不到“我的手机”，请改用仅预填或先在 QQ 中显示此会话")
            ok = False
        msgs = w.last_messages(2)
        if msgs and any(len(m.strip(" |")) > 5 for m in msgs):
            print(f"[ OK ] 界面文本可读（最后一条 {len(msgs[-1])} 字）")
            print(f"       群：{w.current_chat() or '（当前不是目标群）'}")
        else:
            print("[FAIL] 能拿到 QQ 窗口但读不到消息文本 —— 请退出 QQ 后点助手的「启动 QQ」"
                  "（缺少 --force-renderer-accessibility）")
            ok = False
    try:
        b = ensure_browser(cfg, headless=True)
        v = b.eval("navigator.userAgent")
        print(f"[ OK ] Edge/调试端口就绪：{v.split(')')[0]})")
        b.shutdown()
    except Exception as e:
        print(f"[FAIL] Edge 调试端口不可用：{e}")
        ok = False
    rules = cfg.get("form", {}).get("rules", [])
    empty = [r for r in rules if not str(r.get("value", "")).strip()
             and r.get("type") != "timeslot" and not r.get("optional")]
    if empty:
        print(f"[WARN] 这些规则还没填值：{', '.join(str(r.get('match')) for r in empty)}")
    print("\n结论：" + ("全部就绪" if ok else "有项目未就绪，见上"))
    return 0 if ok else 1


def cmd_snapshot(cfg: dict) -> int:
    w = make_watcher(cfg)
    print("当前会话：", w.current_chat())
    for i, m in enumerate(w.last_messages(5)):
        print(f"--- 消息 {i + 1} ---\n{m}")
    return 0


def cmd_learn(cfg: dict, url: str) -> int:
    b = ensure_browser(cfg)
    try:
        b.navigate(url)
        if not b.wait_for("document.querySelectorAll('#divQuestion .field').length>0", timeout=8):
            print("页面没有题目（可能已满/已停止）：", url)
            return 2
        qs = json.loads(b.eval(__import__("fill_js").DESCRIBE_JS))
        print(json.dumps(qs, ensure_ascii=False, indent=2))
        return 0
    finally:
        b.close()


def cmd_fill(cfg: dict, url: str, submit: bool) -> int:
    b = ensure_browser(cfg)
    try:
        res = fill_form(b, url, cfg["form"]["rules"], cfg.get("availability"),
                        submit=False, dry_run=True, extensions=cfg.get("features",[]))
        print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
        show_result({}, res, url)
        popup.wait_last(600)          # 命令行模式：等你关掉弹窗再退出
        return 0 if res.status in ("ok", "submitted", "needs-choice") else 2
    finally:
        b.close()


def judge_time(fields: dict, cfg: dict) -> tuple[bool, str]:
    """按"集合时间-路上缓冲 → 活动结束"这段占用时间，判断是否和课表冲突。"""
    return filler.judge_window(fields, cfg.get("availability") or {})


def show_result(fields: dict, res, url: str, hotkey=None):
    if fields.get("title") or fields.get("time"):
        head = msgparse.summary_lines(fields)
    else:
        head = [f"链接：{url}"]
    qmap = {q["i"]: q["label"] for q in res.questions}
    body = [f"已填 {qmap.get(p['i'], p['i'])} = {p['value']}" for p in res.plan]
    body += [f"待你选：{u['label']}" for u in res.unresolved]
    urgent = False
    if res.status == "not-open":
        body.append(f"没有填写：{res.message}")
        hint, urgent = "名额/页面已关闭，这次没抢到。", True
    elif res.status == "failed":
        body.append(res.message)
        hint, urgent = "填写出错，请到浏览器里手动处理。", True
    elif res.status == "needs-choice":
        hint = "其余已填好；带「待你选」的请在浏览器里选完，再点提交。"
    elif res.status == "submitted":
        hint = "已自动提交，请核对报名记录。"
    elif res.status in ("manual","unconfirmed"):
        hint, urgent = res.message, True
    else:
        hint = "已填好，页面没有关闭。请核对信息和时间，按当前模式提示确认。"
    if hotkey:
        hint += f" 核对后按 {hotkey} 提交，手机通知失败时也可使用。"
    print(f"[弹窗请求] {res.status} {hint}")
    return popup.show("志愿报名助手 · " + {"not-open": "没抢到", "failed": "出错",
                                "needs-choice": "等你选", "submitted": "已提交", "manual":"请本人处理","unconfirmed":"结果待核对"}.get(
                                   res.status, "已填好待人确认"),
               head, body, hint=hint, urgent=urgent)


def build_notify_text(fields: dict, res, url: str) -> str:
    title = fields.get("title") or "志愿活动"
    when = fields.get("time") or "（消息里没写）"
    dur = "未知"
    span = filler.slot_datetime(when) if when else None
    if span:
        mins = int((span[1] - span[0]).total_seconds() // 60)
        dur = f"{mins // 60}小时{mins % 60}分" if mins % 60 else f"{mins // 60}小时"
    qmap = {q["i"]: q["label"] for q in getattr(res, "questions", [])}
    filled = "、".join(str(qmap.get(p["i"],p["i"])) for p in getattr(res,"plan",[]))
    needs = [u["label"] for u in (getattr(res, "unresolved", []) or [])]
    parts = [f"【志愿报名助手】{title}", f"时长：{dur}（{when}）"]
    if fields.get("meet_time"):
        parts.append(f"集合：{fields['meet_time']}")
    if fields.get("place"):
        parts.append(f"地点：{fields['place']}")
    if fields.get("count"):
        parts.append(f"名额：{fields['count']}")
    if filled:
        parts.append(f"已填：{filled[:280]}")
    if needs:
        parts.append("⚠需你在浏览器里选：" + "；".join(needs[:5]))
    parts.append("请单独回复 1 提交，单独回复 0 放弃")
    parts.append(url)
    return " ｜ ".join(parts)


def read_reply(w, chat, marker):
    """只接受本次通知后、指定会话中完整的数字消息。无法辨认时不提交。"""
    try:
        if not chat or w.current_chat().strip() != chat:
            return None
        if isinstance(w, QQWatcher):
            items = w._msg_list().GetChildren()[-8:]
            messages = [w._record(item)[2] for item in items]
            w._header = None
        else:
            messages = w.last_messages(8)
        if w.current_chat().strip() != chat:
            return None
        for i, msg in enumerate(messages):
            if marker in msg:
                for reply in messages[i+1:]:
                    if reply.strip() in ("0", "1"):
                        return reply.strip()
                break
    except Exception:
        return None
    return None


def leave_cancelled_form(browser, res):
    """退出本次待确认表单，保留可供下一次填写的专用空白页。"""
    try:
        if not getattr(res, "review_id", None) or browser.target_id != res.review_target:
            return False
        guard = ("location.href === " + json.dumps(res.review_url)
                 + " && window.__volunteerReviewId === " + json.dumps(res.review_id))
        if not browser.eval(guard, timeout=1):
            return False
        browser.navigate("about:blank", timeout=2)
        if browser.wait_for("location.href === 'about:blank'", timeout=1.5):
            browser.minimize_window()
            return True
    except Exception as exc:
        print("[取消] 退出页面失败", type(exc).__name__)
    return False


def wait_phone_confirm(w, browser, cfg: dict, fields: dict, res, url: str,
                       hk: "threading.Event | None" = None) -> dict:
    n = cfg.get("notify", {})
    chat = n.get("chat_name", "我的手机").strip()
    reminders = []
    marker = "确认编号 " + secrets.token_hex(5)
    consent_enabled=n.get("consent_on_one") is True
    notice="回复1将同意本次报名信息收集、问卷星填答者协议及隐私条款 ｜ " if consent_enabled else ""
    text = marker + " ｜ " + notice + build_notify_text(fields, res, url)
    def result(msg, ok=False):
        return {"ok": ok, "msg": msg, "pending": None}

    try:
        start = time.monotonic()
        if hk is not None:
            hk.clear()
        key = n.get("hotkey","F8")
        if hasattr(res, "status"):
            reminders.append(show_result(fields, res, url, hotkey=key if hk is not None else None))
        try:
            sent = bool(chat and w.send_to(chat, text, stay=True))
            detail = getattr(w, "send_error", "") if not sent else ""
        except Exception as exc:
            sent, detail = False, type(exc).__name__
        possible = sent or getattr(w,"enter_sent",False) is True
        if sent:
            w.inbox.finish("QQ会话已出现本次通知")
        else:
            w.inbox.finish("手机通知未确认:" + str(detail))
            hint = f"可按 {key} 确认，或到浏览器手动处理。" if hk is not None else "请到浏览器手动处理。"
            reminders.append(popup.show("志愿报名助手 · 手机通知未确认", [str(detail)], [], hint=hint, urgent=True))
            if not possible and hk is None:
                return result("无法发送，快捷键未注册，未提交")
        timeout = float(n.get("timeout_s", 600))
        # 通知没发出去时手机收不到提醒，别白等整个超时：只留一小段给 F8，避免堵住后面排队的消息
        deadline = start + (timeout if possible else min(timeout, 60.0))
        while time.monotonic() < deadline:
            reply = read_reply(w, chat, marker) if possible else None
            if time.monotonic() >= deadline:
                break
            if reply == "0":
                if hk is not None:
                    hk.clear()
                for reminder in reminders:
                    try:
                        popup.dismiss(reminder)
                    except Exception as exc:
                        print("[取消] 关闭提醒失败", type(exc).__name__)
                w.inbox.finish("回复0已取消")
                w.inbox.cancel_pending(url)
                left = leave_cancelled_form(browser, res)
                return dict(result("你回了 0，已取消，未提交"), cancelled=True, left=left)
            if reply == "1" or (hk is not None and hk.is_set()):
                if hk is not None:
                    hk.clear()
                if not browser.ping():
                    if not browser.revive():
                        return result("浏览器重连失败，未提交")
                if hasattr(res, "review_url") and (
                    browser.target_id != res.review_target or
                    browser.eval("location.href") != res.review_url or
                    browser.eval("window.__volunteerReviewId") != res.review_id
                ):
                    return result("原表单已关闭、刷新或切换，未提交，请手动核对")
                platform=getattr(res,"platform","wjx")
                if consent_enabled:
                    if not getattr(res,"review_id",None):
                        return result("未核实原页面，未提交")
                    r=consent.reply_submit(browser,platform,res)
                else:
                    r=filler.submit_now(browser,platform)
                return dict(result(r["message"],r["confirmed"]),preserve=not r["confirmed"])
            time.sleep(0.25)
        return result("确认超时，脚本未提交")
    finally:
        if cfg.get("qq", {}).get("group_name") and not w.back_to_group():
            print("[WARN] 没能切回群，请手动切回")


def cmd_chats(cfg: dict) -> int:
    w = make_watcher(cfg)
    for line in w.chats():
        print(line)
    return 0


def cmd_notify_test(cfg: dict, text: str) -> int:
    w = make_watcher(cfg)
    chat = cfg.get("notify", {}).get("chat_name", "我的手机")
    ok = w.send_to(chat, text)
    print(("已发送到「%s」：%s" % (chat, text)) if ok else f"通知未确认：{w.send_error}")
    return 0 if ok else 2


def keep_awake_start() -> None:
    """跑 watch 期间禁止系统睡眠（进程级，不动系统设置）。"""
    try:
        import ctypes
        import threading

        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001

        def loop():
            while True:
                try:
                    ctypes.windll.kernel32.SetThreadExecutionState(
                        ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
                except Exception:
                    return
                time.sleep(30)

        threading.Thread(target=loop, daemon=True).start()
        print("[电源] 已开启防睡眠（只在本次运行期间有效）")
    except Exception:
        pass


def platform_of(url: str) -> str:
    from urllib.parse import urlsplit
    try:
        parsed = urlsplit(url)
    except ValueError:
        return "other"
    if parsed.scheme != "https":
        return "other"
    u = parsed.path.lower()
    if parsed.netloc.lower() in ("v.wjx.cn","www.wjx.cn") and u.startswith("/vm/"):
        return "wjx"
    if parsed.netloc.lower()=="docs.qq.com" and u.startswith("/form"):
        return "qqdocs"
    return "other"


def notify_manual(w, cfg: dict, fields: dict, url: str, why: str) -> None:
    """不是问卷星的表单：不自动填，只把时间和链接发到手机，让人自己开。"""
    n = cfg.get("notify", {})
    chat = n.get("chat_name", "我的手机")
    parts = [f"【志愿报名助手·需要你自己填】{fields.get('title') or '志愿活动'}",
             f"时间：{fields.get('time') or '未写'}"]
    if fields.get("meet_time"):
        parts.append(f"集合：{fields['meet_time']}")
    if fields.get("place"):
        parts.append(f"地点：{fields['place']}")
    if fields.get("count"):
        parts.append(f"名额：{fields['count']}")
    parts.append(f"原因：{why}")
    parts.append(url)
    text = " ｜ ".join(parts)
    ok = False
    if n.get("enabled"):
        ok = w.send_to(chat, text, stay=False)
    popup.show("志愿报名助手 · 这个表我填不了", msgparse.summary_lines(fields),
               [f"原因：{why}", f"链接：{url}"],
               hint="已把时间和链接发到你手机，自己去打开填写。" if ok else "自己打开上面的链接填写。",
               urgent=True)


def startup_check(w, browser, cfg: dict) -> list[str]:
    """开工前把已知会"静默失效"的点全查一遍，有问题直接喊出来。"""
    bad = []
    if not w.window():
        bad.append("找不到 QQ 窗口（QQ 可能被关到托盘了，必须留一个窗口）")
    else:
        if w.group_name not in w.current_chat():
            bad.append(f"当前会话不是主群（现在在：{w.current_chat() or '未知'}）")
        if not w.last_messages(1):
            bad.append("读不到群消息（QQ 不是可访问性模式？退出后从助手点「启动 QQ」）")
    try:
        browser.eval("1+1")
        if cfg.get("require_docs_login") and not browser.docs_login_ok():
            bad.append("腾讯文档登录已过期（腾讯文档的招募会填不了）")
    except Exception as e:
        bad.append(f"浏览器调试端口异常：{e}")
    n = cfg.get("notify", {})
    if n.get("enabled"):
        chat = n.get("chat_name", "我的手机")
        if not w.chat_preview(chat):
            bad.append(f"会话列表里找不到「{chat}」，回执消息发不出去")
    for g in [w.group_name] + list(w.extras):
        if not w.chat_preview(g):
            bad.append(f"会话列表里找不到群「{g}」")
    return bad


BROWSER_LOCK = __import__("threading").Lock()


class WatchStatus:
    """仅管理监听状态弹窗，保留独立的报名和回执窗口。"""
    def __init__(self):
        self.warning = self.normal = None
        self.startup_failed = False

    def warn(self, problems=None, *, retry=True):
        popup.dismiss(self.normal)
        self.normal = None
        if self.warning is not None and self.warning.is_alive():
            return
        if problems:
            self.startup_failed = True
        self.warning = popup.show(
            "志愿报名助手 · 开工自检没通过" if problems else "志愿监听异常",
            ["下面这些问题会导致漏抢：", *problems] if problems else
            ["无法持续读取目标群，可能漏掉新招募。", "请检查 QQ 登录和群会话列表。"],
            hint="正在自动复查，恢复后会关闭此提醒。" if retry else "监听已停止，请修复后重新启动。",
            urgent=True, form_button=False)

    def check(self, w, browser, cfg):
        if not w.check_health(self.warn) or self.warning is None:
            return
        if self.startup_failed:
            try:
                with BROWSER_LOCK:
                    if startup_check(w, browser, cfg):
                        return
            except Exception as exc:
                w.inbox.log("自检复查失败", error=type(exc).__name__)
                return
        popup.dismiss(self.warning)
        self.warning = None
        self.startup_failed = False
        w.inbox.log("检测状态正常")
        self.normal = popup.show("志愿报名助手 · 检测状态正常", ["QQ 群消息监听已恢复。"],
                                 hint="正在继续监听新招募。", form_button=False)


def browser_watchdog(browser, stop_event, w=None, cfg=None) -> None:
    """后台保活：连接断了就重连、没有窗口就重开；顺带盯着腾讯文档登录态。"""
    last_docs = 0.0
    alerted = False
    while not stop_event.is_set():
        try:
            with BROWSER_LOCK:
                if not browser.ping() or browser.window_id() is None:
                    time.sleep(.15)
                    if not browser.ping() or browser.window_id() is None:
                        print("[浏览器] 掉线或没有窗口，后台自动重开")
                        browser.revive(headless=False)
                        browser.minimize_window()
        except Exception:
            pass

        if (cfg or {}).get("require_docs_login") and time.time() - last_docs > 300:          # 每 5 分钟查一次腾讯文档登录态
            last_docs = time.time()
            try:
                with BROWSER_LOCK:
                    ok = browser.docs_login_ok()
            except Exception:
                ok = True
            if not ok and not alerted:
                alerted = True
                print("[警告] 腾讯文档登录态已失效，腾讯文档的招募会填不了")
                popup.show("志愿报名助手 · 腾讯文档登录失效",
                           ["腾讯文档的登录已经过期。"],
                           ["问卷星不受影响；腾讯文档的招募会填不进去。",
                            "处理办法：打开最小的那个 Edge 窗口，登录一次腾讯文档。"],
                           hint="登录一次就好，之后长期有效。", urgent=True)
            elif ok:
                alerted = False
        stop_event.wait(20)


def cmd_watch(cfg: dict, submit: bool, once: bool, take_existing: bool = False) -> int:
    rules=features.validate(cfg.get("features",[]))
    direct_mode=submit and features.mode(cfg)=="auto" and not take_existing
    attempted=set()
    q = cfg.get("qq", {})
    interval = max(0.03, int(q.get("poll_interval_ms", 80)) / 1000.0)
    scan = max(1, int(q.get("scan_messages", 4)))
    w = make_watcher(cfg)
    from inbox import Inbox
    w.inbox = Inbox(w.link_re, w.require_kw, Path(ROOT) / "tools")
    b = ensure_browser(cfg)
    print(f"盯着群「{w.group_name}」，轮询 {int(interval * 1000)}ms，按消息编号扫描，"
          f"Ctrl+C 结束。")
    keep_awake_start()
    import threading as _th
    _stop = _th.Event()
    _th.Thread(target=browser_watchdog, args=(b, _stop, w, cfg), daemon=True).start()
    confirm_enabled = features.mode(cfg)=="confirm"
    hk_ev = None
    if confirm_enabled:
        hk_ev, hk_state = hotkey.start(cfg.get("notify", {}).get("hotkey", "F8"))
        time.sleep(0.2)
        if hk_state.get("ok"):
            print(f"[快捷键] {hk_state['name']} = 立即提交（只在等你确认时生效）")
        else:
            hk_ev = None
            print(f"[快捷键] {hk_state['name']} 注册失败（可能被别的程序占了），只能用手机回 1")
    elif direct_mode:
        print("[直接提交] 本次监听将尝试直接报名，无法核实时请在电脑核对。")
    else:
        print("仅预填，不发送手机通知或提交。")
    try:
        if not w.ensure_chat():
            print(f"[WARN] 当前不是目标群，也自动切不过去：{w.current_chat()}")
        status = WatchStatus()
        with BROWSER_LOCK:
            bad = startup_check(w, b, cfg)
        if bad:
            print("\n[开工自检] 发现 %d 个问题，会导致漏抢：" % len(bad))
            for x in bad:
                print("   - " + x)
            status.warn(bad, retry=not (once or direct_mode))
            if once or direct_mode:
                return 5
        else:
            print("[开工自检] QQ 可读、主群/副群/回执会话都在、浏览器就绪")
        w.prime(take_existing)
        last_beat = time.monotonic()
        while True:
            t_poll = time.perf_counter()
            try:
                status.check(w, b, cfg)
                if time.monotonic() - last_beat > 60:
                    last_beat = time.monotonic()
                    w.inbox.log("心跳", healthy=not w.health.failures and status.warning is None,
                                count=w.msg_count(), queued=len(w.inbox.pending))
                url = w.poll(scan) or w.poll_primary_preview(scan) or w.check_secondary(scan)
            except Exception as exc:
                w.inbox.log("读取异常，将自动重试", error=type(exc).__name__)
                w._unread.add(0)
                w.reset_controls()
                time.sleep(1)
                continue
            if url:
                dt = (time.perf_counter() - t_poll) * 1000
                print(f"[{time.strftime('%H:%M:%S')}] 抓到链接（{dt:.0f}ms）")
                fields = msgparse.parse_message(getattr(w, "last_text", "") or "")
                action=features.activity(rules,dict(text=w.last_text,fields=fields,
                    group=w.inbox.current.get("group",0),platform=platform_of(url)))
                if action in ("skip","alert"):
                    w.inbox.finish("规则跳过" if action=="skip" else "规则仅提醒")
                    if action=="alert":
                        popup.show("志愿报名助手 · 仅提醒",msgparse.summary_lines(fields),
                                   [url],hint="按个人规则未打开网页，请手动处理。",urgent=True)
                    features.report(rules,action,fields)
                    if once:return 0
                    continue
                phone=confirm_enabled and action!="review"
                auto=direct_mode and action!="review"
                ok_time, why = judge_time(fields, cfg)
                print(f"           活动时间：{fields.get('time') or '（消息里没有）'} -> {why}")
                if not ok_time:
                    w.inbox.finish("活动已结束" if "结束" in why else "时间冲突")
                    popup.show("志愿报名助手 · 时间不在你空闲范围",
                               msgparse.summary_lines(fields),
                               [f"没有替你填写。链接：{url}"],
                               hint="想抢就自己打开上面的链接。", urgent=True)
                    if once:
                        return 3
                    continue

                plat = platform_of(url)
                if plat not in ("wjx", "qqdocs"):
                    w.inbox.finish("平台不支持自动填表")
                    print(f"           不认识的表单平台（{plat}），只通知不自动填")
                    if phone:
                        notify_manual(w, cfg, fields, url, "不是问卷星/腾讯文档表单，我没法自动填")
                    if once:
                        return 4
                    continue

                t0 = time.perf_counter()
                res = None
                for attempt in (1, 2):
                    try:
                        with BROWSER_LOCK:
                            if not b.ping():
                                print(f"           浏览器连接断了，第 {attempt} 次自愈重连")
                                if not b.revive():
                                    raise CDPError("重连失败")
                            if not b.ensure_visible():
                                print("           浏览器没有可用窗口，重开一个再填")
                                if not b.revive(headless=False):
                                    raise CDPError("浏览器重开失败")
                                b.ensure_visible()
                            try:
                                token=secrets.token_hex(16) if auto else None
                                res = fill_form(b, url, cfg["form"]["rules"],
                                                cfg.get("availability"),submit=False,dry_run=True,
                                                extensions=rules,strict=auto,direct_token=token)
                                if phone and res.status in ("ok", "needs-choice"):
                                    res.review_target = b.target_id
                                    res.review_url = b.eval("location.href")
                                    res.review_id = secrets.token_hex(16)
                                    if b.eval("window.__volunteerReviewId=" + json.dumps(res.review_id)) != res.review_id:
                                        raise CDPError("表单校验未就绪")
                            finally:
                                if phone:
                                    b.minimize_window()
                        break
                    except Exception as e:
                        res = None
                        print(f"           填写失败（第 {attempt} 次）：{e}")
                        if attempt == 2:
                            w.inbox.finish("填表重试失败")
                            traceback.print_exc()
                            notify.alert("失败", f"填写异常：{e}")
                            w.back_to_group()
                            if once:
                                return 1
                            break
                        time.sleep(0.4)
                if res is None:
                    continue
                if auto:
                    with BROWSER_LOCK:
                        direct.attempt(b,res,fields,cfg.get("availability",{}),token,attempted)
                    if res.status=="submitted":
                        w.inbox.finish("确认提交成功",url)
                if not phone or res.status not in ("ok","needs-choice"):
                    features.report(rules,res.status,fields)
                total = (time.perf_counter() - t0) * 1000
                w.inbox.finish("填表结果:" + res.status)
                print(f"耗时：轮询 {dt:.0f}ms + 处理 {total:.0f}ms")
                if res.status not in ("ok", "needs-choice") or not phone:
                    show_result(fields, res, url)
                    w.back_to_group()
                if res.status in ("ok", "needs-choice"):
                    if phone:
                        try:
                            with BROWSER_LOCK:
                                out = wait_phone_confirm(w, b, cfg, fields, res, url, hk=hk_ev)
                        except Exception as exc:
                            out = {"ok": False, "msg": "确认异常，请手动核对：" + type(exc).__name__}
                        if out.get("preserve"):
                            try:
                                with BROWSER_LOCK:
                                    consent.preserve_tab(b)
                                w.inbox.finish("已保留未确认问卷，后续使用新标签")
                            except Exception:
                                popup.show("请核对原问卷",[],[],hint="无法创建新标签，已停止监听。",urgent=True)
                                return 2
                        features.report(rules,"cancelled" if out.get("cancelled") else
                                        "submitted" if out["ok"] else "unconfirmed",fields)
                        if out.get("cancelled"):
                            w.inbox.finish("已退出表单" if out["left"] else "原页面不可确认，保留当前页")
                            if once:
                                return 0
                            continue
                        if out["ok"]:
                            w.inbox.finish("确认提交成功", url)
                        else:
                            reason = next((tag for tag in ("超时", "你回了 0", "无法发送", "重连失败", "确认异常")
                                           if tag in out["msg"]), "提交结果未确认")
                            w.inbox.finish(reason)
                        print(f"[手机回执] {out['msg']}")
                        popup.show("志愿报名助手 · " + ("已提交" if out["ok"] else "还没提交"),
                                   [], [out["msg"]],
                                   hint=out["msg"], urgent=not out["ok"])
                    else:
                        print("[手动] 请在网页上核对后提交。")
                if once:
                    return 0 if res.status in ("ok", "submitted", "needs-choice") else 2
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        b.close()
    return 0


def cmd_selftest() -> int:
    import subprocess
    if not os.path.isfile(os.path.join(ROOT,"tests","test_public.py")):
        print("开发测试仅包含在 GitHub 源码仓库中。普通使用请打开 START.cmd。")
        return 2
    for script in ("test_ai_setup.py","test_features.py","test_public.py", "test_confirm.py", "test_inbox.py", "test_status.py", "test_fill.py","test_consent.py"):
        status = subprocess.call([sys.executable, "-B", os.path.join(ROOT, "tests", script)])
        if status:
            return status
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="QQ 志愿报名助手")
    p.add_argument("--config", default=CONFIG_PATH, help="配置文件路径")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sub.add_parser("snapshot")
    for name in ("learn", "fill"):
        sp = sub.add_parser(name)
        sp.add_argument("url")

    sp = sub.add_parser("watch")
    sp.add_argument("--direct", action="store_true", help="本次允许直接提交，需要设置页同时选择直接提交")
    sp.add_argument("--submit", action="store_true", help="已废弃，监听时忽略")
    sp.add_argument("--dry-run", action="store_true", help="只填表，禁用消息通知与快捷键提交")
    sp.add_argument("--once", action="store_true")
    sp.add_argument("--take-existing", action="store_true",
                    help="连启动前已在群里的历史链接也处理")
    sub.add_parser("selftest")
    sub.add_parser("chats")
    sp = sub.add_parser("notify-test")
    sp.add_argument("text", nargs="?", default="【测试】志愿报名助手消息通道正常")
    a = p.parse_args(argv)

    if a.cmd == "selftest":
        return cmd_selftest()
    cfg = dict(load_config(a.config))
    try:
        features.validate(cfg.get("features",[]))
        selected=features.mode(cfg)
    except ValueError as error:
        p.error(str(error))
    if a.cmd=="watch" and (a.dry_run or a.take_existing or (selected=="auto" and not a.direct)):
        selected="manual"
    cfg["form"]={**cfg.get("form",{}),"mode":selected}
    cfg["notify"]={**cfg.get("notify",{}),"enabled":selected=="confirm"}
    if a.cmd in ("fill","learn") and platform_of(a.url)=="other":
        p.error("仅支持 HTTPS 问卷星或腾讯文档表单链接")
    if a.cmd == "watch" and not cfg.get("qq",{}).get("group_name","").strip():
        p.error("请先填写主群名")
    if ((a.cmd=="watch" and not a.dry_run and cfg.get("notify",{}).get("enabled")) or a.cmd=="notify-test") and cfg.get("notify",{}).get("chat_name")!="我的手机":
        p.error("公开版只对“我的手机”启用回执")
    os.makedirs(os.path.join(ROOT,"tools"),exist_ok=True)
    if a.cmd == "check":
        return cmd_check(cfg)
    if a.cmd == "snapshot":
        return cmd_snapshot(cfg)
    if a.cmd == "chats":
        return cmd_chats(cfg)
    if a.cmd == "notify-test":
        return cmd_notify_test(cfg, a.text)
    if a.cmd == "learn":
        return cmd_learn(cfg, a.url)
    if a.cmd == "fill":
        return cmd_fill(cfg, a.url, False)
    if a.cmd == "watch":
        import msvcrt
        lock=open(os.path.join(ROOT,"tools","listener.tmp"),"a+b")
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            print("此目录已有监听进程。请先关闭原来的监听窗口。")
            lock.close()
            return 2
        if a.dry_run:
            cfg = {**cfg, "notify": {**cfg.get("notify", {}), "enabled": False}}
        if a.submit:
            print("[警告] watch 忽略旧参数 --submit，按报名方式与 --direct 参数执行")
        try:
            return cmd_watch(cfg, submit=selected=="auto", once=a.once, take_existing=a.take_existing)
        finally:
            lock.close()
    return 1


if __name__ == "__main__":
    sys.exit(main())
