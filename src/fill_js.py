"""注入到报名页的 JS：先 describe（看清题目），再 apply（按计划填写）。"""

# 返回 JSON 字符串：[{i, label, type, options, required}]
DESCRIBE_JS = r"""
(function(){
  function norm(s){return (s||'').replace(/\s+/g,'');}
  function labelOf(f){
    var t=f.querySelector('.field-label .topichtml');
    if(t) return norm(t.textContent);
    var l=f.querySelector('.field-label');
    if(!l) return '';
    return norm(l.textContent.replace(/^\s*\*?\s*\d+\.?\s*/,''));
  }
  var out=[];
  var fields=document.querySelectorAll('#divQuestion .field');
  for(var i=0;i<fields.length;i++){
    var f=fields[i];
    var type=f.getAttribute('type')||'';
    var opts=[];
    var nodes=f.querySelectorAll('.ui-radio, .ui-checkbox');
    for(var j=0;j<nodes.length;j++){
      var lab=nodes[j].querySelector('.label');
      opts.push(norm(lab?lab.textContent:nodes[j].textContent));
    }
    var sel=f.querySelector('select');
    if(sel){
      for(var k=0;k<sel.options.length;k++){
        var ot=norm(sel.options[k].textContent);
        if(ot && !/^请选择/.test(ot)) opts.push(ot);
      }
    }
    var ta=f.querySelector('textarea');
    var ti=f.querySelector('input[type=text], input[type=tel], input[type=number], input:not([type])');
    out.push({
      i:i,
      label:labelOf(f),
      type:type,
      options:opts,
      required:(f.getAttribute('req')==='1'),
      textInput: !!(ta||ti),
      multi: !!f.querySelector('.ui-checkbox'),
      hasSelect: !!sel
    });
  }
  return JSON.stringify(out);
})()
"""

# 入参为 JSON 字符串 {"plan":[{"i":0,"kind":"text","value":"x"} | {"i":6,"kind":"choice","value":"男"}]}
# 返回 JSON 字符串 {"filled":[], "missed":[], "errors":[]}
APPLY_JS_TEMPLATE = r"""
(function(){
  var plan=__PLAN__;
  var res={filled:[],missed:[],errors:[]};
  function norm(s){return (s||'').replace(/\s+/g,'');}
  function setVal(el,v){
    var proto = (el.tagName==='TEXTAREA')?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;
    var d=Object.getOwnPropertyDescriptor(proto,'value');
    if(d&&d.set){d.set.call(el,v);} else {el.value=v;}
    el.dispatchEvent(new Event('input',{bubbles:true}));
    el.dispatchEvent(new Event('change',{bubbles:true}));
    el.dispatchEvent(new KeyboardEvent('keyup',{bubbles:true}));
    el.dispatchEvent(new Event('blur',{bubbles:true}));
  }
  var fields=document.querySelectorAll('#divQuestion .field');
  for(var p=0;p<plan.length;p++){
    var item=plan[p];
    var f=fields[item.i];
    if(!f){res.errors.push('no field '+item.i);continue;}
    try{
      if(item.kind==='text'){
        var el=f.querySelector('textarea')||f.querySelector('input[type=text]')||f.querySelector('input[type=tel]')||f.querySelector('input[type=number]')||f.querySelector('input:not([type])');
        if(!el){res.missed.push(item.i+':text');continue;}
        el.focus(); setVal(el,item.value); el.blur();
        if((el.value||'')===item.value){res.filled.push(item.i+':text');}else{res.missed.push(item.i+':text-unset');}
      } else if(item.kind==='choice'){
        var nv=norm(item.value);
        var nodes=f.querySelectorAll('.ui-radio, .ui-checkbox');
        var hit=null;
        for(var j=0;j<nodes.length;j++){
          var lab=nodes[j].querySelector('.label');
          var txt=norm(lab?lab.textContent:nodes[j].textContent);
          if(txt && txt===nv){hit=nodes[j];break;}
        }
        if(hit){
          var inp=hit.querySelector('input[type=radio],input[type=checkbox]');
          if(!inp || !inp.checked){
            var anchor=hit.querySelector('a.jqradio,a.jqcheck')||hit.querySelector('.label')||hit;
            anchor.click();
            if(inp && !inp.checked && !inp.disabled) inp.click();
          }
          if(inp && !inp.checked){res.missed.push(item.i+':choice-unchecked');continue;}
          res.filled.push(item.i+':choice:'+nv);
        } else {
          var sel=f.querySelector('select');
          if(sel){
            var done=false;
            for(var k=0;k<sel.options.length;k++){
              if(norm(sel.options[k].textContent)===nv){
                sel.selectedIndex=k; sel.dispatchEvent(new Event('change',{bubbles:true})); done=true; break;
              }
            }
            if(done){res.filled.push(item.i+':select:'+nv);} else {res.missed.push(item.i+':choice');}
          } else {res.missed.push(item.i+':choice');}
        }
      }
    }catch(e){res.errors.push(item.i+':'+e.message);}
  }
  return JSON.stringify(res);
})()
"""

# 检查每题是否已有答案；返回 {i: "ok"/"empty"} 形式
VERIFY_JS = r"""
(function(){
  var out={};
  var fields=document.querySelectorAll('#divQuestion .field');
  for(var i=0;i<fields.length;i++){
    var f=fields[i];
    var ok=false;
    var checked=f.querySelector('input[type=radio]:checked, input[type=checkbox]:checked');
    var ti=f.querySelector('input[type=text], input[type=tel], input[type=number], textarea, input:not([type])');
    var sel=f.querySelector('select');
    if(checked) ok=true;
    else if(ti && (ti.value||'').trim()!=='') ok=true;
    else if(sel && sel.selectedIndex>0) ok=true;
    out[i]= ok?'ok':'empty';
  }
  return JSON.stringify(out);
})()
"""

