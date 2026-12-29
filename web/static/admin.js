'use strict';
const $=id=>document.getElementById(id);
const text=(id,value)=>{$(id).textContent=value};
const fmt=t=>t?new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}).format(t*1000):'—';
const tierName=t=>t==='vip'?'VIP 会员':'普通会员';
let giftDays, mail, contact, vipOnly, pageNo=1, requestSeq=0, searchTimer, noticeTimer, captchaId;
for(const el of document.querySelectorAll('[data-icon]')){
    el.innerHTML='<svg aria-hidden="true"><use href="/static/icons.svg#'+el.dataset.icon+'"></use></svg>';
}
function notice(msg){
    text('notice',msg);$('notice').hidden=false;clearTimeout(noticeTimer);
    noticeTimer=setTimeout(()=>{$('notice').hidden=true},3800)
}
function feedback(id,msg,bad=false){
    text(id,msg);$(id).classList.toggle('bad',bad)
}
function deny(logged){
    $('dashboard').hidden=true;$('access').hidden=false;$('loading').hidden=true;
    $('logout').hidden=!logged;$('login').hidden=logged;
    text('accessTitle',logged?'没有管理权限':'管理员登录');
    text('accessText',logged?'当前账号没有管理权限。请退出后使用管理员账号登录。':'请使用有管理权限的观澜账号登录。');
    $('rows').replaceChildren();$('key').value='';$('login').reset();$('confirm').close()
}
async function api(data,path='admin'){
    const res=await fetch('/api/'+path,{method:'POST',headers:{'Content-Type':'application/json'},cache:'no-store',body:JSON.stringify(data)});
    const body=await res.json().catch(()=>({}));
    if(!res.ok||body.error){
        if(path==='admin'&&[401,403].includes(res.status))deny(res.status===403);
        throw Object.assign(Error(body.error||(res.status===429?'操作频繁，请稍后再试':'暂时无法处理请求')),{detail:body,status:res.status})
    }
    return body
}
function confirmAction(title,message){
    const box=$('confirm');
    text('title',title);text('question',message);box.returnValue='';
    return new Promise(resolve=>{
        box.onclose=()=>resolve(box.returnValue==='yes');
        box.showModal()
    })
}
function selectTab(){
    const current=['#mail','#contact'].includes(location.hash)?location.hash.slice(1):'users';
    for(const [id,tab] of [['users','userTab'],['mail','mailTab'],['contact','contactTab']]){
        $(id).hidden=current!==id;
        $(tab).classList.toggle('active',current===id)
    }
}
window.addEventListener('hashchange',selectTab);
selectTab();
function showMail(cfg){
    mail=cfg;
    $('sender').value=cfg.sender;
    $('key').value='';
    $('key').placeholder=cfg.configured?'已加密保存，留空则保留原密钥':'re_…';
    $('enabled').checked=cfg.enabled;
    $('remove').hidden=!cfg.configured;
    text('keyHelp',cfg.changed?'上次保存于 '+fmt(cfg.changed)+'（北京时间）':'密钥在服务器加密保存，保存后无法查看。');
    text('state',cfg.enabled?'已启用':cfg.configured?'已暂停':'未配置');
    $('state').classList.toggle('on',cfg.enabled);
    $('mailDot').classList.toggle('on',cfg.enabled)
}
function cell(tr,value){
    const td=tr.insertCell();td.textContent=value;return td
}
function child(parent,tag,value,cls=''){
    const node=document.createElement(tag);
    node.textContent=value;node.className=cls;parent.append(node);return node
}
function render(d){
    text('me',d.email);text('total',d.total);text('normal',d.total-d.vip);text('vip',d.vip);
    if(giftDays!==d.giftDays){
        $('giftUnit').value=[0,7,-1,-3,-6,-12].includes(d.giftDays)?String(d.giftDays):'custom';
        $('giftDays').value=d.giftDays>0?d.giftDays:'';
        $('giftUnit').onchange()
    }
    giftDays=d.giftDays;
    text('giftState',(giftDays?'当前赠送 '+giftLabel(giftDays):'当前未开放')+' · 功能上线后注册的用户限领一次，可随时暂停发放。');
    vipOnly=d.vipOnly;
    $('policy').setAttribute('aria-checked',String(vipOnly));
    text('policyText',vipOnly?'仅 VIP 和管理员可用':'所有登录用户可用');
    if(!mail)showMail(d.mail);
    if(contact===undefined||$('contactEmail').value===contact){
        contact=d.contact||'';
        $('contactEmail').value=contact
    }
    $('rows').replaceChildren();
    for(const u of d.users){
        const tr=$('rows').insertRow(),info=cell(tr,u.email);
        if(u.admin)child(info,'b','管理员');
        child(info,'code',u.id);
        const level=cell(tr,'');
        child(level,'span',tierName(u.tier),'tag '+u.tier);
        if(u.tier==='vip')child(level,'small',u.vip_until?fmt(u.vip_until)+' 到期':'长期有效');
        cell(tr,fmt(u.created));cell(tr,fmt(u.last_login));
        const controls=cell(tr,''),sel=child(controls,'select','');
        sel.setAttribute('aria-label',u.email+' 会员期限');
        for(const [val,label] of [['','选择权限'],['normal','普通会员'],['7d','VIP 7 天'],['1m','VIP 1 个月'],['3m','VIP 3 个月'],['6m','VIP 半年'],['12m','VIP 一年'],['long','VIP 长期']]){
            child(sel,'option',label).value=val
        }
        const b=child(controls,'button','应用');
        b.disabled=true;sel.onchange=()=>b.disabled=!sel.value;
        b.onclick=async()=>{
            const target=sel.value==='normal'?'normal':'vip',duration=target==='vip'?sel.value:'long';
            if(!await confirmAction('修改会员权限','将 '+u.email+' 设为'+sel.selectedOptions[0].textContent+'？原有期限将被替换，管理权限不变。'))return;
            b.disabled=true;
            try{
                await api({op:'tier',target:u.id,previous:u.tier,previousUntil:u.vip_until,tier:target,duration});
                notice('已调整为'+tierName(target));await loadUsers()
            }catch(e){notice(e.message)}finally{b.disabled=false}
        }
    }
    pageNo=d.page;
    $('empty').hidden=!!d.users.length;
    const pages=Math.max(1,Math.ceil(d.count/20));
    text('page',d.page+' / '+pages);text('count','共 '+d.count+' 位用户');
    $('prev').disabled=d.page<=1;$('next').disabled=d.page>=pages;
    $('dashboard').hidden=false;$('access').hidden=true;$('logout').hidden=false;$('loading').hidden=true
}
async function loadUsers(page=pageNo){
    const seq=++requestSeq;
    try{
        const d=await api({op:'list',page,query:$('query').value,tier:$('tier').value});
        if(seq===requestSeq)render(d)
    }catch(e){
        if([401,403].includes(e.status))return;
        if(!$('loading').hidden)text('loading','连接失败，请刷新页面重试。');
        notice(e.message)
    }
}
$('query').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>loadUsers(1),250)};
$('tier').onchange=()=>loadUsers(1);
$('next').onclick=()=>loadUsers(pageNo+1);
$('prev').onclick=()=>loadUsers(pageNo-1);
$('refresh').onclick=()=>loadUsers();
const giftLabel=d=>d<0?-d+' 个月':d+' 天';
$('giftUnit').onchange=()=>{$('customDays').hidden=$('giftDays').disabled=$('giftUnit').value!=='custom'};
$('giftForm').onsubmit=async e=>{
    e.preventDefault();
    const days=$('giftUnit').value==='custom'?$('giftDays').valueAsNumber:Number($('giftUnit').value),button=e.target.querySelector('button');
    if(!await confirmAction('修改新用户礼包',days?'将未领取的礼包设为 '+giftLabel(days)+' VIP？已领取的权益不变。':'关闭新用户礼包？已领取的权益不变。'))return;
    button.disabled=true;
    try{await api({op:'gift',days,previous:giftDays});await loadUsers();notice('礼包设置已更新')}
    catch(err){notice(err.message)}finally{button.disabled=false}
};
$('policy').onclick=async()=>{
    const target=!vipOnly;
    if(!await confirmAction('调整 AI 深度报告权限',target?'开启后，普通会员无法使用账号内的模型生成 AI 深度报告。已保存的配置不会删除。':'允许所有登录用户使用自己配置的模型生成 AI 深度报告？'))return;
    $('policy').disabled=true;
    try{await api({op:'policy',vipOnly:target});await loadUsers();notice('权限设置已更新')}
    catch(e){notice(e.message)}finally{$('policy').disabled=false}
};
$('contactForm').onsubmit=async e=>{
    e.preventDefault();
    const input=$('contactEmail'),value=input.value.trim();
    if(!value&&contact&&!await confirmAction('撤下联系邮箱','保存后，网页和安卓 APP 将不再显示原地址。确认撤下？'))return;
    input.disabled=$('saveContact').disabled=true;
    try{
        const d=await api({op:'contact',contact:value,previous:contact});
        input.value=contact=d.contact;
        feedback('contactResult',contact?'已保存，重新打开系统设置即可查看。':'联系邮箱已撤下。')
    }catch(err){feedback('contactResult',err.message,true)}
    finally{input.disabled=$('saveContact').disabled=false}
};
$('contactEmail').oninput=()=>feedback('contactResult','');
async function configAction(remove){
    const key=$('key').value.trim(),enabled=$('enabled').checked;
    if(remove&&!await confirmAction('删除发信密钥','删除后将停用注册和找回密码的验证码邮件。确认删除？'))return;
    if(!remove&&mail.enabled&&!enabled&&!await confirmAction('暂停验证码发信','暂停后无法通过邮箱注册或重置密码。确认暂停？'))return;
    $('save').disabled=$('remove').disabled=true;
    try{
        const d=await api({op:'mail',key:remove?'':key,enabled:!remove&&enabled,remove,version:mail.version});
        showMail(d.mail);feedback('tested','');
        feedback('saved',remove?'已删除密钥并停用发信。':enabled?'配置已保存并启用。请通过测试邮件确认投递。':'配置已保存，验证码发信已关闭。')
    }catch(e){feedback('saved',e.message,true)}
    finally{$('save').disabled=$('remove').disabled=false}
}
$('config').onsubmit=e=>{e.preventDefault();configAction(false)};
$('remove').onclick=()=>configAction(true);
$('test').onsubmit=async e=>{
    e.preventDefault();
    const button=$('test').querySelector('button');
    button.disabled=true;feedback('tested','正在提交测试邮件…');
    try{
        await api({op:'test',key:$('key').value.trim(),recipient:$('recipient').value.trim(),version:mail.version});
        feedback('tested','Resend 已接受请求，请检查收件箱和垃圾邮件。')
    }catch(e){feedback('tested',e.message,true)}
    finally{button.disabled=false}
};
$('login').onsubmit=async e=>{
    e.preventDefault();const form=e.target,b=form.querySelector('button');
    b.disabled=true;text('error','');
    try{
        await api({action:'login',...Object.fromEntries(new FormData(form)),captchaId},'account');
        location.reload()
    }catch(err){
        text('error',err.message);
        if(err.detail?.captchaId){
            captchaId=err.detail.captchaId;
            $('challenge').hidden=false;
            $('challenge').querySelector('img').src=err.detail.image;
            const field=form.elements.captcha;field.required=true;field.value='';field.focus()
        }
    }finally{b.disabled=false}
};
$('logout').onclick=async()=>{
    try{await api({action:'logout'},'account');location.reload()}catch(e){notice(e.message)}
};
document.addEventListener('visibilitychange',()=>{
    if(!document.hidden&&!$('dashboard').hidden)loadUsers()
});
loadUsers();
