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
        self.assertEqual(len(settings["form"]["rules"]),2)
        self.assertEqual(len(settings["availability"]["weekly"][0]["ranges"]),2)
        self.assertFalse(self.example["form"]["rules"])

    def test_classmates(self):
        def saved(start):
            return launcher.build(self.example,"A\nB",{},[start+"：00至17：00"]*7,"25",False,False)
        morning, afternoon = saved("09"), saved("13")
        self.assertEqual(morning["qq"],afternoon["qq"])
        q = dict(i=0,label="活动时间",options=["6月5日 09:10-10:00","6月5日 10:00-11:00","6月5日 14:00-16:00"])
        for settings, index in [(morning,1),(afternoon,2)]:
            plan, missing=filler.build_plan([q],settings["form"]["rules"],settings["availability"])
            self.assertEqual(plan[0]["value"],q["options"][index])
            self.assertFalse(missing)

    def test_clear_schedule(self):
        saved=launcher.build(self.example,"A",{},["09:00-16:00"]*7,"25",False,False)
        cleared=launcher.build(saved,"A",{},[""]*7,"25",False,False)
        self.assertFalse(cleared["form"]["rules"])
        self.assertFalse(cleared["availability"]["weekly"])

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

    def test_no_private_values_in_notification(self):
        res=filler.FillResult("ok",questions=[{"i":0,"label":"学号"}],plan=[{"i":0,"value":"DEMO-ID"}])
        self.assertNotIn("DEMO-ID",main.build_notify_text({},res,"local"))


if __name__=="__main__":
    unittest.main()
