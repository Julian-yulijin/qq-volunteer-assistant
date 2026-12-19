"""Direct submission is deliberately outside the listener's prefill retry loop."""
import json
import features
import filler
import fill_js
import qqdocs_js

GUARD = r"""
(function(info){
  const stop=()=>JSON.stringify({ok:false,reason:'页面、题目或答案未核实，请本人处理'});
  if(location.href!==info.url || window.__volunteerDirect!==info.token) return stop();
  if(document.querySelector('iframe[src*="captcha"],.geetest_panel,[id*=captcha] canvas'))return stop();
  const docs=info.docs;
  const current=__DESCRIBE__;
  if(current!==JSON.stringify(info.questions))return stop();
  const fields=document.querySelectorAll(docs?'.question':'#divQuestion .field');
  const norm=s=>s.replace(/\s+/g,'');
  for(const q of info.questions){
    const f=fields[q.i], planned=info.plan.filter(x=>x.i===q.i);
    if(!f || !f.getClientRects().length || !planned.length)return stop();
    const c=docs?f.querySelector('.question-content'):f;
    if(!c)return stop();
    if(planned[0].kind==='text'){
      const inputs=c.querySelectorAll('textarea,input[type=text],input[type=tel],input[type=number],input:not([type])');
      const actual=inputs.length===1?inputs[0].value:docs&&!inputs.length?c.innerText.trim():null;
      if(q.options.length || !actual || actual!==planned[0].value)return stop();
    }else{
      let actual=[];
      if(docs){
        for(const node of c.querySelectorAll('.form-choice-option-text-content')){
          if(node.closest('.selected,[aria-checked=true],.checked,.form-choice-option-selected'))
            actual.push(norm(node.innerText));
        }
      }else if(q.hasSelect){
        actual=Array.from(c.querySelectorAll('select option:checked'),o=>norm(o.textContent));
      }else{
        for(const input of c.querySelectorAll('input:checked')){
          const parent=input.closest('.ui-radio,.ui-checkbox');
          if(!parent)return stop();
          actual.push(norm((parent.querySelector('.label')||parent).textContent));
        }
      }
      if(JSON.stringify(actual.sort())!==JSON.stringify(planned.map(x=>norm(x.value)).sort()))return stop();
    }
  }
  const buttons=docs?Array.from(document.querySelectorAll('button')).filter(b=>/提交/.test(b.innerText)):
    Array.from(document.querySelectorAll('#ctlNext,#submit_button,.submitbtn,button[type=submit],input[type=submit]'));
  if(buttons.length!==1 || !buttons[0].getClientRects().length ||
     !/^(提交|立即提交|确认提交)$/.test((buttons[0].innerText||buttons[0].value||'').trim()))return stop();
  if(docs && document.querySelector('input[type=checkbox]:not(:checked),[role=checkbox][aria-checked=false]'))return stop();
  delete window.__volunteerDirect;
  return __SUBMIT__;
})(__INFO__)
"""


def script_for(res,token,url):
    docs=res.platform=="qqdocs"
    js=qqdocs_js if docs else fill_js
    info=dict(url=url,token=token,questions=res.questions,plan=res.plan,docs=docs)
    return (GUARD.replace("__DESCRIBE__",js.DESCRIBE_JS.strip())
            .replace("__SUBMIT__",js.SUBMIT_JS.strip()).replace("__INFO__",json.dumps(info)))


def attempt(browser,res,fields,availability,token,attempted):
    if res.status!="ok":
        return
    try:
        reason=features.direct_reason(res,fields,availability)
        url=browser.eval("location.href")
        key=features.identity(url)
        if reason or not token or key!=features.identity(res.url) or key in attempted:
            res.status="manual"
            res.message=reason or "链接变化或曾尝试提交，请本人核对"
            return
        code=script_for(res,token,url)
        attempted.add(key)
        result=json.loads(browser.eval(code))
        if not result.get("ok"):
            res.status="manual"
            res.message=result.get("reason","请本人核对")
            return
        js=qqdocs_js if res.platform=="qqdocs" else fill_js
        if filler._wait_submit(browser,js):
            res.status,res.message="submitted","已识别到提交成功提示"
        else:
            res.status,res.message="unconfirmed","未确认成功，请核对网站记录，勿重复提交"
    except Exception as exc:
        res.status="unconfirmed"
        res.message=f"提交结果未知，请核对网站记录（{type(exc).__name__}）"
