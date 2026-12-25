"""报名页填写逻辑：识别题目 -> 按规则出计划 -> 填写 -> 校验 -> 提交。"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import features
import fill_js
import qqdocs_js
from cdp import Browser, CDPError

PUNCT = re.compile(r"[\s？?：:*＊·、,，。.()（）\[\]【】]")
TIME_RE = re.compile(
    r"(\d{1,2})\s*[月.\-/]\s*(\d{1,2})\s*[日号]?\s*.{0,8}?"
    r"(\d{1,2})\s*[:：]\s*(\d{2})\s*[-–—~～至到]\s*(\d{1,2})\s*[:：]\s*(\d{2})"
)
POINT_RE = re.compile(
    r"(\d{1,2})\s*[月.\-/]\s*(\d{1,2})\s*[日号]?.{0,10}?(\d{1,2})\s*[:：]\s*(\d{2})"
)


def parse_point(s: str, ref: date | None = None) -> datetime | None:
    """解析 "12月5日（周六）8:35" 这种只有一个时刻的写法。"""
    m = POINT_RE.search(s or "")
    if not m:
        return None
    mon, day, hh, mm = (int(x) for x in m.groups())
    ref = ref or date.today()
    year = ref.year + (1 if mon < ref.month - 6 else -1 if mon > ref.month + 6 else 0)
    try:
        return datetime(year, mon, day, hh, mm)
    except ValueError:
        return None


def norm(s: str) -> str:
    return PUNCT.sub("", s or "").lower()


@dataclass
class FillResult:
    status: str                 # ok / submitted / needs-choice / failed / not-open
    url: str = ""
    platform: str = "wjx"
    questions: list = field(default_factory=list)
    plan: list = field(default_factory=list)
    unresolved: list = field(default_factory=list)
    verify: dict = field(default_factory=dict)
    message: str = ""
    timings: dict = field(default_factory=dict)

    def to_dict(self):
        return {
            "status": self.status,
            "url": self.url,
            "questions": self.questions,
            "plan": self.plan,
            "unresolved": self.unresolved,
            "verify": self.verify,
            "message": self.message,
            "timings": self.timings,
        }


# ---------------- 规则匹配 ----------------

# 仅为用户已有的对应规则补充题名，不提供任何默认个人答案。
QUESTION_ALIASES = (
    ("姓名", "名字", "真实姓名", "报名人姓名", "志愿者姓名"),
    ("学号", "学生编号", "学生证号", "学生证号码", "校园学号"),
    ("手机", "手机号码", "手机号", "联系电话", "电话号码", "联系号码", "联络电话"),
    ("QQ号", "QQ号码", "QQ账号", "QQ账户", "QQ联系方式", "腾讯QQ号"),
    ("学院", "书院", "院系", "院系名称", "所属院系", "所在院系", "所属院部"),
    ("班级", "行政班", "所在班", "所属班", "班别", "班号"),
    ("政治面貌", "政治身份", "政治面目", "党团身份"),
    ("性别", "本人性别", "生理性别"),
)
TIME_ALIASES = ("活动时间", "时间段", "服务时间", "活动日期", "可参与时段", "可参加时段",
                "可参与时间", "可参加时间", "志愿服务时段", "报名时段", "服务场次")
OTHER_PEOPLE = ("紧急联系人", "应急联系人", "紧急联系", "应急联系", "家长", "监护人",
                "辅导员", "负责人", "组长", "队长", "推荐人", "室友", "其他成员", "他人",
                "团队名称", "团队名字", "队伍名称", "队伍名字")


def match_rule(label: str, rules: list, *, strict=False) -> dict | None:
    nl = norm(label)
    best = None
    for r in rules:
        keywords = r.get("match", [])
        normalized = [norm(keyword) for keyword in keywords]
        personal = next((group for group in QUESTION_ALIASES if any(norm(alias) in normalized for alias in group)), ())
        if personal and any(term in nl for term in OTHER_PEOPLE):
            continue
        if strict:
            if any(features.label(label) == features.label(keyword) for keyword in keywords):
                return r
            continue
        if r.get("type") == "timeslot":
            normalized.extend(map(norm, TIME_ALIASES))
        else:
            normalized.extend(map(norm, personal))
        for nk in normalized:
            if nk and nk in nl:
                score = len(nk)
                if best is None or score > best[0]:
                    best = (score, r)
    return best[1] if best else None


# ---------------- 空闲时间 ----------------

def _hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def slot_datetime(option: str, ref: date | None = None) -> tuple[datetime, datetime] | None:
    """把 "12月5日（周六）9:00-11:00" 解析成起止时间。"""
    m = TIME_RE.search(option or "")
    if not m:
        return None
    mon, day, h1, m1, h2, m2 = (int(x) for x in m.groups())
    ref = ref or date.today()
    year = ref.year + (1 if mon < ref.month - 6 else -1 if mon > ref.month + 6 else 0)
    try:
        start = datetime(year, mon, day, h1, m1)
        end = datetime(year, mon, day, h2, m2)
    except ValueError:
        return None
    if end <= start:
        return None
    return start, end


def is_available(start: datetime, end: datetime, avail: dict) -> bool:
    avail = avail or {}
    weekly = avail.get("weekly") or []
    exclude = avail.get("exclude_dates") or []
    allowed = avail.get("allowed_dates") or []
    if not weekly and not exclude and not allowed:
        return True                      # 没配置空闲时间 = 不做限制
    day_str = start.strftime("%Y-%m-%d")
    if day_str in exclude:
        return False
    if allowed and day_str not in allowed:
        return False
    # python weekday: 周一=0；配置里用 1=周一 ... 7=周日
    if not weekly:
        return True
    wd = start.isoweekday()
    s, e = start.hour * 60 + start.minute, end.hour * 60 + end.minute
    for w in weekly:
        if wd not in (w.get("days") or []):
            continue
        for rng in w.get("ranges") or []:
            if s >= _hm(rng[0]) and e <= _hm(rng[1]):
                return True
    return False


def pick_timeslot(options: list, avail: dict) -> str | None:
    """在可选项里挑最早且落在空闲规则内的时段。"""
    scored = []
    for op in options:
        parsed = slot_datetime(op)
        if not parsed:
            continue
        start, end = parsed
        if is_available(start, end, avail):
            scored.append((start, op))
    if not scored:
        return None
    scored.sort(key=lambda x: x[0])
    return scored[0][1]


def judge_window(fields: dict, avail: dict | None) -> tuple[bool, str]:
    """这条志愿是否和我的时间冲突。返回 (能不能填, 说明)。"""
    avail = avail or {}
    win = activity_window(fields, int(avail.get("travel_minutes", 25)))
    if win is None:
        return True, "消息里没有可解析的时间，交给人判断"
    s, e = win
    if e < datetime.now():
        return False, f"活动已经结束了（{e:%m-%d %H:%M}），是旧消息，不处理"
    if not (avail.get("weekly") or avail.get("exclude_dates") or avail.get("allowed_dates")):
        return True, "空闲时间未配置（当前不限制）"
    if is_available(s, e, avail):
        return True, f"{s:%m-%d %H:%M}~{e:%m-%d %H:%M} 在你空闲范围内"
    return False, f"{s:%m-%d %H:%M}~{e:%m-%d %H:%M} 和你的课/安排冲突"


def activity_window(fields: dict, travel_minutes: int = 20):
    """占用的完整时间窗：集合时间（含路上缓冲）→ 活动结束。解析不出来返回 None。"""
    when = (fields.get("time") or "").strip()
    meet = (fields.get("meet_time") or "").strip()
    span = slot_datetime(when) if when else None
    meet_dt = parse_point(meet) if meet else None
    start = meet_dt or (span[0] if span else None)
    if span:
        end = span[1]
    elif meet_dt:
        end = meet_dt + timedelta(hours=2)
    else:
        return None
    if start is None:
        return None
    return start - timedelta(minutes=travel_minutes), end


def appearance_requirement(label):
    text = re.sub(r"[\W_]+", "", label)
    return bool(re.fullmatch(r"\d*(?:您|你)?是否符合活动要求不得染非主流发色穿着正式得体言行文明有素", text))


def build_plan(questions: list, rules: list, avail: dict | None = None, extensions=(), strict=False):
    plan, unresolved = [], []
    for q in questions:
        custom=features.question(extensions,dict(q,availability=avail or {}))
        if custom is not None:
            if custom:
                plan.extend(custom)
            else:
                unresolved.append({"i":q["i"],"label":q["label"],"why":"自定义规则要求核对或无法唯一匹配"})
            continue
        if (avail or {}).get("appearance") and appearance_requirement(q["label"]):
            yes = [o for o in q["options"] if o.strip() == "能"]
            if len(yes) == 1:
                plan.append({"i": q["i"], "kind": "choice", "value": yes[0]})
            elif not q["options"] and q.get("textInput"):
                plan.append({"i": q["i"], "kind": "text", "value": "能"})
            else:
                unresolved.append({"i": q["i"], "label": q["label"], "why": "没有唯一的“能”选项，请核对"})
            continue
        rule = match_rule(q["label"], rules, strict=strict)
        kind = (rule or {}).get("type", "")
        if rule is None:
            # 只有一个选项的题（如「注意：…… ○ 已确认」）没有可选项差异，一律直接选上
            if len(q["options"]) == 1 and q["options"][0].strip():
                plan.append({"i": q["i"], "kind": "choice", "value": q["options"][0],
                             "auto": "single"})
                continue
            if q.get("required"):
                unresolved.append({"i": q["i"], "label": q["label"], "why": "无匹配规则"})
            continue
        if kind == "timeslot" or (kind == "auto" and q["options"]):
            chosen = pick_timeslot(q["options"], avail or {})
            if chosen:
                plan.append({"i": q["i"], "kind": "choice", "value": chosen})
            else:
                unresolved.append({"i": q["i"], "label": q["label"], "why": "没有空的时段",
                                   "options": q["options"]})
            continue
        if q["options"]:
            opts = q["options"]
            v = rule.get("value", "")
            nv = norm(v)
            exact = [o for o in opts if norm(o) == nv]
            if strict and (len(exact)!=1 or features.compact(exact[0])!=features.compact(v)):
                unresolved.append({"i":q["i"],"label":q["label"],"why":"选项未精确匹配"})
                continue
            if exact:
                hit = exact[0]
            else:
                cands = [o for o in opts if nv and (nv in norm(o) or norm(o) in nv)]
                if strict:
                    cands=[]
                if len(cands) > 1:
                    # 有几个选项都像，绝不猜
                    unresolved.append({
                        "i": q["i"], "label": q["label"],
                        "why": f"{len(cands)} 个选项都像「{v}」，不猜",
                        "candidates": cands, "options": opts})
                    continue
                hit = cands[0] if cands else None
            if hit:
                plan.append({"i": q["i"], "kind": "choice", "value": hit})
            else:
                unresolved.append({"i": q["i"], "label": q["label"], "why": f"选项里没有 {v}",
                                   "options": opts})
            continue
        plan.append({"i": q["i"], "kind": "text", "value": rule.get("value", "")})
    return plan, unresolved


def _coords_of(browser, i: int, selector_chain: str):
    """先滚到可视区，再取第 i 题里某元素的屏幕坐标。"""
    scroll_js = ("(function(){var q=document.querySelectorAll('.question')[%d];"
                 "if(!q) return false;var el=q.querySelector('%s');if(!el) return false;"
                 "el.scrollIntoView({block:'center'});return true;})()"
                 % (i, selector_chain))
    if not browser.eval(scroll_js):
        return None
    time.sleep(0.12)
    js = ("(function(){var q=document.querySelectorAll('.question')[%d];"
          "if(!q) return null;var el=q.querySelector('%s');if(!el) return null;"
          "var r=el.getBoundingClientRect();"
          "return [r.left+r.width/2, r.top+r.height/2];})()"
          % (i, selector_chain))
    return browser.eval(js)


def _fill_qqdocs_real(browser, questions, plan):
    """腾讯文档这类前端框架表单：真实鼠标点击 + 真实输入，不依赖内部结构。"""
    filled, missed, errors = [], [], []
    for item in plan:
        i = item["i"]
        try:
            if item["kind"] == "text":
                c = _coords_of(browser, i, ".form-simple-main") or \
                    _coords_of(browser, i, ".question-content")
                if not c:
                    missed.append(f"{i}:no-input")
                    continue
                ready_js = (
                    "(function(){var q=document.querySelectorAll('.question')[%d];"
                    "var a=document.activeElement;if(!q||!a) return false;"
                    "var tag=(a.tagName||'').toLowerCase();"
                    "var okTag=(tag==='textarea'||tag==='input'||a.isContentEditable);"
                    "return okTag && q.contains(a);})()" % i)
                browser.click_xy(c[0], c[1])
                if not browser.wait_for(ready_js, timeout=1.5, interval=0.02):
                    # 没出现编辑框，可能坐标偏了，再点一次
                    c = _coords_of(browser, i, ".form-simple-main") or c
                    browser.click_xy(c[0], c[1])
                    if not browser.wait_for(ready_js, timeout=1.5, interval=0.02):
                        missed.append(f"{i}:no-focus")
                        continue
                browser.insert_text(item["value"])
                time.sleep(0.05)
                browser.press("Tab", 9)
                time.sleep(0.08)
                filled.append(f"{i}:text")
            else:
                nv = norm(item["value"])
                # 只点最内层的选项文字节点：父容器 innerText 相同，点父容器不会触发选中
                sel = ("(function(){var q=document.querySelectorAll('.question')[%d];"
                       "var os=q.querySelectorAll('.form-choice-option-text-content');"
                       "if(!os.length) os=q.querySelectorAll('label');"
                       "for(var k=0;k<os.length;k++){"
                       "if((os[k].innerText||'').replace(/\\s/g,'')===%s){os[k].click();return 1;}}"
                       "return 0;})()" % (i, json.dumps(nv)))
                selected = ("(function(){var q=document.querySelectorAll('.question')[%d];"
                            "return !!(q && q.querySelector('.selected,[aria-checked=true],.checked'));})()"
                            % i)
                browser.eval(sel)
                time.sleep(0.1)
                if not browser.eval(selected):
                    # 找不到正确选项时交给本人，不点默认第一项。
                    time.sleep(0.12)
                if not browser.eval(selected):
                    missed.append(f"{i}:choice")
                    continue
                filled.append(f"{i}:choice:{item['value']}")
        except Exception as e:
            errors.append(f"{i}:{e}")
    return filled, missed, errors


# ---------------- 执行 ----------------

def fill_form(browser: Browser, url: str, rules: list, avail: dict | None,
              submit: bool = False, dry_run: bool = False,
              question_timeout: float = 8.0, platform: str = "auto", extensions=(), strict=False, direct_token=None) -> FillResult:
    t = {}
    res = FillResult(status="failed", url=url)
    if platform == "auto":
        platform = "qqdocs" if "docs.qq.com/form" in url else "wjx"
    res.platform = platform
    js = qqdocs_js if platform == "qqdocs" else fill_js

    t0 = time.perf_counter()
    browser.navigate(url)
    state = None
    deadline = time.time() + question_timeout
    step = 0.03
    while time.time() < deadline:
        try:
            state = browser.eval(js.READY_JS, timeout=2.0)
        except CDPError:
            state = None
        if state:
            break
        time.sleep(step)
    t["load"] = round((time.perf_counter() - t0) * 1000, 1)
    if state != "ready":
        fail = browser.eval(js.FAIL_JS) or ""
        res.status = "not-open"
        res.message = f"报名页没有题目（{fail or '可能已满/已停止'}）"
        res.timings = t
        return res

    t0 = time.perf_counter()
    from urllib.parse import urlsplit
    origin = urlsplit(url)
    actual = urlsplit(browser.eval("location.href"))
    safe = actual.scheme == "https" and actual.hostname in (
        {"docs.qq.com"} if platform=="qqdocs" else {"v.wjx.cn","www.wjx.cn"})
    if not safe and not (origin.hostname=="127.0.0.1" and actual.netloc==origin.netloc and dry_run):
        res.message = "跳转到了未支持的域名，已停止填写"
        return res
    if direct_token:
        if actual.scheme!="https" or features.identity(url)!=features.identity(actual.geturl()):
            res.message="活动链接发生变化，已停止直接填写"
            return res
        browser.eval("window.__volunteerDirect="+json.dumps(direct_token))
    if platform == "wjx":
        # 上次残留的草稿弹窗「是否继续上次回答」会挡住填写与提交，先点“取消”按当前信息重填
        try:
            if browser.eval(fill_js.DISMISS_DRAFT_JS, timeout=2.0) == "cancelled":
                time.sleep(0.25)
        except CDPError:
            pass
    questions = json.loads(browser.eval(js.DESCRIBE_JS))
    t["describe"] = round((time.perf_counter() - t0) * 1000, 1)
    res.questions = questions

    plan, unresolved = build_plan(questions, rules, avail, extensions, strict)
    res.plan, res.unresolved = plan, unresolved
    if unresolved and not plan:
        res.status = "needs-choice"
        res.message = "有必答题无法自动作答：" + "; ".join(
            f"{u['label']}({u['why']})" for u in unresolved)
        res.timings = t
        return res

    t0 = time.perf_counter()
    if platform == "qqdocs":
        filled, missed, errors = _fill_qqdocs_real(browser, questions, plan)
        applied = {"filled": filled, "missed": missed, "errors": errors}
    else:
        applied = json.loads(browser.eval(
            js.APPLY_JS_TEMPLATE.replace("__PLAN__", json.dumps(plan, ensure_ascii=False))))
    t["apply"] = round((time.perf_counter() - t0) * 1000, 1)
    if applied.get("missed") or applied.get("errors"):
        res.status = "failed"
        res.message = f"填写异常 missed={applied.get('missed')} errors={applied.get('errors')}"
        res.timings = t
        return res

    t0 = time.perf_counter()
    res.verify = json.loads(browser.eval(js.VERIFY_JS))
    t["verify"] = round((time.perf_counter() - t0) * 1000, 1)
    empties = [q["label"] for q in questions
               if q.get("required") and res.verify.get(str(q["i"])) != "ok"]
    if empties and not unresolved:
        res.status = "failed"
        res.message = "填完仍有必答题为空：" + "、".join(empties)
        res.timings = t
        return res

    if unresolved:
        # 能填的已经填好，剩下需要人选的项留在页面上不动
        res.status = "needs-choice"
        res.message = "已填好其余项，这些需要你自己选：" + "; ".join(
            f"{u['label']}({u['why']})" for u in unresolved)
        res.timings = t
        return res

    if dry_run or not submit:
        res.status = "ok"
        res.message = "已填写，未提交"
        res.timings = t
        return res

    t0 = time.perf_counter()
    sub = json.loads(browser.eval(js.SUBMIT_JS))
    if not sub.get("ok"):
        res.status = "failed"
        res.message = sub.get("reason", "无法提交")
        browser.ensure_visible()
        res.timings = t
        return res
    done = _wait_submit(browser, js)
    if done is None:
        res.status, res.message = "unconfirmed", "请在浏览器中手动完成验证，尚未确认成功"
        return res
    t["submit"] = round((time.perf_counter() - t0) * 1000, 1)
    if done:
        res.status = "submitted"
        res.message = "提交成功"
    else:
        fail = browser.eval(js.FAIL_JS) or ""
        res.status = "unconfirmed" if not fail else "not-open"
        res.message = f"已点提交，未确认成功页（{fail or '未知'}）"
    res.timings = t
    return res


def submit_now(browser: Browser, platform: str = "wjx") -> dict:
    """对当前页面直接点提交（用于手机上回 '1' 之后）。"""
    js = qqdocs_js if platform == "qqdocs" else fill_js
    out = {"clicked": False, "confirmed": False, "message": ""}
    sub = json.loads(browser.eval(js.SUBMIT_JS))
    out["clicked"] = bool(sub.get("ok"))
    if not out["clicked"]:
        out["message"] = sub.get("reason", "无法提交")
        browser.ensure_visible()
        return out
    state = _wait_submit(browser, js)
    if state is None:
        out["message"] = "请在浏览器中手动完成验证，尚未确认成功"
        return out
    out["confirmed"] = state
    if not out["confirmed"]:
        fail = browser.eval(js.FAIL_JS) or ""
        out["message"] = f"点了提交但没看到成功页（{fail or '未知'}）"
    else:
        out["message"] = "提交成功"
    return out

def _wait_submit(browser, js):
    if js is not fill_js:
        return browser.wait_for(js.SUCCESS_JS, timeout=10.0, interval=0.05)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            if browser.eval(js.SUCCESS_JS, timeout=2):
                return True
            if browser.eval(js.VERIFICATION_JS, timeout=2):
                browser.ensure_visible()
                return None
        except Exception:
            pass  # 提交后导航可能暂时销毁页面上下文
        time.sleep(.12)
    browser.ensure_visible()
    return False
