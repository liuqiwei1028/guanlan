'use strict';
let hosted=false,account=null,serverAddress='',syncBusy=false,accountOffline=false;
const accountAPI=(action,data={})=>api('account',{...data,action});
const aiPath=()=>account?'ai?uid='+account.uid:'ai';
const identity=()=>account?{uid:account.uid}:{};
const pendingKey=()=>account.uid+':pending';
const accountLabel=()=>account?account.email:accountOffline?'账号离线':'登录 / 注册';

function accountBadge(){
    const el=$('#account');
    el.disabled=false;el.title=accountLabel();
    el.innerHTML=`<b>${account?esc(account.email[0].toUpperCase()):'<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 7 0 0 1 16 0"/></svg>'}</b><span>${esc(accountLabel())}</span>`;
}
function applyChanges(items,changes){
    let list=items.slice();
    for(const {code,op,name,other} of changes){
        const idx=list.findIndex(x=>x.code===code);
        if(op==='add'&&idx<0)list.push({code,name});
        if(op==='remove'&&idx>=0)list.splice(idx,1);
        if(op==='swap'){
            const j=list.findIndex(x=>x.code===other);
            if(idx>=0&&j>=0)[list[idx],list[j]]=[list[j],list[idx]]
        }
    }
    return list
}
function recordFavorite(change){
    if(!account){
        storage.set('favorites',favorites);
    }else{
        account.pending.push(change);
        storage.set(pendingKey(),account.pending);
        synchronize()
    }
    updateFavorites()
}
async function synchronize(){
    if(syncBusy||document.hidden)return;
    syncBusy=true;
    try{
        if(!account){
            const p=await accountAPI('profile');
            if(p.uid||accountOffline)location.reload();
            return
        }
        // Reapply unacknowledged edits to the latest revision, including on reconnect.
        for(let tries=0;tries<4;tries++){
            const p=await accountAPI('profile');
            if(p.uid!==account.uid){location.reload();return}
            if(!reportBusy&&account.reportRevision!==p.reportRevision){
                account.reportRevision=p.reportRevision;
                if(page==='review')reviewPage()
            }
            newsBookmarks.sync(p.bookmarkRevision);
            syncStoredReports();
            const changed=account.tier!==p.tier||account.vipUntil!==p.vipUntil||
                JSON.stringify(account.gift)!==JSON.stringify(p.gift);
            Object.assign(account,{tier:p.tier,vipUntil:p.vipUntil,gift:p.gift,aiAllowed:p.aiAllowed,admin:p.admin});
            if(changed&&page==='personal')personalPage();
            if(changed&&['sectors','hot','derivatives','micro'].includes(page)){dialog.close();render()}
            const count=account.pending.length;
            const merged=applyChanges(p.favorites,account.pending);
            if(JSON.stringify(merged)!==JSON.stringify(favorites)){
                favorites=merged;updateFavorites();
                if(dialog.open&&$('#pool'))listFavorites()
            }
            if(!count)break;
            try{
                await accountAPI('favorites',{...identity(),favorites:merged,revision:p.revision});
                account.pending.splice(0,count);
                storage.set(pendingKey(),account.pending);
                if(!account.pending.length)break
            }catch(e){if(!e.detail?.conflict)throw e}
        }
    }catch(e){if(account?.pending.length)toast('自选未同步，将自动重试。'+e.message)}
    finally{syncBusy=false}
}
async function startDashboard(){
    try{
        const p=await accountAPI('profile');
        serverAddress=p.server;hosted=!!p.hosted;
        if(p.uid){
            account=p;
            account.pending=storage.get(pendingKey(),[]);
            favorites=applyChanges(p.favorites,account.pending);
            stock=storage.get(p.uid+':stock',favorites[0]?.code||'sz300750');
            slots=storage.get(p.uid+':slots',[]);
        }else if(p.expired)toast('登录已失效，请重新登录')
    }catch(e){accountOffline=true;toast('账号服务暂不可用，当前为游客模式')}
    newsBookmarks.init();
    accountBadge();setup();syncStoredReports();newsBookmarks.start();
    dialog.addEventListener('close',()=>{
        if(!dialog.open&&$('#authForm, #aiConfig',dialog))dialog.replaceChildren()
    });
    window.dispatchEvent(new Event('dashboardready'));
    if(location.hash==='#login'&&!account)accountModal();
    if(account?.pending.length)synchronize();
    setInterval(synchronize,15000);
    window.addEventListener('online',synchronize);
    document.addEventListener('visibilitychange',synchronize)
}
function accountModal(mode='login',email='',message=''){
    if(accountOffline){
        modal('账号离线',note('暂时无法读取账号，正在使用本机游客自选。请检查网络后重试，或退出本机账号。')+
            '<div class="toolbar">'+btn('重试','retryAccount')+btn('退出登录','logout')+'</div>');
        return
    }
    if(account){
        const guest=storage.get('favorites',[]);
        modal('我的账号',`<div class="account-info"><b>${esc(account.email)}　${account.tier==='vip'?'VIP 会员':'普通会员'}</b>
          <a href="#personal" class="link">我的面板 · 查看权益与礼包</a>
          ${hosted&&account.admin?'<a class="btn primary" href="/admin">进入管理后台</a>':''}<small>用户 ID　${esc(account.uid)}</small>
          <small>${esc(account.server)}</small></div>
          ${note(account.pending.length?'自选有未同步的修改，联网后将自动重试。':'自选股票、快讯收藏和复盘模型配置随账号保存。')}
          <div class="toolbar">${guest.length?btn('合并本机游客自选','mergeGuest'):''}${btn('模型设置','settings')}${btn('修改密码','changePassword')}${btn('退出登录','logout','','link')}</div>`);
        return
    }
    const login=mode==='login',reset=mode==='reset',label=login?'登录':reset?'重置密码':'注册并登录';
    modal(reset?'找回密码':'观澜账号',`
        ${reset?'':tabs([['login','邮箱登录'],['register','注册账号']],mode,'authMode')}
        <form id="authForm">
        ${window.Guanlan?'':'<small>账号服务　'+esc(serverAddress)+'</small>'}
        ${window.Guanlan?`<label>账号服务地址<input type="url" name="server" required placeholder="https://…" value="${esc(serverAddress)}"></label><small>仅填写可信服务地址，需与网页端使用同一服务。</small>`:''}
        <label>邮箱<input type="email" name="email" value="${esc(email)}" autocomplete="username" required maxlength="254" placeholder="请输入邮箱地址"></label>
        ${login?'':`<label>邮箱验证码<span class="auth-line"><input name="code" autocomplete="one-time-code" required inputmode="numeric" maxlength="6" pattern="[0-9]{6}" placeholder="6 位数字"><button id="sendCode" type="button" class="btn">获取验证码</button></span></label><small>10 分钟内有效，60 秒后可重新发送。</small>`}
        <label>${reset?'新密码':'密码'}<input name="password" type="password" autocomplete="${login?'current':'new'}-password" required maxlength="128" ${login?'placeholder="请输入密码"':'minlength="8" placeholder="至少 8 位"'}></label>
        <div id="picture" hidden></div>
        <div id="authMsg" role="status">${esc(message)}</div>
        <button type="submit" class="btn primary">${label}</button>
        </form>
        <div class="spread"><small>登录后同步自选与大模型配置</small>${login?btn('忘记密码？','authMode','reset','link'):btn('返回登录','authMode','login','link')}</div>`,'account-dialog');
    const form=$('#authForm'),msg=$('#authMsg'),send=$('#sendCode'),fields=form.elements;
    const status=(s,error=false)=>{msg.textContent=s;msg.classList.toggle('red',error)};
    if(send){
        let busy=false;
        const key=()=> 'cooldown:'+fields.email.value.trim().toLowerCase();
        const tick=()=>{
            const left=Math.ceil((storage.get(key(),0)-Date.now())/1000);
            send.disabled=busy||left>0;
            send.textContent=busy?'发送中…':left>0?left+' 秒后重发':'获取验证码'
        };
        const timer=setInterval(()=>form.isConnected&&dialog.open?tick():clearInterval(timer),500);
        fields.email.oninput=tick;tick();
        send.onclick=async()=>{
            if(!fields.email.reportValidity()||fields.server&&!fields.server.reportValidity())return;
            const target=key(),email=fields.email.value;
            const cooldown=s=>storage.set(target,Date.now()+s*1000);
            busy=true;tick();
            try{
                const res=await accountAPI('send',{email,purpose:mode,server:fields.server?.value});
                cooldown(res.retry);status('验证码已发送，请查收邮件')
            }catch(e){if(e.detail?.retry)cooldown(e.detail.retry);status(e.message,true)}
            finally{busy=false;tick()}
        }
    }
    form.onsubmit=async e=>{
        e.preventDefault();
        const submit=$('button[type=submit]',form),data=Object.fromEntries(new FormData(form));
        submit.disabled=true;status('正在提交…');
        try{
            const result=await accountAPI(mode,data);
            if(reset){serverAddress=data.server||serverAddress;accountModal('login',data.email,'密码已重置，请使用新密码登录')}
            else {
                if(result.todayReport){
                    window.history.replaceState(null,'','#review');
                    try{sessionStorage.setItem('glOpenToday',result.uid)}catch{}
                }
                else if(mode==='register')window.history.replaceState(null,'','#personal');
                else if(location.hash==='#login')window.history.replaceState(null,'','#home');
                location.reload()
            }
        }catch(err){
            status(err.message,true);
            const cap=err.detail;
            if(cap?.captchaId&&form.isConnected){
                const box=$('#picture',form);
                box.hidden=false;
                box.innerHTML=`<label>图形验证码<span class="auth-line"><input name="captcha" inputmode="numeric" maxlength="5" required autocomplete="off"><img width="134" height="43" alt="图形验证码" src="${esc(cap.image)}"></span></label><input type="hidden" name="captchaId" value="${esc(cap.captchaId)}">`;
                fields.captcha.focus()
            }
        }finally{submit.disabled=false}
    }
}
Object.assign(actions,{
    account:()=>accountModal(),retryAccount:()=>location.reload(),
    authMode:mode=>{
        const fields=$('#authForm').elements;
        serverAddress=fields.server?.value||serverAddress;
        accountModal(mode,fields.email.value)
    },
    changePassword:()=>{
        modal('修改密码',`<form id="authForm">
        <label>当前密码<input type="password" name="current" required maxlength="128" autocomplete="current-password"></label>
        <label>新密码<input type="password" name="password" minlength="8" required maxlength="128" autocomplete="new-password"></label>
        <small>修改成功后，所有设备需要重新登录。</small>
        <div id="authMsg" class="red" role="status"></div>
        <button type="submit" class="btn primary">确认修改</button></form>`,'account-dialog');
        $('#authForm').onsubmit=async e=>{
            e.preventDefault();
            const form=e.target,button=$('button',form);
            button.disabled=true;
            try{
                await accountAPI('password',{...identity(),...Object.fromEntries(new FormData(form))});
                await accountAPI('logout');
                location.hash='login';location.reload()
            }catch(err){$('#authMsg',form).textContent=err.message}
            finally{button.disabled=false}
        }
    },
    logout:async()=>{
        const res=await accountAPI('logout');
        if(!res.revoked)alert('本机已退出，服务端未能撤销会话。可通过重置密码撤销全部会话。');
        location.reload()
    },
    mergeGuest:()=>{
        for(const x of storage.get('favorites',[])){
            if(symbolOK(x.code)&&x.name&&!isFavorite(x.code)){
                favorites.push(x);recordFavorite({...x,op:'add'})
            }
        }
        dialog.close();toast('已合并本机自选')
    }
});
