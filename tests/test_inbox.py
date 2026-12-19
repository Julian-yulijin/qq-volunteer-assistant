import sys
from pathlib import Path
import re
import tempfile
from datetime import datetime
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from inbox import Inbox, Health, stale
from qqwatch import QQWatcher

A = "https://v.wjx.cn/vm/A.aspx"
B = "https://v.wjx.cn/vm/B.aspx"
def row(key, body=A, stamp=""):
    return (key, stamp, "志愿招募 星期三 13:00 " + body)

class TestInbox(unittest.TestCase):
    def setUp(self):
        self.pattern = re.compile(r"https?://[^\s|]+")
        self.kw = re.compile("招募")
        self.box = Inbox(self.pattern,self.kw)
        self.box.log = Mock()
        self.base = [row("1")]
        self.box.ingest(0,self.base,initial=True)

    def test_cancel_after_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            b=Inbox(self.pattern,self.kw,tmp)
            b.ingest(0,self.base,initial=True)
            b.ingest(0,self.base+[row("2")])
            b.pop()
            b.finish("你回了 0")
            new=Inbox(self.pattern,self.kw,tmp)
            new.take_existing=True
            new.ingest(0,[row("2")])
            self.assertIsNone(new.pop()[0])
            new.ingest(0,[row("2"),row("3")])
            self.assertEqual(new.pop()[0],A)

    def test_history(self):
        self.box.ingest(0,self.base)
        self.assertIsNone(self.box.pop()[0])

    def test_repost(self):
        rows = self.base + [row("2")]
        self.box.ingest(0, rows)
        self.assertEqual(self.box.pop()[0],A)
        self.box.ingest(0,rows)
        self.assertIsNone(self.box.pop()[0])
        self.box.finish("未提交")
        self.box.ingest(0,rows+[row("3")])
        self.assertEqual(self.box.pop()[0],A)

    def test_success(self):
        self.box.ingest(0,self.base+[row("2"),row("3")])
        self.assertEqual(self.box.pop()[0],A)
        self.box.finish("成功",A)
        self.box.ingest(0,self.base+[row("4")])
        self.assertIsNone(self.box.pop()[0])

    def test_durable(self):
        with tempfile.TemporaryDirectory() as tmp:
            b=Inbox(self.pattern,self.kw,tmp)
            b.finish("成功",A)
            other=Inbox(self.pattern,self.kw,tmp)
            other.ingest(0,[row("1",B)],initial=True)
            other.ingest(0,[row("2")])
            self.assertIsNone(other.pop()[0])
            for f in Path(tmp).iterdir():
                self.assertNotIn(A,f.read_text(encoding="utf8"))

    def test_multilink(self):
        self.box.ingest(0,self.base+[row("2",A+" "+B+" "+A)])
        self.assertEqual([self.box.pop()[0] for i in range(3)],[A,B,None])

    def test_secondary(self):
        self.box.ingest(1,self.base,initial=True)
        self.box.ingest(1,self.base+[row("2")])
        self.assertEqual(self.box.pop()[0],A)

    def test_old_stamp(self):
        self.box.ingest(0,self.base+[row("2",A,"昨天 21:23")])
        self.assertIsNone(self.box.pop()[0])

    def test_time(self):
        now=datetime(2026,12,14,21,27)
        for stamp in ("21:23","", "今天 21:23","12/14 21:23"):
            self.assertFalse(stale(stamp,now))
        for stamp in ("12/13 20:32","19:55","20:32","星期日 21:23"):
            self.assertTrue(stale(stamp,now))
        self.assertFalse(stale("23:58",datetime(2026,12,15,0,4)))

    def test_scroll(self):
        self.box.ingest(0,[row("0"),*self.base])
        self.assertIsNone(self.box.pop()[0])

    def test_no_keyword(self):
        self.box.ingest(0,self.base+[("2","",A)])
        self.assertIsNone(self.box.pop()[0])
        self.assertEqual(self.box.log.call_args.args[0],"缺少招募关键词")

    def test_unreadable(self):
        h=Health()
        recover,alert,log=Mock(),Mock(),Mock()
        for t in (0,5,10,15,20):
            h.update(False,t,recover,alert,log)
        recover.assert_called_once()
        alert.assert_called_once()
        h.update(True,25,recover,alert,log)
        self.assertEqual(h.failures,0)
        self.assertEqual(log.call_args.args[0],"监听已恢复")

    def test_timestamp_control(self):
        w=QQWatcher("group")
        el=Mock(ClassName="ml-item",Name="",AutomationId="abc")
        stamp=Mock(ClassName="message__timestamp no-copy",Name="21:23")
        body=Mock(ClassName="text",Name="活动时间 13:00 星期三")
        el.GetChildren.return_value=[stamp,body]
        body.GetChildren.return_value=stamp.GetChildren.return_value=[]
        self.assertEqual(w._record(el),("abc","21:23",body.Name))

    def test_retry_preview(self):
        w=QQWatcher("main",extras=["extra"])
        w.chat_preview=Mock(return_value="changed")
        w.current_chat=Mock(return_value="main")
        w.read_after_switch=Mock(side_effect=[False,True])
        w.back_to_group=Mock()
        w.scan_preview(1)
        self.assertIn(1,w._unread)
        self.assertNotIn("extra",w._previews)
        w._retry_at.clear()
        w.scan_preview(1)
        self.assertNotIn(1,w._unread)
        self.assertEqual(w._previews["extra"],"changed")

if __name__ == "__main__":
    unittest.main()
