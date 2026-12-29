'use strict';
if(!Object.hasOwn)Object.hasOwn=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
if(!Array.prototype.at)Array.prototype.at=function(i){return this[i<0?this.length+i:i]};
if(!String.prototype.replaceAll)String.prototype.replaceAll=function(a,b){return this.split(a).join(b)};
let mobileSeq=0;
const requestsInFlight=new Map();
window.mobileRequest=(path,payload)=>new Promise((resolve,reject)=>{
    const id=++mobileSeq;
    const timer=setTimeout(()=>{
        requestsInFlight.delete(id);
        reject(Error('请求超时，请检查网络并重试'));
    },path==='report'?245000:65000);
    requestsInFlight.set(id,{resolve,reject,timer});
    try{
        Guanlan.query(id,path,payload===undefined?'':JSON.stringify(payload));
    }catch(e){
        requestsInFlight.delete(id);clearTimeout(timer);reject(e)
    }
});
window.mobileDone=(id,ok)=>{
    const task=requestsInFlight.get(id), raw=ok?Guanlan.take(id):null;
    if(!task)return;
    requestsInFlight.delete(id);clearTimeout(task.timer);
    try{
        const data=raw&&JSON.parse(raw);
        if(!data||data.error)throw Object.assign(Error(data?.error||'暂时无法读取，请稍后重试'),{detail:data});
        task.resolve(data)
    }catch(e){task.reject(e)}
};
window.mobilePermission=ok=>{
    storage.set('notify',ok);
    const t=$('[data-act="notification"]');
    if(t){t.setAttribute('aria-pressed',String(ok));t.classList.toggle('on',ok)}
    toast(ok?'手机通知已开启':'请在系统设置中允许通知')
};
window.addEventListener('dashboardready',()=>{
    window.mobileNotice=()=>{
        const route=Guanlan.takeNotice();
        if(route)openNotice(route)
    };
    window.mobileNotice()
},{once:true});
window.mobileBack=()=>{
    if($('#completedAI')?.open)$('#completedAI').close();
    else if(dialog.open)dialog.close();
    else if(document.body.classList.contains('open'))document.body.classList.remove('open');
    else if($('#panes.fit'))actions.expandPanes();
    else if($('.enlarged'))actions.enlarge();
    else if(page!=='home')location.hash='home';
    else return false;
    return true
};
document.addEventListener('DOMContentLoaded',()=>{
    const bar=document.createElement('div');
    bar.id='phone-tabs';
    bar.setAttribute('role','navigation');
    const shortcuts=[['home','行情'],['news','快讯'],['micro','自选'],['weekly','指标'],['review','复盘']];
    bar.innerHTML=shortcuts.map(([id,label])=>`<a href="#${id}" data-section="${id}">${icon(sections[id][1],21)}<span>${label}</span></a>`).join('');
    document.body.appendChild(bar);
    const highlight=()=>bar.querySelectorAll('a').forEach(el=>{
        const current=el.dataset.section===page;
        el.classList.toggle('current',current);
        if(current)el.setAttribute('aria-current','page');
        else el.removeAttribute('aria-current')
    });
    window.addEventListener('guanlan:navigate',highlight);
    highlight();
    document.addEventListener('click',e=>{
        const a=e.target.closest('a[target="_blank"]');
        if(a)a.removeAttribute('target');
    },true);
    document.addEventListener('touchstart',e=>{
        const canvas=e.target.closest('canvas');
        if(!canvas)return;
        const pt=e.touches[0];
        canvas.onpointermove?.({clientX:pt.clientX});
    },{passive:true});
    document.addEventListener('touchend',e=>{
        const c=e.target.closest('canvas');
        if(c)setTimeout(()=>c.onpointerleave?.(),2400)
    },{passive:true});
});
