"""离线自测：把模拟问卷用本地 HTTP 服务起起来，验证识别+填写+校验逻辑。

不联网、不提交、不碰真实名额。用法：python tests/test_fill.py
"""
from __future__ import annotations

import functools
import http.server
import json
import os
import shutil
import tempfile
import socket
import socketserver
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import cdp  # noqa: E402
import filler  # noqa: E402

REF_DIR = os.path.join(ROOT, "reference")
PAGE = "wjx-form.html"


failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def serve() -> tuple[socketserver.TCPServer, int]:
    class LocalOnly(http.server.SimpleHTTPRequestHandler):
        def end_headers(self):
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; form-action 'none'")
            super().end_headers()

    handler = functools.partial(LocalOnly, directory=REF_DIR)

    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    httpd = Server(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, port


def main() -> int:
    if not os.path.exists(os.path.join(REF_DIR, PAGE)):
        print("缺少 reference/wjx-form.html")
        return 2
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    profile = tempfile.mkdtemp(prefix="qq-form-", dir=os.path.dirname(__file__))

    httpd, hp = serve()
    url = f"http://127.0.0.1:{hp}/{PAGE}"
    print(f"本地页面：{url}")

    b = cdp.Browser(port=port, profile_dir=profile)
    try:
        b.launch(headless=True)
        b.connect_page()
        b.navigate(url)
        if not b.wait_for("document.querySelectorAll('#divQuestion .field').length>0", timeout=15):
            print("页面没有加载出题目")
            return 2
        questions = json.loads(b.eval(__import__("fill_js").DESCRIBE_JS))
        print(f"\n识别到 {len(questions)} 题：")
        for q in questions:
            print(f"  [{q['i']}] {q['label']}  type={q['type']} required={q['required']} "
                  f"options={q['options']}")

        labels = [q["label"] for q in questions]
        check("题数=7", len(questions) == 7, str(len(questions)))
        for kw in ("姓名", "学号", "手机", "QQ号", "班级", "政治面貌", "性别"):
            check(f"识别到「{kw}」", any(kw in l for l in labels))
        check("性别有男女选项",
              any(q["label"].endswith("性别") and "男" in q["options"] and "女" in q["options"]
                  for q in questions))

        rules = [
            {"match": ["姓名"], "type": "text", "value": "测试姓名"},
            {"match": ["学号"], "type": "text", "value": "DEMO001"},
            {"match": ["手机"], "type": "text", "value": "DEMO-PHONE"},
            {"match": ["QQ号"], "type": "text", "value": "DEMOQQ"},
            {"match": ["班级"], "type": "text", "value": "示例一班"},
            {"match": ["政治面貌"], "type": "text", "value": "共青团员"},
            {"match": ["性别"], "type": "choice", "value": "女"},
        ]

        res = filler.fill_form(b, url, rules, None, submit=False, dry_run=True)
        print("\n填写结果：", res.status, "|", res.message)
        check("填写成功", res.status == "ok", res.message)
        check("无必答题为空", all(v == "ok" for v in res.verify.values()), str(res.verify))
        check("页面仍停在问卷页（未提交）",
              bool(b.eval("!!document.querySelector('#divQuestion')")))
        check("文本框已写入", b.eval(
            "document.querySelector('#q1').value") == "测试姓名")
        check("单选已选中", bool(b.eval(
            "!!document.querySelector('#q7_2') && document.querySelector('#q7_2').checked")))
        check("政治面貌已写入", b.eval("document.querySelector('#q6').value") == "共青团员")
        check("耗时已记录", bool(res.timings.get("load")) and bool(res.timings.get("apply")),
              str(res.timings))

        # 负向用例：漏掉必答题规则时必须拒绝提交
        bad_rules = [r for r in rules if "姓名" not in r["match"]]
        res2 = filler.fill_form(b, url, bad_rules, None, submit=False, dry_run=True)
        check("缺规则时不提交", res2.status == "needs-choice", res2.status)
        check("提醒里点名姓名", any("姓名" in u["label"] for u in res2.unresolved),
              str(res2.unresolved))
        check("缺规则时其余项仍填好", res2.verify.get("1") == "ok", str(res2.verify))

        # 负向用例：选项里没有要填的值时必须拒绝
        bad_rules2 = list(rules)
        bad_rules2[-1] = {"match": ["性别"], "type": "choice", "value": "火星人"}
        res3 = filler.fill_form(b, url, bad_rules2, None, submit=False, dry_run=True)
        check("选项不存在时不提交", res3.status == "needs-choice", res3.status)

        # 时段解析（与报名页无关，纯逻辑）
        saturday=filler.slot_datetime("12月5日 9:00-11:00")[0].isoweekday()
        avail = {"weekly": [{"days": [saturday], "ranges": [["08:00", "12:00"]]}]}
        check("时段解析：12月5日周六9:00-11:00 命中",
              filler.is_available(*filler.slot_datetime("12月5日（周六）9:00-11:00"), avail))
        avail_weekday = {"weekly": [{"days": [filler.slot_datetime("12月4日 19:00-21:00")[0].isoweekday()], "ranges": [["18:30", "23:59"]]}]}
        check("时段解析：周五19:00-21:00 命中",
              filler.is_available(*filler.slot_datetime("12月4日（周五）19:00-21:00"),
                                  avail_weekday))
        check("时段解析：周五14:00-16:00 不命中",
              not filler.is_available(*filler.slot_datetime("12月4日（周五）14:00-16:00"),
                                      avail_weekday))
        check("时段解析：挑最早可去的",
              filler.pick_timeslot(["12月6日（周日）9:00-11:00", "12月5日（周六）9:00-11:00"],
                                   avail) == "12月5日（周六）9:00-11:00")
        check("没配置空闲时间时不限制",
              filler.is_available(*filler.slot_datetime("12月4日（周五）14:00-16:00"), {}))

        # 消息解析：虚构消息
        import msgparse
        raw = ("talk | 招募： 【活动内容】：图书整理 【活动时间】：12.3（周四） 13:00-18:00 "
               "【集合地点】：学校食堂门口 【招募人数】：5 路线：2路车至乙地下车 招募链接： "
               "https://v.wjx.cn/vm/DemoOnly.aspx#")
        f = msgparse.parse_message(raw)
        check("解析出活动时间", f.get("time", "").startswith("12.3"), str(f))
        check("解析出地点", "食堂" in f.get("place", ""), str(f))
        check("解析出链接", f.get("link") == "https://v.wjx.cn/vm/DemoOnly.aspx", str(f))
        check("弹窗首行是活动名", msgparse.summary_lines(f)[0].startswith("活动："),
              str(msgparse.summary_lines(f)))
        check("第二行是时间", msgparse.summary_lines(f)[1].startswith("时间："),
              str(msgparse.summary_lines(f)))

        # 选择题匹配：唯一才选，模糊绝不猜
        qs = [
            {"i": 0, "label": "您的性别", "type": "3", "options": ["男", "女"], "required": True},
            {"i": 1, "label": "意向时间段", "type": "3",
             "options": ["12月5日上午", "12月5日下午"], "required": True},
            {"i": 2, "label": "意向地点", "type": "3", "options": ["甲地", "乙地"],
             "required": True},
        ]
        rules_ok = [{"match": ["性别"], "type": "choice", "value": "女"},
                    {"match": ["意向地点"], "type": "choice", "value": "甲地"}]
        plan, unres = filler.build_plan(qs, rules_ok, None)
        check("单选：完全相等能选中", any(p["i"] == 0 and p["value"] == "女" for p in plan), str(plan))
        check("单选：唯一包含也能选中",
              any(p["i"] == 2 and p["value"] == "甲地" for p in plan), str(plan))
        rules_amb = [{"match": ["意向时间段"], "type": "choice", "value": "12月5日"}]
        plan2, unres2 = filler.build_plan(qs, rules_amb, None)
        check("选择题：多个选项都像时不猜",
              not any(p["i"] == 1 for p in plan2) and any(u["i"] == 1 for u in unres2),
              f"plan={plan2} unres={unres2}")
        # 课表冲突判断（用模拟课表窗口）
        av = {"travel_minutes": 25, "weekly": [
            {"days":[1,3], "ranges":[["11:30","12:30"],["17:00","22:00"]]},
            {"days":[2,4,5], "ranges":[["10:00","22:00"]]},
            {"days":[6,7], "ranges":[["00:00","23:59"]]},
        ]}

        def J(raw):
            return filler.judge_window(msgparse.parse_message(raw), av)

        from datetime import date as _d, timedelta as _td

        def nd(wd):                      # 下一个星期 wd（0=周一）
            t = _d.today()
            k = (wd - t.weekday()) % 7
            return t + _td(days=k or 7)

        def ds(d):
            return f"{d.month}月{d.day}日"

        sat, mon, tue, wed, thu, fri = nd(5), nd(0), nd(1), nd(2), nd(3), nd(4)

        check("周六 9:00-11:00 可填",
              J(f"【活动时间】：{ds(sat)}（周六）9:00-11:00 【集合时间】：{ds(sat)}（周六）8:35")[0])
        check("周一 9:00-11:00 冲突（有课）",
              not J(f"【活动时间】：{ds(mon)}（周一）9:00-11:00 【集合时间】：{ds(mon)}（周一）8:35")[0])
        check("周二 10:00 集合9:40 冲突（10:00 才有空）",
              not J(f"【活动时间】：{ds(tue)}（周二）10:00-12:00 【集合时间】：{ds(tue)}（周二）9:40")[0])
        check("周五 19:00-21:00 可填",
              J(f"【活动时间】：{ds(fri)}（周五）19:00-21:00 【集合时间】：{ds(fri)}（周五）18:50")[0])
        check("周一 12:00-13:00 冲突（午饭窗口压到 12:30）",
              not J(f"【活动时间】：{ds(mon)}（周一）12:00-13:00 【集合时间】：{ds(mon)}（周一）11:50")[0])
        check("周四 16:00-18:00 可填（白天有空）",
              J(f"【活动时间】：{ds(thu)}（周四）16:00-18:00 【集合时间】：{ds(thu)}（周四）15:50")[0])
        check("已结束的旧招募不处理",
              not J(f"【活动时间】：{ds(_d.today() - _td(days=2))} 9:00-13:00")[0])
        check("没有时间信息时不拦",
              J("【招募】：只有一句话没有时间")[0])
        # ---- 腾讯文档收集表（本地仿制结构）----
        qurl = f"http://127.0.0.1:{hp}/qqdocs-mock.html"
        qrules = [
            {"match": ["姓名"], "type": "text", "value": "测试同学"},
            {"match": ["学号"], "type": "text", "value": "DEMO001"},
            {"match": ["班级"], "type": "text", "value": "示例二班"},
            {"match": ["学院"], "type": "choice", "value": "示例学院"},
            {"match": ["QQ号"], "type": "text", "value": "DEMOQQ"},
            {"match": ["联系方式"], "type": "text", "value": "DEMO-PHONE"},
        ]
        rq = filler.fill_form(b, qurl, qrules, None, submit=False, dry_run=True,
                              platform="qqdocs")
        print("\n腾讯文档填写：", rq.status, "|", rq.message)
        check("腾讯文档：识别 4 道题", len(rq.questions) == 4, str(len(rq.questions)))
        check("腾讯文档：全部填好", rq.status == "ok", rq.message)
        check("腾讯文档：必答全 ok", all(v == "ok" for v in rq.verify.values()),
              str(rq.verify))
        check("腾讯文档：姓名已写入", b.eval(
            "document.querySelector('#q1 .form-simple-main').innerText.trim()") == "测试同学")
        check("腾讯文档：学号已写入", b.eval(
            "document.querySelector('#q2 .form-simple-main').innerText.trim()") == "DEMO001")
        check("腾讯文档：单选已选中", bool(b.eval(
            "document.querySelector('#q4 .form-choice-option-text-content').classList.contains('selected')")))

        import direct
        assert b.eval("location.hostname")=="127.0.0.1"
        b.eval("window.__volunteerDirect='mock';window.clicked=0;document.querySelector('#submitBtn').onclick=()=>window.clicked++")
        script=direct.script_for(rq,'mock',b.eval("location.href"))
        check("腾讯文档直接模式本地按钮只点一次",json.loads(b.eval(script))["ok"] and not json.loads(b.eval(script))["ok"] and b.eval("clicked")==1)

        rq2 = filler.fill_form(b, qurl, [r for r in qrules if "学院" not in r["match"]],
                               None, submit=False, dry_run=True, platform="qqdocs")
        check("腾讯文档：缺规则时停下", rq2.status == "needs-choice", rq2.status)

        # 只在本机测试页上替换 DOM。提交按钮仅增加计数，不产生网络请求。
        import fill_js
        label = "您是否符合活动要求（不得染非主流发色，穿着正式得体、言行文明有素）"
        assert not filler.build_plan([dict(i=0,label=label,options=["能","不能"],required=True)],[])[0]
        def local_page(content):
            assert b.eval("location.hostname") == "127.0.0.1"
            b.eval("document.body.innerHTML=" + json.dumps(content,ensure_ascii=False))
            b.eval("window.testClicks=0;document.querySelector('#ctlNext').onclick=()=>window.testClicks++")
        def apply_example(content):
            local_page('<div id="divQuestion"><div class="field" req="1"><div class="field-label"><span class="topichtml">'
                       +label+'</span></div>'+content+'</div></div><button id="ctlNext">提交</button>')
            qs=json.loads(b.eval(fill_js.DESCRIBE_JS))
            plan,unresolved=filler.build_plan(qs,[],{"appearance":True})
            result=json.loads(b.eval(fill_js.APPLY_JS_TEMPLATE.replace("__PLAN__",json.dumps(plan))))
            return plan,unresolved,result
        plan,missing,_=apply_example('<textarea></textarea>')
        check("仪容要求填空回答能",not missing and b.eval("document.querySelector('textarea').value")=="能")
        apply_example('<div class="ui-radio"><input type="radio" name="a"><div class="label">不能</div></div>'
                      '<div class="ui-radio"><input type="radio" name="a" id="yes"><div class="label">能</div></div>')
        check("不能排在前面时精确选择能",b.eval("document.querySelector('#yes').checked"))
        apply_example('<select><option>请选择</option><option>不能</option><option>能</option></select>')
        check("下拉框精确选择能",b.eval("document.querySelector('select').value")=="能")
        apply_example('<div class="ui-checkbox"><input type="checkbox" id="only"><div class="label">能</div></div>')
        check("单个能选项也可勾选",b.eval("document.querySelector('#only').checked"))
        plan,missing,_=apply_example('<div class="ui-radio"><input type="radio"><div class="label">不能</div></div>')
        check("只有不能时留待人工",not plan and bool(missing))
        check("不扩展到其他资格题",not filler.appearance_requirement("您是否符合活动要求（需有驾驶证）"))
        local_page('<div id="divQuestion"><div class="field" req="1"><div class="field-label"><span class="topichtml">'
                   '注意：请确认好时间再提交报名。</span></div>'
                   '<div class="ui-checkbox"><input type="checkbox" id="ack"><div class="label">已确认</div></div>'
                   '</div></div><button id="ctlNext">提交</button>')
        qs1=json.loads(b.eval(fill_js.DESCRIBE_JS))
        plan1,missing1=filler.build_plan(qs1,[])
        r1=json.loads(b.eval(fill_js.APPLY_JS_TEMPLATE.replace("__PLAN__",json.dumps(plan1,ensure_ascii=False))))
        check("单选项题自动勾上",not missing1 and b.eval("document.querySelector('#ack').checked")
              and not r1.get("missed"),f"plan={plan1} res={r1}")
        end='<button id="ctlNext">提交</button>'
        local_page('<label><input id="box" type="checkbox">我已确认以上信息无误</label>'+end)
        check("未确认前不勾选",not b.eval("document.querySelector('#box').checked"))
        b.eval("document.querySelector('#ctlNext').onclick=()=>{if(document.querySelector('#box').checked)window.testClicks++}")
        check("先勾普通确认框再点提交",json.loads(b.eval(fill_js.SUBMIT_JS))["ok"] and b.eval("testClicks")==1)
        b.eval("document.querySelector('#box').onchange=()=>window.testClicks=-10")
        check("已打勾时不会反选",json.loads(b.eval(fill_js.SUBMIT_JS))["ok"] and b.eval("testClicks")==2)
        local_page('<label><input required type="checkbox">其他条款</label>'+end)
        check("未知必选框不代选",not json.loads(b.eval(fill_js.SUBMIT_JS))["ok"] and b.eval("testClicks")==0)
        local_page('<div id="captcha"><input type="checkbox" aria-label="确认提交"></div>'+end)
        check("验证控件保留人工操作",not json.loads(b.eval(fill_js.SUBMIT_JS))["ok"] and
              b.eval("testClicks===0 && !document.querySelector('input').checked"))
        local_page('<label><input type="checkbox" disabled>确认提交</label>'+end)
        check("不可用方框不提交",not json.loads(b.eval(fill_js.SUBMIT_JS))["ok"] and b.eval("testClicks")==0)
        local_page('<div id="divQuestion"><div class="field" req="1"><input type="text"></div></div>'+end)
        b.eval("window.hover=0;document.querySelector('#ctlNext').addEventListener('mouseover',()=>window.hover++);"
               "document.querySelector('#divQuestion .field').addEventListener('mouseover',()=>window.hover++)")
        check("提交前派发悬停事件",json.loads(b.eval(fill_js.SUBMIT_JS))["ok"] and b.eval("window.hover")==2 and b.eval("testClicks")==1)
        local_page('<div id="divQuestion"><div class="field" req="1"><input type="text"></div></div>'
                   '<div class="layui-layer" id="draftLayer"><div class="layui-layer-content">您之前已经回答了部分题目，是否继续上次回答？</div>'
                   '<a class="layui-layer-btn1" id="draftCancel">取消</a><a class="layui-layer-btn0">确认</a></div>'+end)
        b.eval("window.canceled=0;document.querySelector('#draftCancel').onclick=()=>{window.canceled++;document.querySelector('#draftLayer').style.display='none'}")
        check("草稿弹窗点取消",b.eval(fill_js.DISMISS_DRAFT_JS)=="cancelled" and b.eval("window.canceled")==1)
        check("没有草稿弹窗时不动",b.eval(fill_js.DISMISS_DRAFT_JS)=="none")

        local_page('<div id="divQuestion"><div class="field" req="1"><div class="field-label">岗位</div>'+
                   ''.join('<div class="ui-checkbox"><input type="checkbox"><span class="label">'+x+'</span></div>' for x in ("签到","摄影","翻译"))+'</div></div>'+end)
        questions=json.loads(b.eval(fill_js.DESCRIBE_JS))
        plan,missing=filler.build_plan(questions,[],extensions=[dict(id="multi",enabled=True,args=["岗位","签到|摄影"])])
        b.eval(fill_js.APPLY_JS_TEMPLATE.replace("__PLAN__",json.dumps(plan)))
        check("自定义多选",not missing and b.eval("document.querySelectorAll('input:checked').length")==2)
        rs=filler.FillResult("ok",questions=questions,plan=plan)
        script=direct.script_for(rs,"mock",b.eval("location.href"))
        check("非原页面不提交",not json.loads(b.eval(script))["ok"])
        b.eval("window.__volunteerDirect='mock';document.querySelector('input').checked=false")
        check("答案改变不提交",not json.loads(b.eval(script))["ok"] and b.eval("testClicks")==0)
        b.eval("document.querySelector('input').checked=true")
        check("问卷星直接模式本地按钮只点一次",json.loads(b.eval(script))["ok"] and not json.loads(b.eval(script))["ok"] and b.eval("testClicks")==1)
        import main as app
        from types import SimpleNamespace
        review = SimpleNamespace(review_id="local-only", review_url=b.eval("location.href"), review_target=b.target_id)
        check("未标记的页面不关闭", not app.leave_cancelled_form(b, review))
        b.eval("window.__volunteerReviewId='local-only'")
        check("取消退出当前表单", app.leave_cancelled_form(b, review))
        check("取消后停在空白页", b.eval("location.href")=="about:blank")

    finally:
        if b.ws:
            try:
                b.send("Browser.close", {}, timeout=2)
            except Exception:
                pass
        b.shutdown()
        httpd.shutdown()
        httpd.server_close()
        shutil.rmtree(profile, ignore_errors=True)

    print()
    if failures:
        print(f"失败 {len(failures)} 项：{failures}")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
