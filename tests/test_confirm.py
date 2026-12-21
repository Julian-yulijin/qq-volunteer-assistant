"""仅用模拟会话、模拟浏览器验证，不操作 QQ。"""
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import main


class Confirmation(unittest.TestCase):
    def setUp(self):
        alerts = patch.object(main.popup,'show')
        self.popup = alerts.start()
        self.addCleanup(alerts.stop)
        self.w = Mock()
        self.w.current_chat.return_value = '手机'
        self.w.last_messages.return_value = ['确认编号 abc', '1']
        self.cfg = {'qq': {'group_name':'group'}, 'notify': {'enabled': True, 'chat_name': '手机', 'timeout_s': 5}}
        self.browser = Mock()

    def read(self, *msgs):
        self.w.last_messages.return_value = msgs
        return main.read_reply(self.w, '手机', '确认编号 abc')

    def test_mixed(self):
        for msg in ['1?', '0 1', '11', '第1次', '1 | 1', '1！', '10:01', '1\n0', '０', '0?']:
            with self.subTest(msg=msg):
                self.assertIsNone(self.read('确认编号 abc', msg))

    def test_old(self):
        self.assertIsNone(self.read('1', '确认编号 abc'))
        self.assertIsNone(self.read('确认编号 xyz', '1'))

    def test_other_chat(self):
        self.w.current_chat.return_value = '其他手机'
        self.assertIsNone(self.read('确认编号 abc', '1'))

    def test_switch(self):
        self.w.current_chat.side_effect = ['手机', '群']
        self.assertIsNone(self.read('确认编号 abc', '1'))

    def test_after_ambiguous(self):
        self.assertEqual(self.read('确认编号 abc', '1?', ' 1 '), '1')
        self.assertEqual(self.read('确认编号 abc', '0', '1'), '0')

    def simulate(self, reply, expected, key=False):
        self.w.last_messages.return_value = ['确认编号 abc', reply]
        hk = Mock()
        hk.is_set.return_value = key
        with patch.object(main.secrets,'token_hex',return_value='abc'), patch.object(
                main.filler,'submit_now',return_value={'confirmed': True,'message':'ok'}) as submit:
            out = main.wait_phone_confirm(self.w, self.browser, self.cfg, {}, SimpleNamespace(), 'local', hk)
            self.assertEqual(out['ok'], expected)
            self.assertEqual(submit.call_count, int(expected))

    def test_one(self):
        self.simulate('1', True)

    def test_cancel(self):
        self.simulate('0', False, True)

    def test_cancel_cleanup(self):
        self.w.last_messages.return_value = ["确认编号 abc","0"]
        self.cfg["qq"]={"group_name":"group"}
        res=SimpleNamespace(status="ok",review_id="x",review_target="tab",review_url="local")
        self.browser.target_id="tab"
        key=Mock()
        with patch.object(main.secrets,"token_hex",return_value="abc"), patch.object(
                main,"show_result",return_value="this") as show, patch.object(
                main.popup,"dismiss") as dismiss, patch.object(main.filler,"submit_now") as submit:
            out=main.wait_phone_confirm(self.w,self.browser,self.cfg,{},res,"local",key)
            self.assertTrue(out["cancelled"] and out["left"])
            self.browser.navigate.assert_called_once_with("about:blank",timeout=2)
            dismiss.assert_called_once_with("this")
            self.w.back_to_group.assert_called_once()
            self.w.inbox.cancel_pending.assert_called_once_with("local")
            submit.assert_not_called()

    def test_cancel_other_page(self):
        res=SimpleNamespace(review_id="x",review_target="tab",review_url="local")
        self.browser.target_id="other"
        self.assertFalse(main.leave_cancelled_form(self.browser,res))
        self.browser.target_id="tab"
        self.browser.eval.return_value=False
        self.assertFalse(main.leave_cancelled_form(self.browser,res))
        self.browser.navigate.assert_not_called()

    def test_cancel_only_queued_duplicates(self):
        q=main.QQWatcher("test").inbox
        q.log=Mock()
        q.pending.extend([("a","",{},0),("b","",{},1),("a","",{},2)])
        q.cancel_pending("a")
        self.assertEqual([entry[0] for entry in q.pending],["b"])
        self.assertFalse(q.success)

    def test_hotkey(self):
        self.simulate('', True, True)

    def test_consent_hotkey(self):
        self.cfg['notify']['consent_on_one'] = True
        for reply, key in (('1', False), ('', True)):
            with self.subTest(reply=reply, key=key):
                self.w.last_messages.return_value = ['确认编号 abc', reply]
                hk = Mock()
                hk.is_set.return_value = key
                res = SimpleNamespace(review_id='x', review_target='tab', review_url='local')
                self.browser.target_id = 'tab'
                self.browser.eval.side_effect = ['local', 'x']
                with patch.object(main.secrets,'token_hex',return_value='abc'), \
                     patch.object(main.consent,'reply_submit',return_value={'confirmed': True,'message':'ok'}) as consent_submit, \
                     patch.object(main.filler,'submit_now') as submit:
                    out = main.wait_phone_confirm(self.w, self.browser, self.cfg, {}, res, 'local', hk)
                    self.assertTrue(out['ok'])
                    consent_submit.assert_called_once()
                    submit.assert_not_called()

    def test_timeout(self):
        self.cfg['notify']['timeout_s'] = 0
        self.simulate('1', False)

    def test_failed_send(self):
        self.w.send_to.return_value = False
        self.cfg["notify"]["timeout_s"] = .05
        self.simulate('1', False)

    def test_failed_send_hotkey(self):
        self.w.send_to.return_value = False
        self.simulate("0", True, True)
        self.w.last_messages.assert_not_called()
        self.popup.assert_called_once()

    def test_exception_hotkey(self):
        self.w.send_to.side_effect = RuntimeError()
        self.simulate("", True, True)

    def test_no_channel(self):
        self.w.send_to.return_value = False
        out = main.wait_phone_confirm(self.w,self.browser,self.cfg,{},SimpleNamespace(),"local",None)
        self.assertFalse(out["ok"])

    def test_changed_page(self):
        self.w.send_to.return_value = False
        hk=Mock()
        hk.is_set.return_value=True
        self.browser.target_id="original"
        self.browser.eval.side_effect=["local","different"]
        res=SimpleNamespace(review_url="local",review_id="old",review_target="original")
        with patch.object(main.filler,"submit_now") as sub:
            self.assertFalse(main.wait_phone_confirm(self.w,self.browser,self.cfg,{},res,"local",hk)["ok"])
            sub.assert_not_called()

    def test_delayed_record(self):
        self.w.send_to.return_value=False
        self.w.enter_sent=True
        self.simulate("1",True)

    def test_focus_changed(self):
        w=main.QQWatcher("group")
        w._prepare_phone=Mock(return_value=True)
        w._phone_focus=Mock(return_value=False)
        with patch("qqwatch.auto") as ui:
            self.assertFalse(w.send_to("test","mock",stay=True))
            ui.SendKeys.assert_not_called()

    def test_only_one_enter(self):
        w=main.QQWatcher("group")
        w._prepare_phone=Mock(return_value=True)
        w._phone_focus=Mock(return_value=True)
        w.current_chat=Mock(return_value="test")
        w.last_messages=Mock(return_value=[])
        w._texts=Mock(return_value=["mock"])
        with patch("qqwatch.auto") as ui, patch("qqwatch.time.sleep"):
            ui.GetClipboardText.return_value="mock"
            ui.GetFocusedControl.return_value.ClassName="ProseMirror-focused"
            self.assertFalse(w.send_to("test","mock",stay=True))
            self.assertTrue(w.enter_sent)
            self.assertEqual([x.args[0] for x in ui.SendKeys.call_args_list],["{Ctrl}v","{Enter}"])

    def test_dry_run(self):
        with patch.object(main, 'load_config', return_value=self.cfg), patch.object(main, 'cmd_watch') as watch:
            main.main(['watch','--dry-run','--submit'])
            self.assertFalse(watch.call_args.args[0]['notify']['enabled'])
            self.assertFalse(watch.call_args.kwargs['submit'])
            self.assertTrue(self.cfg['notify']['enabled'])


if __name__ == '__main__':
    unittest.main()
