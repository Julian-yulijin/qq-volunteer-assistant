"""Bounded, single-request consent workflow for phone reply 1 / hotkey confirm."""
import json
import time
from urllib.parse import urlsplit
import fill_js
import qqdocs_js

STEP=r"""
(function(g){
 const ret=(action,detail='')=>JSON.stringify({action,detail});
 const stop=t=>ret('stop',t);
 const wait=t=>ret('wait',t);
 if(location.href!==g.url||window.__volunteerReviewId!==g.id)return wait('原问卷已切换或已刷新');
 const show=e=>!!(e&&e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden');
 const norm=t=>(t||'').replace(/[\s*＊]/g,'').replace(/^(必选|必填)[:：]?/,'').replace(/[。！.]+$/,'');
 if(__VERIFY__)return stop('请本人完成验证');
 const state=window.__volunteerConsent?.id===g.id?window.__volunteerConsent:
     (window.__volunteerConsent={id:g.id,touched:new WeakSet(),buttons:new WeakSet(),signatures:new Set()});
 const scopes=[document];
 for(const node of document.querySelectorAll('*')) if(node.shadowRoot)scopes.push(node.shadowRoot);
 const find=(ss,sel)=>ss.flatMap(s=>Array.from(s.querySelectorAll(sel)));
 const modalSel='dialog[open],[role=dialog],[role=alertdialog],[aria-modal=true],.layui-layer,.weui-dialog,.van-dialog,.ant-modal,.el-dialog,.dui-modal,.modal,.dialog,.popup,.wjx-dialog';
 const modals=find(scopes,modalSel).filter(show);
 const current=modals.filter(e=>!modals.some(x=>x!==e&&e.contains(x)));
 if(current.length>1)return stop('存在多个弹窗');
 const modal=current[0];
 const roots=modal?[modal,...scopes.slice(1).filter(s=>modal.contains(s.host))]:scopes;
 const outside=/营销|推广|广告|新闻|第三方|共享|转让|公开|对外提供|订阅|推送|人脸|定位|通讯录|肖像|照片|商业|其他用途|其它用途|征信|支付|扣费/;
 const opt=/可选|非必填|非必选|选填|自愿订阅/;
 const ordinary=/^(?:我|本人)?(?:确认提交|(?:已)?(?:确认|核对)以上信息无误)$/;
 const policy=/^(?:我|本人)?(?:已经|已)?(?:仔细|认真|充分)?(?:阅读|知悉|了解|查看|阅知)?(?:并|且)?(?:同意|接受|同意并接受)《?(?:本次活动|本次报名|问卷星|腾讯文档|本问卷|本表单|活动报名)?(?:隐私政策|隐私保护政策|隐私保护指引|隐私协议|隐私声明|个人信息保护政策|个人信息保护指引|个人信息收集及使用说明|个人信息处理规则|隐私条款|报名隐私政策|个人信息收集说明|隐私保护声明)》?(?:[,，]允许收集报名信息)?$/;
 const collection=/^(?:我|本人)?(?:同意|允许|授权|同意授权)(?:本次活动主办方|活动主办方|主办方|组织方|问卷发布者|表单创建者)?(?:为本次报名|为本次活动报名)?(?:收集|处理|使用|收集并使用|收集和使用|收集及使用)(?:我的|本人|本人的)?(?:本次)?(?:活动)?(?:报名信息|报名资料|报名所需的?个人信息|个人信息[,，]?(?:仅)?用于本次(?:活动)?报名)$/;
 const pair='《填答者协议》和《隐私条款》';
 const combined=t=>g.wjx&&['我已阅读并同意'+pair,'我已阅读并同意问卷星'+pair].includes(t);
 const related=t=>combined(t)||policy.test(t)||collection.test(t)||ordinary.test(t);
 const controls='input[type=checkbox],[role=checkbox],[aria-checked][role=switch],.checkbox,.check-box,.checkBox,.weui-check,.van-checkbox,.el-checkbox,.ant-checkbox,.ui-checkbox,[data-checkbox],.check-icon,.checkbox-icon';
 const candidates=[];
 let recognized=0;
 for(const e of find(roots,controls)){
   if(e.closest('#captcha,#captchaOut,#captchaWrap,[class*="captcha" i],[id*="captcha" i],[class*="geetest" i]'))continue;
   if(e.querySelector('input[type=checkbox],[role=checkbox]'))continue;
   if(!e.matches('input,[role],[aria-checked]')&&e.querySelector(controls))continue;
   const label=e.labels?.[0]||e.closest('label');
   const wrap=label||e.closest('.ui-checkbox,.consent,.agreement,.privacy,.check-row,.van-checkbox,.el-checkbox,.ant-checkbox-wrapper')||e.parentElement;
   if(!show(e)&&!show(label)&&!(show(wrap)&&wrap!==document.body&&wrap.querySelectorAll('input[type=checkbox]').length===1))continue;
   const byId=(e.getAttribute('aria-labelledby')||'').split(/\s+/).map(id=>e.getRootNode().getElementById(id)?.textContent||'').join('');
   const title=norm(e.closest('.field,.question')?.querySelector('.field-label,.question-title')?.innerText);
   let text=norm(label?.innerText||byId||e.getAttribute('aria-label')||e.innerText);
   if(g.wjx && !modal && !combined(text)){
     let ancestor=e.parentElement;
     for(let i=0;i<3&&ancestor&&ancestor!==document.body;i++,ancestor=ancestor.parentElement){
       const nearbyText=norm(ancestor.innerText);
       if(combined(nearbyText)&&ancestor.querySelectorAll('input[type=checkbox],[role=checkbox]').length<=1){
         text=nearbyText;break;
       }
     }
   }
   if(!text&&wrap&&wrap!==document.body)text=norm(wrap.innerText);
   if(/^(同意|我同意|已阅读并同意)$/.test(text)&&related(title))text=title;
   const nearby=e.closest('.agreement,.consent,.privacy,.check-row,.ui-checkbox,.van-checkbox,.el-checkbox');
   const context=norm(nearby?.innerText||(wrap===document.body?'':wrap?.innerText));
   const required=e.required||e.getAttribute('aria-required')==='true'||e.closest('[req="1"],[data-required=true]')||/必选|必填/.test(context);
   const checked=()=>e.checked===true||e.getAttribute('aria-checked')==='true'||
     (!e.matches('input')&&!e.hasAttribute('aria-checked')&&
      (e.matches('.selected,.checked,.is-checked,.active,[data-checked=true]')||e.getAttribute('data-state')==='checked'));
   if(opt.test(text)||opt.test(context)){
     if(required&&!checked())return stop('方框要求不明确');
     continue;
   }
   if(outside.test(text+title)||outside.test(context)&&related(text)){
     if(!checked()&&required)return stop('存在额外必选授权，请本人处理');
     continue;
   }
   if(!related(text)){
     if(!checked()&&(required&&!e.closest('.field,.question')||/授权|隐私|收集|个人信息/.test(text+title)))
        return stop('未识别的授权或必选项');
     continue;
   }
   if(title&&!related(title)&&! /^(?:隐私政策|隐私保护|个人信息保护|隐私授权|报名信息授权|授权声明|隐私声明|个人信息授权|信息确认)$/.test(title))return stop('题内授权范围不明确');
   recognized++;
   if(!checked())candidates.push({e,label,checked});
 }
 if(modal&&outside.test(norm(modal.innerText)))return stop('弹窗涉及额外授权');
 if(candidates.length){
   const {e,label,checked}=candidates[0];
   if(state.touched.has(e))return wait('等待勾选状态生效');
   if(e.disabled||e.closest('[aria-disabled=true]'))return wait('方框仍不可用');
   state.touched.add(e);
   (label&&!show(e)?label:e).click();
   return ret('box',checked()?'已勾选':'等待页面更新');
 }
 const buttons=find(roots,'button,[role=button],input[type=submit],input[type=button],.layui-layer-btn0,.weui-dialog__btn_primary,#ctlNext,#submit_button,.submitbtn').filter(show);
 const buttonText=b=>norm(b.innerText||b.value||b.getAttribute('aria-label'));
 if(modal){
   const content=norm(modal.innerText);
   const agreement=g.wjx && /^(?:提示)?[×x]?(?:请阅读并同意问卷星)《填答者协议》和《隐私条款》[。！]?(?:取消同意并继续|同意并继续取消)$/.test(content.replace(/^[×x]/,''));
   if(!recognized&&!agreement&&!/^(?:提示|确认提交)?(?:是否确认提交|确定提交|确认提交|确定要提交)(?:本次)?(?:你的|您的)?(?:问卷|报名|答卷|表单|结果)?[吗？?。]*(?:取消)?(?:确认提交|确认|确定|提交)(?:取消)?$/.test(content))return wait('未能核实弹窗内容');
   const agreementButtons=agreement?[...modal.querySelectorAll('button,a,[role=button],input[type=button],.layui-layer-btn0,.layui-layer-btn1,.btn')].filter(b=>show(b)&&buttonText(b)==='同意并继续'&&!b.matches('a[href^="http"]')):[];
   const eligible=agreement?agreementButtons:buttons.filter(b=>/^(确认并完成|同意并提交|确认提交|提交|确定|确认|同意|同意并继续|继续提交|完成提交)$/.test(buttonText(b)));
   if(eligible.length!==1)return wait('弹窗确认按钮不唯一');
   const b=eligible[0],key=content+buttonText(b);
   if(state.buttons.has(b)||state.signatures.has(key))return wait('已点击弹窗，等待结果');
   if(b.disabled||b.getAttribute('aria-disabled')==='true')return wait('等待弹窗按钮启用');
   state.buttons.add(b);state.signatures.add(key);b.click();
   return ret('modal');
 }
 if(!g.settled&&!g.sent)return wait('等待控件稳定');
 if(g.sent)return wait('提交后未识别到成功提示');
 const primary=buttons.filter(b=>/^(提交|提交报名|立即提交|提交问卷|确认提交|完成提交|提交答卷|报名提交)$/.test(buttonText(b)));
 if(primary.length!==1)return wait('未找到唯一的提交按钮');
 const b=primary[0];
 if(b.disabled||b.getAttribute('aria-disabled')==='true')return wait('提交按钮未启用');
 if(state.sent)return stop('本次已尝试提交，不重复点击');
 if(g.wjx)try{
   const mv={bubbles:true,cancelable:true,view:window};
   b.dispatchEvent(new MouseEvent('mouseover',mv));
   const f=document.querySelector('#divQuestion .field');
   if(f)f.dispatchEvent(new MouseEvent('mouseover',mv));
 }catch(e){}
 state.sent=true;b.click();
 return ret('sent');
})(__ARGS__)
""".replace("__VERIFY__",fill_js.VERIFICATION_JS.strip())


