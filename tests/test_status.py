import sys, unittest
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import main

class StatusTests(unittest.TestCase):
    def setUp(self):
        self.s=main.WatchStatus()
        self.w=main.QQWatcher("主群")
        w=self.w
        w.inbox=Mock(rows={0:[]})
        w.current_chat=Mock(return_value="主群")
        w.window=Mock(return_value=True)
        w.msg_count=Mock(return_value=1)
        w.last_messages=Mock(return_value=["消息"])
        w.chat_preview=Mock(return_value="预览")
        w.recover=Mock()
        self.b=Mock()
        self.clock=0
        d=patch.object(main.popup,"dismiss",side_effect=lambda th: th.dismissed.set() if th else None)
        d.start()
        self.addCleanup(d.stop)
        self.windows=[]
        def show(title,*args,**kw):
            win=Mock(title=title)
            win.is_alive.return_value=True
            self.windows.append(win)
            return win
        p=patch.object(main.popup,"show",side_effect=show)
        p.start()
        self.addCleanup(p.stop)

    def tick(self, ok=True, step=5):
        self.clock+=step
        self.w._read_at[0]=self.clock
        self.w.window.return_value=ok
        with patch("time.monotonic",return_value=self.clock):
            self.s.check(self.w,self.b,{"notify":{"enabled":True}, "require_docs_login":True})

    def test_normal_start(self):
        self.tick()
        self.tick(False)
        self.tick()
        self.assertFalse(self.windows)

    def test_startup_partial_and_recovery(self):
        self.s.warn(["无法读取"])
        warning=self.windows[0]
        self.w.chat_preview.side_effect=lambda name:name!="我的手机"
        for _ in range(4): self.tick(False)
        self.tick()
        self.w.chat_preview.side_effect=None
        self.tick(step=1)
        self.b.docs_login_ok.return_value=False
        self.tick()
        warning.dismissed.set.assert_not_called()
        self.b.docs_login_ok.return_value=True
        self.tick()
        self.tick()
        warning.dismissed.set.assert_called_once()
        self.assertEqual(len(self.windows),2)
        self.assertIn("检测状态正常",self.windows[-1].title)

    def test_repeat_outages_and_manual_close(self):
        for cycle in range(2):
            for _ in range(3): self.tick(False)
            self.assertEqual(len(self.windows),2*cycle+1)
            if cycle: self.windows[-2].dismissed.set.assert_called_once()
            self.windows[-1].is_alive.return_value=False
            self.tick()
            self.tick()
            self.assertEqual(len(self.windows),2*cycle+2)
            self.assertIn("检测状态正常", self.windows[-1].title)

if __name__=="__main__": unittest.main()
