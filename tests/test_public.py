"""Public defaults and example profiles, no real chats."""
import json
from pathlib import Path
import sys
import unittest

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'src')]
import launcher
import main
import filler


class PublicSettings(unittest.TestCase):
    def setUp(self):
        self.example=json.loads(launcher.TEMPLATE.read_text(encoding="utf8"))

    def test_blank(self):
        self.assertFalse(self.example["notify"]["enabled"])
        self.assertFalse(self.example["availability"]["appearance"])
        self.assertFalse(self.example["form"]["rules"])
        self.assertFalse(self.example["qq"]["groups"])

    def test_profile(self):
        settings=launcher.build(self.example,"A\nB\nA",{"姓名":"示例","学号":""},["09:00-11:30，13:00-14:00"]+[""]*6,"10",False,False)
        self.assertEqual(settings["qq"]["groups"],["A","B"])
        self.assertEqual(len(settings["form"]["rules"]),1)
        self.assertEqual(len(settings["availability"]["weekly"][0]["ranges"]),2)
        self.assertFalse(self.example["form"]["rules"])

    def test_invalid(self):
        for bad in ("14:00-13:00","中午","11:20-24:00"):
            with self.assertRaises(ValueError):
                launcher.ranges(bad)

    def test_links(self):
        for url in ("https://v.wjx.cn/vm/DemoOnly.aspx","https://docs.qq.com/form/page/Demo"):
            self.assertNotEqual(main.platform_of(url),"other")
        for url in ("https://v.wjx.cn.invalid/vm/Demo.aspx","https://invalid.example/docs.qq.com/form/","http://v.wjx.cn/vm/demo.aspx"):
            self.assertEqual(main.platform_of(url),"other")

    def test_no_commitment(self):
        plan,missing=filler.build_plan([dict(i=0,label="是否同意",options=["是","否"],required=True)],[])
        self.assertFalse(plan)
        self.assertTrue(missing)

    def test_single_option_always_filled(self):
        q=dict(i=0,label="注意：请确认好时间再提交报名。多次请假或无故缺席将会影响后续报名资格！",
               options=["已确认"],required=True)
        plan,missing=filler.build_plan([q],[])
        self.assertEqual([(p["i"],p["value"]) for p in plan],[(0,"已确认")])
        self.assertFalse(missing)
        plan,missing=filler.build_plan([dict(q,required=False)],[])
        self.assertEqual([p["value"] for p in plan],["已确认"])
        # 只有一个时段的题仍按空闲时间判断，不替人选冲突时段
        slot=dict(i=0,label="活动时间",options=["12月5日（周六）9:00-11:00"],required=True)
        rule={"match":["活动时间"],"type":"timeslot","value":""}
        plan,missing=filler.build_plan([slot],[rule],
                                       {"weekly":[{"days":[1],"ranges":[["09:00","11:00"]]}]})
        self.assertFalse(plan)
        self.assertTrue(missing)

    def test_question_aliases_for_existing_profiles(self):
        examples = (
            ("姓名", "您的名字"), ("学号", "学生编号"), ("手机", "电话号码"),
            ("手机", "联络电话"), ("QQ号码", "QQ账号"), ("学院", "所在院系"),
            ("班级", "行政班"), ("政治面貌", "党团身份"), ("性别", "本人性别"),
        )
        for keyword, alias in examples:
            rule = {"match": [keyword], "type": "text", "value": "示例"}
            with self.subTest(alias=alias):
                self.assertIs(filler.match_rule(alias, [rule]), rule)
                self.assertIsNone(filler.match_rule(alias, [rule], strict=True))
        time_rule = {"match": ["活动时间"], "type": "timeslot"}
        self.assertIs(filler.match_rule("您可参与的时段（可参与时段）", [time_rule]), time_rule)
        self.assertIsNone(filler.match_rule("电话号码", []))

    def test_phone_alias_does_not_fill_other_people(self):
        phone = {"match": ["手机", "联系电话"], "type": "text", "value": "PHONE"}
        qq = {"match": ["QQ号码"], "type": "text", "value": "QQ"}
        questions = [dict(i=i, label=label, required=True, options=[])
                     for i, label in enumerate(("电话号码", "紧急联系人电话号码",
                                                "家长联系电话", "QQ联系方式"))]
        plan, missing = filler.build_plan(questions, [phone, qq])
        self.assertEqual([(item["i"], item["value"]) for item in plan], [(0, "PHONE"), (3, "QQ")])
        self.assertEqual([item["i"] for item in missing], [1, 2])
        self.assertIs(filler.match_rule("联系电话", [phone], strict=True), phone)

    def test_no_private_values_in_notification(self):
        res=filler.FillResult("ok",questions=[{"i":0,"label":"学号"}],plan=[{"i":0,"value":"DEMO-ID"}])
        self.assertNotIn("DEMO-ID",main.build_notify_text({},res,"local"))


if __name__=="__main__":
    unittest.main()
