from pathlib import Path
import socket,sys,json,tempfile,time
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"src"))
import filler,fill_js,cdp
url=(root/"reference/consent.html").resolve().as_uri()
with socket.socket() as s:
 s.bind(("127.0.0.1",0))
 port=s.getsockname()[1]
b=cdp.Browser(port=port,profile_dir=tempfile.mkdtemp(prefix="volunteer-check-"))
try:
 b.launch(headless=True)
 b.connect_page()
 b.navigate(url)
 assert b.wait_for("typeof state==='object' && location.protocol==='file:'")
 import main
 from types import SimpleNamespace
 from unittest.mock import Mock,patch
 w=Mock()
 w.current_chat.return_value='手机'
 w.send_to.return_value=True
 cfg={'notify':{'chat_name':'手机','timeout_s':4,'consent_on_one':True}}
 import consent
 results=[]
 names=b.eval('Array.from(document.querySelectorAll("option"),e=>e.textContent)')
 assert len(names)==29
 for k,name in enumerate(names):
  b.navigate("about:blank")
  b.navigate(url+"#"+str(k))
  assert b.wait_for("typeof state==='object'&&location.protocol==='file:'")
  marker=b.eval("window.__volunteerReviewId='mock'")
  r=SimpleNamespace(review_id=marker,review_target=b.target_id,review_url=b.eval("location.href"),platform="qqdocs" if k in (16,28) else "wjx",questions=[],plan=[],unresolved=[])
  w.last_messages.return_value=['确认编号 abc','1']
  with patch.object(consent,'urlsplit',return_value=SimpleNamespace(scheme='https',hostname='docs.qq.com' if k in (16,28) else 'v.wjx.cn')),patch.object(main.secrets,'token_hex',return_value='abc'),patch.object(main,'leave_cancelled_form',return_value=True):
   out=main.wait_phone_confirm(w,b,cfg,{},r,'local')
  state=json.loads(b.eval("JSON.stringify(state)"))
  ok=k not in (12,17,18,19,26)
  expected=3 if k==0 else 2 if k in (8,10,14) else 0 if k in (12,17,18,20,25,26) else 1
  passed=(state['accepted']==out['ok']==ok and state['clicks']==int(ok or k==26) and state['extra']==0
          and state['finalClicks']==(2 if k==8 else int(k in (7,9,14,20,25,28))) and state['toggles']==expected)
  results.append([name,passed,state,out['msg']])
  print('PASS' if passed else 'FAIL',name,state if not passed else '',flush=True)

 assert all(r[1] for r in results)
 first=b.target_id
 consent.preserve_tab(b)
 assert b.target_id!=first and any(t["id"]==first for t in b.targets())
 print("PASS 保留原标签页并切换到新页面")
finally:
 if b.ws:
  try:b.send("Browser.close",{},timeout=2)
  except Exception:pass
 b.shutdown()
 import shutil
 shutil.rmtree(b.profile_dir,ignore_errors=True)
