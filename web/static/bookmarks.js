'use strict';
// Legacy and guest saves have no account ID. Only move them after confirming the destination.
const newsBookmarks=(()=>{
    let user,key,base=[],revision=0,pending=[],busy=false,failed=false;
    const guest=()=>storage.get('saved',[]);
    const merge=(list,updates)=>{
        const records=new Map([...list].reverse().map(a=>[a.id,a]));
        for(const a of updates){
            records.delete(a.id);
            if(a.time)records.set(a.id,a)
        }
        return [...records.values()].reverse()
    };
    function init(){
        user=account;
        if(!user){saved=guest();return}
        key=user.uid+':newsBookmarks';
        const cache=storage.get(key,{});
        base=cache.items||[];revision=cache.revision||0;
        pending=storage.get(key+':outbox',[]);
        apply()
    }
    function apply(){
        saved=merge(base,pending.map(c=>c.item||{id:c.id}));
        if(page==='news'&&newsMode==='saved')paintNewsList();
        const b=dialog.open&&$('[data-act="bookmark"]',dialog);
        if(b){
            const active=saved.some(x=>x.id===b.dataset.val);
            b.innerHTML=icon(active?'bookmark-check':'bookmark',16)+(active?'已收藏':'收藏')
        }
    }
    function saveQueue(){
        try{
            localStorage.setItem('gl'+key+':outbox',JSON.stringify(pending));
            return true
        }catch{
            toast('设备存储不足，收藏同步完成前请勿关闭页面');
            return false
        }
    }
    function status(){
        if(!user)return '仅保存在本机 · '+btn('登录后同步','account','','link');
        const local=guest().length;
        const message=failed?'同步失败，将自动重试':busy||pending.length?'同步中…':'已同步';
        const count=saved.filter(matchNews).length;
        return `<span>已显示 ${count} / ${saved.length} 条 · ${message}</span>`+
            (local?btn('导入本机收藏（'+local+'）','importNews','','link'):'')+
            (failed?btn('重试','syncNews','','link'):'')
    }
    function updateStatus(){
        const el=$('#feed .news-summary');
        if(page==='news'&&newsMode==='saved'&&el)el.innerHTML=status()
    }
    async function sync(latest){
        if(!user||user!==account||busy||(!pending.length&&!failed&&latest===revision))return;
        busy=true;failed=false;updateStatus();
        try{
            do{
                // Batch by size as well as count for the Android bridge and account API.
                const changes=[];
                let size=0;
                for(const c of pending.slice(0,20)){
                    size+=JSON.stringify(c).length;
                    if(changes.length&&size>65000)break;
                    changes.push(c)
                }
                const res=await accountAPI('favorites',{uid:user.uid,scope:'news',since:revision,changes});
                if(user!==account)return;
                if(!Array.isArray(res.changes)||!Number.isSafeInteger(res.revision))throw Error('请更新账号服务');
                base=merge(base,res.changes);
                revision=res.revision;
                storage.set(key,{items:base,revision});
                // Don't discard a later toggle of the same story while this request was running.
                if(changes.length){
                    pending=pending.filter(c=>!changes.includes(c));
                    saveQueue()
                }
                if(changes.length||res.changes.length)apply()
            }while(pending.length)
        }catch(e){
            failed=true;
            if(pending.length)toast('收藏暂未同步，联网后将重试')
        }finally{busy=false;updateStatus()}
    }
    // Keep malformed legacy entries on the device so they can't block the sync queue.
    function snapshot(item){
        const id=String(item?.id??'');
        if(!id.trim()||id.length>256)return null;
        const time=String(item.time||'').replace('T',' ').replace(/^(\d{4}-\d\d-\d\d)$/,'$1 00:00:00')
            .replace(/^(\d{4}-\d\d-\d\d \d\d:\d\d)$/,'$1:00');
        const stamp=new Date(time.replace(' ','T')+'Z');
        if(!Number.isFinite(+stamp)||stamp.toISOString().slice(0,19).replace('T',' ')!==time)return null;
        const copy={id,time,important:!!item.important};
        for(const [field,limit] of Object.entries({title:2048,summary:32768,source:150,category:100,url:2048})){
            const text=String(item[field]??'');
            if(text.length>limit)return null;
            copy[field]=text
        }
        return copy.title.trim()||copy.summary.trim()?copy:null
    }
    function toggleItem(item){
        const id=String(item.id),active=saved.some(a=>a.id===id);
        if(!user){
            saved=active?saved.filter(a=>a.id!==id):[item,...saved];
            storage.set('saved',saved);
            if(page==='news'&&newsMode==='saved')paintNewsList();
            return
        }
        item=snapshot(item);
        if(!active&&!item){toast('快讯内容格式异常，无法收藏');return}
        pending=pending.filter(c=>c.id!==id);
        pending.push(active?{id,op:'remove'}:{id,op:'add',item});
        saveQueue();apply();sync()
    }
    function offer(){
        const n=guest().length;
        if(!user||!n)return;
        storage.set(key+':asked',true);
        modal('导入本机快讯收藏',`<p>本机有 ${n} 条旧版或游客收藏，尚未关联账号。要合并到 <b>${esc(user.email)}</b> 吗？</p>
          <p class="muted">导入后可在网页和安卓端查看。重复内容会合并，已在账号中取消的收藏不会恢复。</p>
          <div class="toolbar">${btn('导入并同步','confirmNewsImport','','btn primary')}${btn('稍后再说','close')}</div>`)
    }
    actions.importNews=offer;
    actions.confirmNewsImport=()=>{
        if(!user||user!==account)return;
        const additions=new Map();
        for(const item of guest()){
            const copy=snapshot(item);
            if(copy)additions.set(copy.id,copy)
        }
        const known=new Set(pending.map(c=>c.id));
        for(const [id,item] of [...additions].reverse()){
            if(!known.has(id))pending.push({op:'import',id,item})
        }
        // Keep a durable account-scoped copy before retiring the device-only list.
        if(saveQueue()){
            const remaining=guest().filter(a=>!additions.has(String(a?.id)));
            storage.set('saved',remaining);
            if(remaining.length)toast(remaining.length+' 条快讯格式异常，已保留在本机')
        }
        dialog.close();apply();sync()
    };
    actions.syncNews=()=>sync();
    function start(){
        if(!user)return;
        sync(user.bookmarkRevision);
        if(guest().length&&!dialog.open&&!storage.get(key+':asked',false))offer();
        window.addEventListener('online',()=>sync());
        document.addEventListener('visibilitychange',()=>{if(!document.hidden)sync()})
    }
    return {init,start,sync,status,toggleItem}
})();