def reply_submit(browser,platform,review):
    js=qqdocs_js if platform=="qqdocs" else fill_js
    out=dict(clicked=False,confirmed=False,message="请本人核对网页")
    p=urlsplit(review.review_url)
    trusted={"docs.qq.com"} if platform=="qqdocs" else {"www.wjx.cn","v.wjx.cn"}
    if not (p.scheme=="https" and p.hostname in trusted):
        out["message"]="非预期问卷域名，停止提交"
        return out
    args=dict(url=review.review_url,id=review.review_id,sent=False,wjx=platform=="wjx")
    deadline=time.monotonic()+15
    settled_at=time.monotonic()+.32
    boxes=dialogs=0
    last="等待页面就绪"
    try:
        while time.monotonic()<deadline:
            if browser.target_id!=review.review_target or not review.review_id:
                last="原页面已切换"
                break
            try:
                if (out["clicked"] or dialogs) and browser.eval(js.SUCCESS_JS,timeout=2):
                    out.update(confirmed=True,message="提交成功")
                    return out
                if browser.eval(js.FAIL_JS,timeout=2):
                    last="报名页已关闭或名额已满"
                    break
            except Exception:
                time.sleep(.15)
                continue
            args["settled"]=time.monotonic()>=settled_at
            event=json.loads(browser.eval(STEP.replace("__ARGS__",json.dumps(args)),timeout=3))
            action=event["action"]
            if action=="sent":
                args["sent"]=out["clicked"]=True
            elif action=="box":
                settled_at=time.monotonic()+.35
                boxes+=1
            elif action=="modal":
                settled_at=time.monotonic()+.35
                dialogs+=1
            elif action in ("wait","stop"):
                last=event["detail"]
                if action=="stop":break
            if boxes>=12 or dialogs>=5:
                last="确认步骤过多"
                break
            time.sleep(.12)
        out["message"]=last+"，请在原网页核对"
    except Exception as exc:
        out["message"]="提交结果不明，请核对网页："+type(exc).__name__
    finally:
        print(f"[回复1] 方框点击={boxes} 弹窗确认={dialogs} 主提交={out['clicked']} 结果={out['message']}",flush=True)
        if not out["confirmed"]:
            browser.ensure_visible()
    return out


def preserve_tab(browser):
    """Keep the unresolved form intact and direct the listener to a fresh tab."""
    old=browser.target_id
    new=browser.send("Target.createTarget",{"url":"about:blank","background":True})["targetId"]
    target=next(t for t in browser.targets() if t["id"]==new and t["type"]=="page")
    if new==old:
        raise RuntimeError("未创建新页面")
    previous=browser.ws
    browser._ws_connect(target["webSocketDebuggerUrl"])
    browser.target_id=new
    previous.close()
    if browser.eval("location.href")!="about:blank":
        raise RuntimeError("新页面状态异常")
