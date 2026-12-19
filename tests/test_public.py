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

    def test_no_private_values_in_notification(self):
        res=filler.FillResult("ok",questions=[{"i":0,"label":"学号"}],plan=[{"i":0,"value":"DEMO-ID"}])
        self.assertNotIn("DEMO-ID",main.build_notify_text({},res,"local"))


if __name__=="__main__":
    unittest.main()
