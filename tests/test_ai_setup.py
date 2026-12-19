import json,sys,unittest
from pathlib import Path
from unittest.mock import Mock
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
import launcher as l
from ai_setup import parse, apply


class Drafts(unittest.TestCase):
    def read(self,obj):
        return parse(json.dumps(obj) if isinstance(obj,dict) else obj,l.DAYS,l.FIELDS,l.ranges,[])[0]

    def test_agent_input(self):
        sample=dict(version=1,mode="auto",week={"周六":"13:00-18:00"})
        data,info=l.agent_input(json.dumps(sample,ensure_ascii=False).encode("utf-8-sig"))
        self.assertIn("仅预填",info)
        self.assertEqual(data["week"],sample["week"])
        for raw in (b"{}",b" "*256001,b"invalid",b"\xff"):
            with self.assertRaises(ValueError):l.agent_input(raw)

    def test_prompt(self):
        example=next(x for x in (root/"AI一键配置提示词.txt").read_text(encoding="utf8").splitlines() if x.startswith("{"))
        self.assertFalse(self.read(example)["rules"][0]["enabled"])

    def test_bad(self):
        for obj in [{"version":1,"travel":True},{"version":1,"mode":"other"},
                    {"version":1,"week":{"周五":"18:00-10:00"}},
                    {"version":1,"groups":["我的手机"]},{"version":1,"edge":{}},
                    {"version":1,"profile":{"学号":1}},'{"version":1,"travel":1,"travel":2}',
                    {"version":1,"rules":[{"id":"answer","args":[]}]},
                    {"version":1,"rules":[{"id":"ask","args":["题"],"enabled":True}]}]:
            with self.assertRaises(ValueError):self.read(obj)

    def test_partial(self):
        mode=Mock()
        group=Mock()
        field=Mock()
        draft=self.read(dict(version=1,profile={"学号":"001"},mode="auto"))
        apply(draft,group,{"学号":field},[],Mock(),mode,Mock(),l.DAYS)
        group.delete.assert_not_called()
        field.insert.assert_called_once_with(0,"001")
        mode.set.assert_called_once_with("manual")

    def test_confirm(self):
        mode=Mock()
        draft=self.read(dict(version=1,mode="confirm"))
        apply(draft,Mock(),{},[],Mock(),mode,Mock(),l.DAYS)
        mode.set.assert_called_once_with("confirm")


if __name__=="__main__":
    unittest.main()
