'use strict';
const defaults=[
 ['sz300750','宁德时代'],['sh600519','贵州茅台'],['sz002594','比亚迪'],
 ['sh601318','中国平安'],['sh600036','招商银行'],['sh601899','紫金矿业'],
 ['sh688981','中芯国际'],['sh600900','长江电力'],['sz000333','美的集团']
];
let layout=String(storage.get('layout','1')),favorites=storage.get('favorites',[]),slots=storage.get('slots',[]),expanded=false;
const symbolOK=code=>isUSCode(code)||/^(?:(?:sh|sz|bj)\d{6}|bk\d{4,5})$/.test(code);
if(!['1','2','4','9'].includes(layout))layout='1';
if(!Array.isArray(favorites))favorites=[];
if(!Array.isArray(slots))slots=[];
favorites=favorites.filter(x=>x&&symbolOK(x.code)&&x.name);
slots=slots.filter(symbolOK);
const isFavorite=code=>favorites.some(item=>item.code===code);
function knownName(code){
    return favorites.find(x=>x.code===code)?.name||[...stockChoices,...usStocks,...defaults].find(x=>x[0]===code)?.[1]||fmtCode(code)
}
function setLayout(k){
    layout=k;
    if(k==='1')expanded=false;
    storage.set('layout',layout)
}
function favoriteButton(code,name,full=false){
    const label=isFavorite(code)?'移出自选':'加入自选';
    return btn(icon('star',17)+(full?'<span>'+label+'</span>':''),'favorite',code,'star-btn '+(isFavorite(code)?'marked':''),
               `title="${label}" aria-label="${label} ${esc(name)}" aria-pressed="${isFavorite(code)}" data-name="${esc(name)}"`)
}
function favoriteBar(){
    const multi=layout!=='1';
    return `<div class="watch-strip">${favorites.map(x=>btn(esc(x.name),multi?'bring':'stock',x.code,
       'watch-chip '+((multi?slots.slice(0,Number(layout)).includes(x.code):stock===x.code)?'selected':''),`title="${fmtCode(x.code)}"`)).join('')}</div>`
}
function microToolbar(){
    return `<div class="watch-toolbar">
      <div class="toolbar">${btn(icon('plus',16)+'添加自选','search','add','btn primary')}
      ${btn(icon('star',16)+'<span id="favoriteCount">我的自选 '+favorites.length+'</span>','listFavorites','','btn')}
      ${btn(icon('search',16)+'查找证券','search')}</div>
      ${tabs([['1','单窗'],['2','2 窗口'],['4','4 窗口'],['9','9 窗口']],layout,'layout')}</div>
      <div id="watchFavorites" ${favorites.length?'':'hidden'}>${favoriteBar()}</div>`
}
function updateFavorites(){
    if($('#favoriteCount'))$('#favoriteCount').textContent='我的自选 '+favorites.length;
    const bar=$('#watchFavorites');
    if(bar){bar.hidden=!favorites.length;bar.innerHTML=favoriteBar()}
    for(const el of $$('.star-btn')){
        el.outerHTML=favoriteButton(el.dataset.val,el.dataset.name,!!$('span',el))
    }
}
function populate(reset=false){
    const seen=new Set();
    const ordered=reset?[...favorites.map(x=>x.code),stock,...slots]:[...slots,...favorites.map(x=>x.code),stock];
    slots=[...ordered,...defaults.map(x=>x[0])].filter(c=>symbolOK(c)&&!seen.has(c)&&seen.add(c)).slice(0,9);
    storage.set(account?account.uid+':slots':'slots',slots)
}
function placeCode(code,i){
    const other=slots.indexOf(code);
    if(other>=0)slots[other]=slots[i];
    slots[i]=code;populate();multiPage()
}
function listFavorites(){
    modal('我的自选 · '+favorites.length,
       `<div class="spread"><small>点名称${layout==='1'?'查看分析':'放入窗口'}，用箭头调整顺序。</small>${btn(icon('plus',16)+'添加','search','add')}</div>
       <div id="pool">${favorites.map((x,i)=>`<div class="fav-row">
       ${btn('<b>'+esc(x.name)+'</b><small>'+fmtCode(x.code)+'</small>',layout==='1'?'stock':'bring',x.code,'fav-name')}
       ${btn(icon('arrow-up',16),'reorder',i,'icon',`aria-label="上移 ${esc(x.name)}" ${i===0?'disabled':''}`)}
       ${btn(icon('arrow-down',16),'reorderDown',i,'icon',`aria-label="下移 ${esc(x.name)}" ${i===favorites.length-1?'disabled':''}`)}
       ${favoriteButton(x.code,x.name)}
       </div>`).join('')||empty('暂无自选。搜索股票或点击行情旁的星标添加。')}</div>`)
}
function reorder(i,delta){
    const j=i+delta;
    if(!favorites[i]||!favorites[j])return;
    [favorites[i],favorites[j]]=[favorites[j],favorites[i]];
    recordFavorite({op:'swap',code:favorites[i].code,other:favorites[j].code});listFavorites()
}
async function addFavorite(code,el){
    if(isFavorite(code)){dialog.close();toast('已在自选列表中');return}
    el.disabled=true;
    try{
        const data=await api('history?compact=1&code='+code);
        if(!el.isConnected||!dialog.open)return;
        if(!data.bars?.length){
            let err=$('#favErr');
            if(!err){err=document.createElement('p');err.id='favErr';err.className='red';$('#matches').prepend(err)}
            err.textContent=data.error||'行情暂缺，请稍后再试';return
        }
        if(!isFavorite(code))favorites.push({code,name:data.name});
        dialog.close();recordFavorite({op:'add',code,name:data.name});
        if(layout==='1'){stock=code;microPage()}
        else if(!slots.slice(0,+layout).includes(code)){
            let i=slots.slice(0,+layout).findIndex(c=>!isFavorite(c));
            placeCode(code,i>=0?i:+layout-1)
        }
        toast(data.name+' 已加入自选')
    }finally{el.disabled=false}
}
function multiPage(){
    populate(!slots.length);
    const count=Number(layout);
    main.innerHTML=microToolbar()+
        `<div id="panes" class="stack ${expanded?'fit':''}"><div class="spread grid-controls"><div class="toolbar">${tabs(periods.slice(0,3),microPeriod,'microPeriod')}
          ${flowControl()}${btn(icon('layers',15)+'按自选排列','arrange','','link')}</div>
          <small>点名称更换证券，点放大查看详情。空位由常用标的补齐。</small>
          ${btn(icon(expanded?'minimize-2':'expand',15)+(expanded?'退出全屏':'全屏看盘'),'expandPanes','','link','id="fitToggle"')}</div>
        <div class="multi-grid size-${count}" id="multiGrid">${slots.slice(0,count).map((code,i)=>
            `<section class="panel pane" data-code="${code}" data-slot="${i}"></section>`).join('')}</div></div>`;
    for(const el of $$('.pane'))fillPane(el);
    pollWatch()
}
function paneHeader(el,name,d){
    const code=el.dataset.code,i=el.dataset.slot;
    const label=isUSCode(code)&&name.length>10?usTicker(code):name;
    return `<div class="pane-head">
      ${btn(esc(label)+icon('chevron-down',15),'search','slot','plain',`data-slot="${i}" title="更换证券"`)}
      <small>${fmtCode(code)}</small><div class="spacer"></div>
      ${d?favoriteButton(code,name):''}
      ${btn(icon('maximize-2',16),'stock',code,'icon','aria-label="单窗分析" title="单窗分析"')}</div>`
}
async function fillPane(el,refresh=false){
    const code=el.dataset.code,period=microPeriod;
    if(!refresh)el.innerHTML=paneHeader(el,knownName(code))+loading('同步行情');
    try{
        const d=await api('history?compact=1&period='+period+'&code='+code);
        if(!el.isConnected||microPeriod!==period)return;
        if(!d.bars?.length)throw Error(d.error||'未取得行情');
        if(period==='minute'){
            el.innerHTML=paneHeader(el,d.name,d)+'<div class="minute-pane"></div>';
            minuteChart($('.minute-pane',el),d,true);return
        }
        const a=d.analysis,ls=maLines(a).slice(0,3);
        el.innerHTML=paneHeader(el,d.name,d)+
            `<div class="spread pane-quote"><div class="pane-price ${tone(a.pct)}"><strong>${num(a.close)}</strong> ${pct(a.pct)}</div><small class="tick-label">${esc(a.time)}</small></div>
            <div class="legends">${legend(ls)}</div><div class="plot pane-plot"></div>
            <div class="spread pane-info"><span>支撑 <b>${num(a.support)}</b></span><span>阻力 <b>${num(a.resistance)}</b></span><span>周线 <b class="${d.week.trend==='上升'?'red':d.week.trend==='下跌'?'green':''}">${d.week.trend}</b></span></div>
            <div class="spread pane-foot"><small>${esc(a.time)} · ${esc(d.source)}</small><small>${a.kdj}</small></div>`;
        pricePlot($('.pane-plot',el),d.bars,{candle:true,volume:true,lines:ls,long:period==='week'},layout==='9'?37:64)
    }catch(e){
        if(!refresh||!$('.pane-plot',el))el.innerHTML=paneHeader(el,knownName(code))+empty(e.message)+btn('重新加载','retryPane','','link')
    }
}
function updateTicker(q){
    if(!q.price)return;
    const el=$(`.pane[data-code="${q.code}"]`);if(!el||!$('.pane-price',el))return;
    const price=$('.pane-price',el),detail=$('.tick-label',el);
    if(q.fresh){
        price.className='pane-price '+tone(q.pct);
        price.innerHTML='<strong>'+num(q.price)+'</strong> '+pct(q.pct)
    }
    detail.textContent=(q.fresh?q.time.slice(-8)+' · ':'')+(q.signal||watchStatus(q));
    detail.title=q.time+' · 60 秒变化 '+pct(q.move)
}
Object.assign(actions,{
    expandPanes:()=>{
        expanded=$('#panes').classList.toggle('fit');
        $('#fitToggle').innerHTML=icon(expanded?'minimize-2':'expand',15)+(expanded?'退出全屏':'全屏看盘')
    },
    layout:id=>{if(id!=='1'&&!slots.length)populate(true);setLayout(id);microPage()},
    favorite:(code,el)=>{
        if(isFavorite(code)){favorites=favorites.filter(x=>x.code!==code);toast('已移出自选')}
        else{favorites.push({code,name:el.dataset.name});toast(el.dataset.name+' 已加入自选')}
        recordFavorite({op:isFavorite(code)?'add':'remove',code,name:el.dataset.name});if($('#pool')&&dialog.open)listFavorites()
    },
    addFavorite,listFavorites,reorder:i=>reorder(Number(i),-1),reorderDown:i=>reorder(Number(i),1),
    setSlot:code=>{const i=Number($('#matches').dataset.slot);dialog.close();placeCode(code,i)},
    arrange:()=>{populate(true);multiPage()},
    bring:code=>{
        dialog.close();
        let i=slots.slice(0,+layout).findIndex(c=>!isFavorite(c));
        if(slots.slice(0,+layout).includes(code))i=0;
        placeCode(code,i<0?+layout-1:i)
    },
    retryPane:(_,el)=>fillPane(el.closest('.pane'))
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&$('#panes.fit')&&!dialog.open)actions.expandPanes()});
setInterval(()=>{
    if(page==='micro'&&microPeriod!=='minute'&&!document.hidden)
        for(const el of $$('.pane'))if(inRefreshWindow(el.dataset.code))fillPane(el,true)
},180000);
