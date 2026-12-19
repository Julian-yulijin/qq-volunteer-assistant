"""Local-only tests. No QQ or remote form."""
import sys
import unittest
from unittest.mock import patch, Mock
import tempfile
from pathlib import Path
from datetime import datetime,timedelta
import json

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import main, features, filler, direct


def rule(key,*args):
    return dict(id=key,args=list(args),enabled=True)


class Extensions(unittest.TestCase):
    def setUp(self):
        self.q=dict(i=0,label="是否愿意？",options=["愿意","不愿意"],required=True)
        self.r=rule("answer","是否愿意","愿意")
        self.cfg=dict(qq={"group_name":"A"},form={"mode":"auto"})
        self.url="https://v.wjx.cn/vm/Demo.aspx"
        self.fields={"time":(datetime.now()+timedelta(days=2)).strftime("%m月%d日 10:00-11:00")}
        self.res=filler.FillResult("ok",url=self.url,questions=[self.q],plan=[dict(i=0,kind="choice",value="愿意")],verify={"0":"ok"})

    def test_exact(self):
        self.assertEqual(features.question([self.r],self.q)[0]["value"],"愿意")
        self.assertIsNone(features.question([self.r],dict(self.q,label="是否愿意参加")))
        self.assertEqual(features.question([self.r],dict(self.q,options=["不愿意"])),[])
        self.assertEqual(features.question([self.r],dict(self.q,options=["愿意"]*2)),[])
        self.assertEqual(features.question([self.r],dict(self.q,options=[],textInput=True))[0]["kind"],"text")

    def test_multi(self):
        r=rule("multi","岗位","摄影|签到")
        q=dict(self.q,label="岗位",options=["摄影","签到","翻译"],multi=True)
        self.assertEqual(len(features.question([r],q)),2)
        self.assertFalse(features.question([r],dict(q,multi=False)))
        self.assertFalse(features.question([r],dict(q,options=["摄影"])))

    def test_conflict(self):
        with self.assertRaises(ValueError):
            features.validate([self.r,rule("ask","是否愿意？")])
        features.validate([self.r,dict(self.r,enabled=False)])

    def test_times(self):
        day=(datetime.now()+timedelta(days=2)).strftime("%m月%d日 ")
        q=dict(self.q,label="服务时间",options=[day+"13:05-14:00",day+"14:00-16:00"])
        r=[rule("slot","服务时间")]
        av={"weekly":[dict(days=list(range(1,8)),ranges=[["13:00","17:00"]])]}
        self.assertEqual(filler.build_plan([q],[],av,r)[0][0]["value"],q["options"][1])
        self.assertFalse(filler.build_plan([q],[],{},r)[0])

    def test_priority(self):
        p,u=filler.build_plan([self.q],[{"match":["愿意"],"value":"x"}],extensions=[rule("ask","是否愿意")])
        self.assertFalse(p)
        self.assertTrue(u)
        self.assertFalse(filler.build_plan([dict(self.q,label="紧急联系人姓名")],
                                            [dict(match=["姓名"],value="A")],strict=True)[0])

    def test_pack(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"demo.json"
            path.write_text(json.dumps(dict(version=1,rules=[self.r])))
            self.assertFalse(features.read_pack(path)[0]["enabled"])
            for data in [dict(version=1,rules=[self.r],mode="auto"),dict(version=1,rules=[rule("command","foo")])]:
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):features.read_pack(path)

    def test_activity(self):
        ctx={"text":"校外","fields":self.fields}
        for name in ("review","alert","skip"):
            self.assertEqual(features.activity([rule(name,"校外")],ctx),name)
        self.assertEqual(features.activity([rule("alert","校外"),rule("require","馆内")],ctx),"skip")
        self.assertEqual(features.activity([rule("short_event","30")],ctx),"alert")
        self.assertIsNone(features.activity([rule("short_event","90")],ctx))

    def test_register(self):
        with patch.dict(features.REGISTRY):
            features.register("extra","扩展","activity",[],"",lambda c: "alert" if c["group"]==2 else None)
            self.assertEqual(features.activity([rule("extra")],dict(group=2)),"alert")
            self.assertIsNone(features.activity([rule("extra")],dict(group=1)))
            self.assertEqual(features.activity([rule("extra")],{}),"alert")

    def test_modes(self):
        self.assertEqual(features.mode({"notify":{"enabled":True}}),"confirm")
        self.assertEqual(features.mode({}),"manual")
        with patch.object(main,"load_config",return_value=self.cfg),patch.object(main,"cmd_watch") as watch:
            for flags,expected in [([],False),(["--direct"],True),(["--direct","--dry-run"],False),
                                   (["--direct","--take-existing"],False),(["--submit"],False)]:
                main.main(["watch"]+flags)
                self.assertEqual(watch.call_args.kwargs["submit"],expected)

    def test_limits(self):
        self.assertFalse(features.direct_reason(self.res,self.fields,{}))
        self.assertTrue(features.direct_reason(self.res,{},{}))
        self.assertTrue(features.direct_reason(self.res,dict(self.fields,meet_time="上午"),{}))
        self.res.verify={}
        self.assertTrue(features.direct_reason(self.res,self.fields,{}))

    def test_watch_pipeline(self):
        from contextlib import ExitStack
        import threading
        for policy,should_fill,should_send in [(None,True,True),("review",True,False),("alert",False,False),("skip",False,False)]:
            with self.subTest(policy=policy),ExitStack() as stack:
                def stub(where,attr,**kw):
                    return stack.enter_context(patch.object(where,attr,**kw))
                stub(threading,"Thread")
                stub(main,"keep_awake_start")
                stub(main,"startup_check",return_value=[])
                stub(main.popup,"show")
                stub(main,"show_result")
                stub(main,"judge_time",return_value=(True,"OK"))
                stub(main.msgparse,"parse_message",return_value=self.fields)
                cfg=dict(self.cfg,form=dict(mode="auto",rules=[]),features=[] if not policy else [rule(policy,"招募")])
                w=stub(main,"make_watcher").return_value
                w.last_text="模拟招募"
                w.poll.return_value=self.url
                browser=stub(main,"ensure_browser").return_value
                browser.eval.side_effect=[self.url,json.dumps(dict(ok=True))]
                stack.enter_context(patch("inbox.Inbox"))
                stub(filler,"_wait_submit",return_value=True)
                prefill=stub(main,"fill_form",return_value=filler.FillResult("ok",
                    url=self.url,questions=self.res.questions,plan=self.res.plan,verify=self.res.verify))
                self.assertEqual(main.cmd_watch(cfg,True,True),0)
                self.assertEqual(prefill.called,should_fill)
                self.assertEqual(browser.eval.call_count,2 if should_send else 0)
                if should_send:
                    w.inbox.finish.assert_any_call("确认提交成功",self.url)
                    self.assertFalse(prefill.call_args.kwargs["submit"])

    def test_no_retry(self):
        seen=set()
        browser=Mock()
        browser.eval.side_effect=[self.url,TimeoutError(),self.url]
        direct.attempt(browser,self.res,self.fields,{},"token",seen)
        self.assertEqual(self.res.status,"unconfirmed")
        self.res.status="ok"
        direct.attempt(browser,self.res,self.fields,{},"token",seen)
        self.assertEqual(self.res.status,"manual")
        self.assertEqual(browser.eval.call_count,3)


if __name__=="__main__":
    unittest.main()