# 提交：问卷星主按钮为 #ctlNext（老版为 #submit_button / .submitbtn）
VERIFICATION_JS = r"""
(function(){
  const visible=e=>e.getClientRects().length && getComputedStyle(e).visibility!=='hidden';
  return Array.from(document.querySelectorAll(
    '#captcha iframe,#captchaWrap iframe,iframe[src*="captcha"],#captcha canvas,#captcha [role="checkbox"],#captcha input,#captchaTit,#captchabtn,.geetest_panel,.tcaptcha-transform'
  )).some(e=>visible(e) && (e.matches("iframe,canvas,input,[role=checkbox]") || e.innerText.trim() || e.childElementCount));
})()
"""

SUBMIT_JS = r"""
(function(){
  const fail=reason=>JSON.stringify({ok:false,reason});
  const b=document.querySelector('#ctlNext')||document.querySelector('#submit_button')||document.querySelector('.submitbtn')||document.querySelector('button[type=submit],input[type=submit]');
  if(!b) return fail('找不到提交按钮');
  if(__VERIFY__) return fail('请在浏览器中手动完成验证');
  const visible=e=>e.getClientRects().length && getComputedStyle(e).visibility!=='hidden';
  const boxes=Array.from(document.querySelectorAll('input[type=checkbox],[role=checkbox]')).filter(e=>
    !e.closest('.field,#captchaOut,#captchaWrap,#captcha,[class*="captcha"],[id*="captcha"],[class*="geetest"]')
    && !(e.matches('[role=checkbox]') && e.querySelector('input[type=checkbox]'))
  );
  for(const e of boxes){
    const label=e.labels?.[0]||e.closest('label');
    if(!visible(e) && !(label && visible(label))) continue;
    const checked=()=>e.checked===true || e.getAttribute('aria-checked')==='true';
    if(checked()) continue;
    const text=(label?.innerText||e.getAttribute('aria-label')||e.innerText||'').replace(/\s+/g,'').replace(/[。！]$/,'');
    if(!/^(确认提交|我确认提交|我已确认以上信息无误|我确认以上信息无误|我已核对以上信息无误)$/.test(text)){
      if(e.required || e.getAttribute('aria-required')==='true') return fail('请手动核对必选方框');
      continue;
    }
    if(e.disabled || e.getAttribute('aria-disabled')==='true') return fail('确认方框不可用');
    e.click();
    if(!checked()) return fail('确认方框未勾选，请手动核对');
  }
  if(!visible(b) || b.disabled || b.getAttribute('aria-disabled')==='true') return fail('提交按钮尚不可用，请手动核对');
  const txt=(b.innerText||b.value||'').trim();
  // 问卷星用页面上的 mouseover 次数判断是否人工提交；脚本点击前先派发同样的悬停事件
  try{
    const mv={bubbles:true,cancelable:true,view:window};
    b.dispatchEvent(new MouseEvent('mouseover',mv));
    const f=document.querySelector('#divQuestion .field');
    if(f) f.dispatchEvent(new MouseEvent('mouseover',mv));
  }catch(e){}
  b.click();
  return JSON.stringify({ok:true,button:txt});
})()
""".replace("__VERIFY__", VERIFICATION_JS.strip())

# 判断是否已到"提交成功"页
SUCCESS_JS = r"""
(function(){
  var bodyText=document.body?document.body.innerText:'';
  var pats=[/提交成功/,/提交已成功/,/感谢您的参与/,/答卷已提交/,/已经提交/];
  for(var i=0;i<pats.length;i++){ if(pats[i].test(bodyText)) return true; }
  if(document.querySelector('#divdsc, #divAwardAfter, .submit-success, .success-page')) return true;
  return false;
})()
"""

# 页面就绪：出现题目，或已经出现"满/停止"之类结论（避免干等超时）
READY_JS = r"""
(function(){
  if(document.querySelectorAll('#divQuestion .field').length>0) return 'ready';
  var t=document.body?document.body.innerText:'';
  if(/已达到.{0,10}最大填写份数|不能再接受新的答卷|问卷已停止|已停止回收|问卷不存在|已关闭/.test(t)) return 'closed';
  return '';
})()
"""

# 页面级失败信号（名额满/已停止/已关闭）
FAIL_JS = r"""
(function(){
  var t=document.body?document.body.innerText:'';
  var pats=[/已达到.{0,10}最大填写份数/,/不能再接受新的答卷/,/问卷已停止/,/已停止回收/,/问卷不存在/,/已关闭/];
  for(var i=0;i<pats.length;i++){ if(pats[i].test(t)) return pats[i].source; }
  return '';
})()
"""

# 问卷星残留草稿弹窗「您之前已经回答了部分题目，是否继续上次回答？」：点「取消」按当前信息重填
DISMISS_DRAFT_JS = r"""
(function(){
  var layers=[].slice.call(document.querySelectorAll('.layui-layer')).filter(function(e){
    return e.getBoundingClientRect().width>0 && /继续上次回答/.test(e.innerText||'');
  });
  if(!layers.length) return 'none';
  var btns=layers[0].querySelectorAll('a,button');
  for(var i=0;i<btns.length;i++){
    if(/^\s*取消\s*$/.test((btns[i].innerText||'').trim())){ btns[i].click(); return 'cancelled'; }
  }
  return 'no-btn';
})()
"""
