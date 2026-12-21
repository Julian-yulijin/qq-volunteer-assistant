"""腾讯文档收集表（docs.qq.com/form）的读取/填写/提交脚本。

结构与问卷星完全不同：.question / .question-title / .question-content / textarea，
选择题是 .form-choice-option-text-content 的 span。
"""

READY_JS = r"""
(function(){
  if(document.querySelectorAll('.question').length>0) return 'ready';
  var t=document.body?document.body.innerText:'';
  if(/已达收集上限|收集表已结束|已停止收集|表单不存在/.test(t)) return 'closed';
  return '';
})()
"""

DESCRIBE_JS = r"""
(function(){
  function norm(s){return (s||'').replace(/\s+/g,'');}
  var out=[];
  var qs=document.querySelectorAll('.question');
  for(var i=0;i<qs.length;i++){
    var q=qs[i];
    var t=q.querySelector('.question-title');
    var c=q.querySelector('.question-content');
    var opts=[];
    if(c){
      var os=c.querySelectorAll('.form-choice-option-text-content');
      for(var j=0;j<os.length;j++) opts.push(norm(os[j].innerText));
    }
    var ta=c?c.querySelector('textarea'):null;
    out.push({
      i:i,
      label:t?norm(t.innerText):'',
      type: opts.length? 'choice' : (ta? 'text' : 'unknown'),
      options: opts,
      required: !!(q.querySelector('.required-span, .required')) || /\\*/.test((q.innerText||'').slice(0,20)),
      textInput: !!((ta && !ta.disabled) || (!opts.length && c && c.querySelector(".form-simple-main"))),
      disabled: !!(ta && ta.disabled)
    });
  }
  return JSON.stringify(out);
})()
"""

APPLY_JS_TEMPLATE = r"""
(function(){
  var plan=__PLAN__;
  var res={filled:[],missed:[],errors:[]};
  function norm(s){return (s||'').replace(/\s+/g,'');}
  var qs=document.querySelectorAll('.question');
  for(var p=0;p<plan.length;p++){
    var it=plan[p], q=qs[it.i];
    if(!q){res.errors.push('no question '+it.i);continue;}
    var c=q.querySelector('.question-content');
    if(it.kind==='text'){
      var ta=c?c.querySelector('textarea'):null;
      if(!ta){res.missed.push(it.i+':no-textarea');continue;}
      if(ta.disabled){res.missed.push(it.i+':disabled');continue;}
      ta.focus();
      var d=Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value');
      d.set.call(ta, it.value);
      ta.dispatchEvent(new Event('input',{bubbles:true}));
      ta.dispatchEvent(new Event('change',{bubbles:true}));
      ta.dispatchEvent(new Event('blur',{bubbles:true}));
      if((ta.value||'')===it.value) res.filled.push(it.i+':text');
      else res.missed.push(it.i+':text-unset');
    } else if(it.kind==='choice'){
      var nv=norm(it.value), hit=null;
      var os=c?c.querySelectorAll('.form-choice-option-text-content'):[];
      for(var j=0;j<os.length;j++){
        var txt=norm(os[j].innerText);
        if(txt===nv){hit=os[j];break;}
      }
      if(!hit){
        for(var k=0;k<os.length;k++){
          var t2=norm(os[k].innerText);
          if(t2 && (t2.indexOf(nv)>=0 || nv.indexOf(t2)>=0)){hit=os[k];break;}
        }
      }
      if(!hit){res.missed.push(it.i+':choice');continue;}
      try{ hit.click(); }catch(e){}
      res.filled.push(it.i+':choice:'+nv);
    }
  }
  return JSON.stringify(res);
})()
"""

VERIFY_JS = r"""
(function(){
  var out={};
  var qs=document.querySelectorAll('.question');
  for(var i=0;i<qs.length;i++){
    var c=qs[i].querySelector('.question-content'), ok=false;
    if(c){
      var hasOpts = !!c.querySelector('.form-choice-option-text-content');
      if(hasOpts){
        ok = !!(c.querySelector('.selected,[aria-checked=true],.checked,.form-choice-option-selected'));
      } else {
        var ta=c.querySelector('textarea');
        if(ta && (ta.value||'').trim()!=='') ok=true;
        if(!ok){
          var t=(c.innerText||'').replace(/\s/g,'');
          if(t && t!=='未填写') ok=true;
        }
      }
    }
    out[i]= ok?'ok':'empty';
  }
  return JSON.stringify(out);
})()
"""

SUBMIT_JS = r"""
(function(){
  var bs=document.querySelectorAll('button');
  for(var i=0;i<bs.length;i++){
    var t=(bs[i].innerText||'').trim();
    if(/提交|立即提交|确认提交/.test(t)){
      if(bs[i].disabled) return JSON.stringify({ok:false,reason:'button-disabled:'+t});
      bs[i].click();
      return JSON.stringify({ok:true,button:t});
    }
  }
  for(var j=0;j<bs.length;j++){
    var t2=(bs[j].innerText||'').trim();
    if(/已达收集上限|已结束|已停止/.test(t2)) return JSON.stringify({ok:false,reason:t2});
  }
  return JSON.stringify({ok:false,reason:'no-submit-button'});
})()
"""

SUCCESS_JS = r"""
(function(){
  var t=document.body?document.body.innerText:'';
  if(/提交成功|感谢您的填写|填写成功/.test(t)) return true;
  if(/再填一份/.test(t) && /查看详情/.test(t)) return true;
  if(/#\/submit-result/.test(location.href) && /已提交/.test(t)) return true;
  return false;
})()
"""

FAIL_JS = r"""
(function(){
  var t=document.body?document.body.innerText:'';
  var pats=[/已达收集上限/,/收集表已结束/,/已停止收集/,/表单不存在/,/已删除/];
  for(var i=0;i<pats.length;i++) if(pats[i].test(t)) return pats[i].source;
  return '';
})()
"""
