'use strict';
const $=(selector,root=document)=>root.querySelector(selector);
const $$=(selector,root=document)=>[...root.querySelectorAll(selector)];
const icon=(id,size=19)=>`<svg class="ico" width="${size}" height="${size}" aria-hidden="true"><use href="/static/icons.svg#${id}"/></svg>`;
const btn=(label,act,id='',cls='btn',extra='')=>`<button class="${cls}" data-act="${act}" data-val="${esc(id)}" ${extra}>${label}</button>`;
const tabs=(items,current,act,cls='segments')=>`<div class="${cls}">${items.map(([k,v])=>btn(esc(v),act,k,k===current?'active':'')).join('')}</div>`;
const toggle=(label,act,on)=>btn(`<i></i>${label}`,act,'','toggle'+(on?' on':''),`aria-pressed="${on}"`);
const title=(name,ic,extra='')=>`<div class="panel-head"><h2>${icon(ic,20)}${name}</h2>${extra}</div>`;
const loading=(str="正在加载数据")=>`<div class="empty"><i class="loader"></i>${str}</div>`;
const empty=(msg="暂无数据")=>`<div class="empty">${esc(msg)}</div>`;
const retry=msg=>`<div class="empty">${esc(msg||'网络暂不可用')} ${btn('重试','refresh','','link')}</div>`;
const note=msg=>msg?`<div class="note">${icon('info',15)}<span>${esc(msg)}</span></div>`:'';
const errors=data=>note((data?.errors||[]).join(' '));
const link=(page,text='查看全部')=>`<a href="#${page}" class="link">${text}${icon('chevron-right',15)}</a>`;
const isUSCode=code=>/^us\.[a-z]{1,6}(?:-[a-z])?$/.test(code);
const usTicker=code=>code.slice(3).replace('-','.').toUpperCase();
const fmtCode=c=>isUSCode(c)?usTicker(c)+'.US':String(c).toUpperCase().replace(/^(SH|SZ|BJ)(\d+)$/,'$2.$1');
const cnDate=()=>new Date(Date.now()+28800000).toISOString().replace('T',' ').slice(0,19);
const usStocks=[
 ['us.aapl','苹果'],['us.nvda','英伟达'],['us.tsla','特斯拉'],['us.msft','微软'],
 ['us.amzn','亚马逊'],['us.googl','谷歌'],['us.meta','Meta'],['us.brk-b','伯克希尔 B']
];
const stockChoices=[
 ['sh000001','上证指数'],['sz399001','深证成指'],['sz399006','创业板指'],['sh000300','沪深300'],
 ['sh000016','上证50'],['sh000688','科创50'],['sh000852','中证1000'],['sh600519','贵州茅台'],['sz300750','宁德时代'],['sz002594','比亚迪'],
 ['sh000932','中证消费'],['sh000933','中证医药'],['sh000935','中证信息'],['sh000941','新能源']
];
const sections={
 home:['市场总览','layout-dashboard'],personal:['我的面板','layers'],news:['财经快讯','newspaper'],
 macro:['宏观分析','globe'],weekly:['宏观指标','chart-no-axes-combined'],funds:['资金指标','layers'],
 portfolio:['我的持仓','layers'],micro:['微观分析','chart-candlestick'],sectors:['资金与消息跟踪','radar'],hot:['短线热点股票','chart-line'],derivatives:['股指期货期权','chart-column'],world:['外围情绪','radar'],review:['收盘复盘','clipboard-list']
};
const storage={
 get(k,d){try{return JSON.parse(localStorage.getItem('gl'+k))??d}catch{return d}},
 set(k,v){try{localStorage.setItem('gl'+k,JSON.stringify(v))}catch{}}
};
let page='',quotes=[],articles=[],macroNews=[],saved=storage.get('saved',[]),read=storage.get('read','');
let toastTimer,searchTimer,newsFilter='全部',important=storage.get('important',false),selected='sh000001',period='minute',chartSeq=0;
const dialog=$('#dialog'),main=$('#main'),actions={};
function toast(msg,open){
    const el=$('.toast');
    const close=()=>{el.classList.remove('show','actionable');el.replaceChildren()};
    clearTimeout(toastTimer);
    el.textContent=msg;
    el.classList.toggle('actionable',!!open);
    if(open){
        const button=document.createElement('button');
        button.type='button';button.textContent=msg+'  ›';
        button.onclick=()=>{clearTimeout(toastTimer);close();open()};
        el.replaceChildren(button)
    }
    el.classList.add('show');
    toastTimer=setTimeout(close,open?6500:3500)
}
function modal(name,html,cls=''){
    dialog.className=cls;
    dialog.innerHTML=`<div class="modal-heading"><h2>${name}</h2>${btn(icon('x'),'close','','icon','aria-label="关闭"')}</div><div class="modal-body">${html}</div>`;
    if(!dialog.open)dialog.showModal();
}
async function api(path,data){
    if(window.Guanlan && window.mobileRequest)return window.mobileRequest(path,data);
    let resp=await fetch('/api/'+path,data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
    let body=await resp.json();
    if(!resp.ok)throw Object.assign(Error(body.error||'数据加载失败'),{detail:body});
    return body
}
function setup(){
    $('#nav').innerHTML=Object.entries(sections).map(([k,[name,ic]])=>
       ({macro:'<small>投研分析</small>',sectors:'<small>市场追踪</small>'}[k]||'')+
       `<a href="#${k}" id="nav-${k}" class="${['sectors','hot','derivatives'].includes(k)?'vip-link':''}" title="${name}">${icon(ic,20)}<span>${name}</span>${['sectors','hot','derivatives'].includes(k)?'<span class="vip-badge">VIP</span>':''}</a>`).join('');
    $('#settings').innerHTML=icon('settings',20)+'<span>系统设置</span>';
    $('#shrink').innerHTML=icon('panel-left-close',18);
    $('#search').innerHTML=icon('search',17)+'<span>搜索股票或指数</span><kbd>/</kbd>';
    $('#refresh').innerHTML=icon('refresh-cw',18);$('#bell').innerHTML=icon('bell',20);
    if(!window.Guanlan){
        const link=document.createElement('a');
        link.id='downloadApp';link.className='icon';link.title='下载安卓 APP';
        link.setAttribute('aria-label',link.title);
        link.innerHTML=icon('download',18)+'<span>安卓 APP</span>';
        link.href='https://www.boxtool.net/Guanlan-2.4.2.apk';
        $('#bell').after(link);
        if(location.hostname==='www.boxtool.net'){
            fetch('/android/latest.json',{cache:'no-store'}).then(res=>res.json()).then(({versionName})=>{
                if(/^\d+\.\d+\.\d+$/.test(versionName))link.href=`/Guanlan-${versionName}.apk`
            }).catch(()=>{})
        }
    }
    $('.mobile').innerHTML=icon('menu',22);
    $('#waves').innerHTML=`<svg viewBox="0 0 210 180" fill="none" preserveAspectRatio="none">${Array.from({length:32},(_,i)=>`<path stroke="rgba(64,134,255,${.075+i*.008})" stroke-width=".8" d="M-5 ${108+i*2} C55 ${65+i*3} 80 ${185-i*2} 145 ${78+i} S225 ${27+i*3} 235 ${42+i*3}"/>`).join('')}</svg>`;
    if(storage.get('compact',false))document.body.classList.add('compact');
    clock();setInterval(clock,1000);
    window.addEventListener('hashchange',navigate);
    document.addEventListener('click',e=>{
        if(e.target===dialog){const b=dialog.getBoundingClientRect();if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)dialog.close();return}
        const el=e.target.closest('[data-act]');
        if(el&&actions[el.dataset.act]){
            Promise.resolve(actions[el.dataset.act](el.dataset.val,el)).catch(err=>toast(err.message))
        }
        if(e.target.closest('a[href^="#"]')){document.body.classList.remove('open');dialog.close()}
    });
    document.addEventListener('keydown',e=>{
        if(e.key==='/'&&!dialog.open&&!/INPUT|SELECT|TEXTAREA/.test(e.target.tagName)){e.preventDefault();actions.search()}
        if(e.key==='Escape'){document.body.classList.remove('open');if($('.enlarged'))actions.enlarge()}
    });
    navigate();pollNews();loadQuotes();pollWatch();setInterval(pollWatch,1000);
    setInterval(pollNews,30000);
    setInterval(()=>{if(!document.hidden){loadQuotes();if(page==='home'&&period==='minute'&&!$('.enlarged'))marketChart()}},30000);
    setInterval(()=>{if(page==='home')preview()},300000);
    document.addEventListener('visibilitychange',()=>{if(!document.hidden){pollNews();loadQuotes()}});
}
function clock(){
    const now=cnDate();
    $('#clock').innerHTML=icon('clock-3',16)+'<span>'+now.slice(0,10).replaceAll('-','/')+'</span> '+now.slice(11);
    const hm=now.slice(11,16),weekDay=new Date(now.slice(0,10)).getUTCDay(),today=quotes.find(q=>q.code==='sh000001')?.time?.slice(0,10)===now.slice(0,10);
    const live=today&&weekDay!==0&&weekDay!==6&&((hm>='09:30'&&hm<='11:30')||(hm>='13:00'&&hm<'15:00'));
    $('#state').className='state'+(live?' live':'');
    $('#state').textContent=live?'A股交易中':today&&hm>'11:30'&&hm<'13:00'?'A股午休':'A股休市';
}
function navigate(){
    const p=location.hash==='#weekly/bond'?'weekly':location.hash.slice(1);
    if(location.hash==='#weekly/bond')weekId='bond';
    page=Object.hasOwn(sections,p)?p:'home';
    window.dispatchEvent(new CustomEvent('guanlan:navigate',{detail:page}));
    document.title='观澜投研 · '+sections[page][0];$('#heading').textContent=sections[page][0];
    $('#heading').classList.toggle('long-heading',sections[page][0].length>=6);
    $$('#nav a').forEach(el=>el.classList.toggle('active',el.id==='nav-'+page));
    document.body.classList.remove('open');dialog.close();window.scrollTo(0,0);render()
}
function render(){
    main.className=page;
    ({home:homePage,personal:personalPage,news:newsPage,macro:macroPage,weekly:weeklyPage,funds:fundPage,portfolio:portfolioPage,micro:microPage,sectors:trackingPage,hot:trackingPage,derivatives:derivativesPage,world:worldPage,review:reviewPage})[page]();
}
Object.assign(actions,{
    close:()=>dialog.close(),menu:()=>document.body.classList.toggle('open'),
    shrink:()=>storage.set('compact',document.body.classList.toggle('compact')),
    refresh:async()=>{
        if($('#refresh').classList.contains('spin'))return;
        $('#refresh').classList.add('spin');render();
        await Promise.allSettled([loadQuotes(),pollNews(),new Promise(resolve=>setTimeout(resolve,800))]);
        $('#refresh').classList.remove('spin')
    },
    search:(mode='stock',trigger)=>{
        const choose=mode==='slot'?'setSlot':mode==='add'?'addFavorite':'stock';
        const slot=trigger?.dataset.slot;
        const common=[...new Map([...favorites.map(x=>[x.code,x.name]),...stockChoices,...usStocks,...defaults])];
        modal(mode==='slot'?'更换窗口证券':mode==='add'?'添加自选':'搜索证券',`<div class="searchbox">${icon('search')}<input autofocus autocomplete="off" id="query" placeholder="名称、拼音、A股代码、AAPL 或 BK 代码"></div><div id="matches"></div>`);
        $('#matches').dataset.slot=slot||'0';
        const input=$('#query');
        input.focus();matches(common,favorites.length?'自选与常用标的':'常用标的',choose);
        input.oninput=()=>{
            clearTimeout(searchTimer);
            const q=input.value.trim().toLowerCase(),local=common.filter(([c,n])=>!q||c.includes(q)||n.toLowerCase().includes(q));
            const ticker=q.replace(/^us\.|\.us$/g,'').replace('.','-');
            const us='us.'+ticker;
            if(isUSCode(us)){
                const idx=local.findIndex(([code])=>code===us);
                if(idx>=0)local.unshift(...local.splice(idx,1));
                else local.unshift(common.find(([code])=>code===us)||[us,'按美股代码查询'])
            }
            if(/^(sh|sz|bj)\d{6}$|^bk\d{4,5}$/.test(q)&&!local.length)local.push([q,'查询行情']);
            if(/^\d{6}$/.test(q)){
                const exact=(/^[48]|^92/.test(q)?'bj':/^[569]/.test(q)?'sh':'sz')+q;
                if(!local.some(x=>x[0]===exact))local.unshift([exact,'按股票代码查询'])
            }
            matches(local,'搜索结果',choose);
            if(q)searchTimer=setTimeout(async()=>{
               let out=await api('search?q='+encodeURIComponent(q)).catch(()=>({items:[]}));
               if(input.value.trim().toLowerCase()!==q||!input.isConnected)return;
               const map=new Map(local);
               out.items.forEach(i=>map.set(i.code,i.name));matches([...map],'搜索结果',choose)
            },240)
        };
        input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();$('#matches button')?.click()}}
    },
    stock:code=>{
        dialog.close();stock=code;setLayout('1');
        if(page==='micro')microPage();else location.hash='micro'
    },
    pickIndex:code=>{selected=code;cards();marketChart()},
    chartSelect:()=>{
        modal('切换指数','<div id="matches"></div>');matches(stockChoices.slice(0,7),'主要指数','pickAndClose')
    },
    pickAndClose:code=>{dialog.close();actions.pickIndex(code)},
    period:id=>{period=id;marketChart()},
    enlarge:()=>{let p=$('#marketPanel');if(!p)return;p.classList.toggle('enlarged');$('.zoom',p).innerHTML=icon(p.classList.contains('enlarged')?'minimize-2':'maximize-2',17)},
    filter:key=>{newsFilter=key;page==='news'?refreshNewsPanel():showNews()},
    important:()=>{important=!important;storage.set('important',important);page==='news'?refreshNewsPanel():showNews()},
    article:(id,el)=>showArticle(id,el.dataset.type),
    bookmark:(id,el)=>{
        const item=findArticle(id,el.dataset.type);
        if(!item)return;
        const exists=saved.some(x=>x.id==item.id);saved=exists?saved.filter(x=>x.id!=item.id):[item,...saved].slice(0,200);
        storage.set('saved',saved);showArticle(id,el.dataset.type);showNews()
    },
    bell:()=>{
        read=articles[0]?.id||'';storage.set('read',read);$('#bell').classList.remove('unread');
        modal('消息中心',`<div class="toolbar">${link('news','全部财经快讯')}${btn('消息设置','settings','','link')}</div>${alerts.length?'<h3>外围异动</h3>'+alerts.slice(0,5).map(alertRow).join(''):''}<h3>最新要闻</h3>${articles.filter(a=>a.important).slice(0,12).map(a=>newsRow(a)).join('')||empty('暂无新要闻')}`)
    }
});
function matches(rows,label='搜索结果',act='stock'){
    $('#matches').innerHTML=`<p class="sub">${label}</p>${rows.map(([c,n])=>btn(`<b>${esc(n)}</b><span>${esc(fmtCode(c))}</span>${icon(isFavorite(c)?'star':'chevron-right',15)}`,act,c,'match')).join('')||empty('没有匹配标的，可尝试六位代码或 AAPL')}`
}
async function loadQuotes(){
    try{
        const r=await api('quotes');loadedQuotes=true;quotes=r.items||[];clock();cards();
        if(page==='home'&&quotes.length&&!$('#marketPlot canvas')&&!marketBusy)marketChart();
        if($('#marketStats'))stats();
        if(page==='macro')assets()
    }catch(e){if($('#cards')&&!quotes.length)$('#cards').innerHTML=retry()}
}
function homePage(){
    main.innerHTML=`<div id="cards">${loading('同步指数行情')}</div>
    <section class="panel" id="marketBreadth">${loading('同步全市场成交与广度')}</section>
    <div id="breaking"></div><div class="home-grid"><div class="home-left">
    <section class="panel" id="marketPanel"><div id="marketTop"></div><div id="marketStats"></div><div class="plot" id="marketPlot">${loading()}</div></section>
    <div id="preview" class="two">${loading('同步最近收盘数据')}</div>
    </div><section class="panel feed" id="feed"></section></div>`;
    cards();showNews();marketChart();preview();loadBreadth()
}
function cards(){
    if(!$('#cards'))return;
    if(!quotes.length){if(loadedQuotes)$('#cards').innerHTML=retry('指数行情暂未响应');return}
    $('#cards').innerHTML=stockChoices.slice(0,4).map(([code,name])=>{
        const q=quotes.find(x=>x.code===code)||{};
        return btn(`<div class="quote-label">${name}<small>${fmtCode(code)}</small></div>
        <div class="quote-inner ${tone(q.pct)}"><div><strong>${num(q.price)}</strong>
        <div class="quote-delta">${sign(q.change)}<span>${pct(q.pct)}</span></div></div>${spark(q.spark,q.pct)}</div>`,
        'pickIndex',code,'panel ticker'+(code===selected?' chosen':''),`title="${esc(q.source)} ${esc(q.time)}"`)
    }).join('')
}
const periods=[['minute','分时'],['day','日K'],['week','周K'],['month','月K']];
let marketBusy=false,marketData;
function stats(){
    const q=marketData?.quote||quotes.find(q=>q.code===selected),target=$('#marketStats');
    if(!target)return;
    let bars=marketData?.bars||[],last=bars[bars.length-1];
    const total=q?.amount||bars.reduce((acc,x)=>acc+(x.amount||0),0);
    target.innerHTML=period!=='minute'?legend(maLines(last)):
    `<span>今开 <b>${num(q?.open)}</b></span><span>最高 <b class="red">${num(q?.high)}</b></span><span>最低 <b class="green">${num(q?.low)}</b></span><span>成交额 <b>${amount(total)}</b></span><div class="spacer"></div>${legend([['avg','均线',orange]])}`;
}
function maLines(b){return [5,10,20,60].map((v,i)=>['ma'+v,'MA'+v,[blue,orange,violet,teal][i],b?.['ma'+v]])}
async function marketChart(){
    if(!$('#marketTop'))return;
    const seq=++chartSeq,minute=period==='minute';
    const name=stockChoices.find(x=>x[0]===selected)?.[1];
    $('#marketTop').innerHTML=`<div class="panel-head"><h2>${icon('chart-line',21)}${btn(name+icon('chevron-down',16),'chartSelect','','plain')}</h2><div class="toolbar">${tabs(periods,period,'period')}${btn(icon($('.enlarged')?'minimize-2':'maximize-2',17),'enlarge','','icon zoom','title="放大图表"')}</div></div>`;
    const target=$('#marketPlot');
    if(marketData?.code!==selected||marketData?.period!==period){target.innerHTML=loading();marketData=null}
    stats();marketBusy=true;
    try{
        let res=await api('history?code='+selected+'&period='+period);
        if(seq!==chartSeq||!target.isConnected)return;
        marketData=res;
        let bars=res.bars||[];
        if(!bars.length){target.innerHTML=retry(res.error||'暂未获取走势');return}
        const q=res.quote||quotes.find(q=>q.code===selected);
        if(minute){
            let vol=0,avg=0;
            for(const b of bars){vol+=b.volume||0;avg+=b.close*(b.volume||0);b.avg=vol?avg/vol:b.close}
            plot(target,bars,{intra:true,session:true,volume:true,prev:q?.prev,lines:[['close','指数',blue],['avg','量加权均线',orange]]})
        }else plot(target,bars.slice(-85),{candle:true,volume:true,lines:maLines(),long:period!=='day'});
        stats();
        $('#marketStats').title=esc(res.source)+' · '+bars.at(-1).time+' · 分时均线按分钟成交量加权';
        let meta=$('#marketMeta');if(!meta){meta=document.createElement('span');meta.id='marketMeta';$('#marketTop h2').append(meta)}
        meta.textContent=bars.at(-1).time.slice(0,minute?16:10)
    }catch(e){if(seq===chartSeq)target.innerHTML=retry(e.message)}
    finally{if(seq===chartSeq)marketBusy=false}
}
let breadthTimer;
function showBreadth(el,r,failed=false){
    const labels={live:'盘中',lunch:'午休',closed:'收盘',delayed:'行情延迟'};
    const stamp=r?.date?esc(r.date+' '+r.time):'';
    const state=failed?'同步失败':labels[r?.status]||'同步中';
    const badge=`<small class="mb-state ${!failed&&r?.status==='live'?'streaming':''}">${state} ${stamp}</small>`;
    const head=title('全市场成交与广度','activity',`<div class="mb-tools">${badge}${btn(icon('info',16),'breadthInfo','','icon','aria-label="查看成交与广度统计口径"')}</div>`);
    if(!isNum(r?.totalAmount)){
        el.innerHTML=head+(failed?retry('全市场行情暂不可用'):loading('正在汇总沪深京 A 股成交'));
        return
    }
    const size=r.up+r.flat+r.down;
    const block=(label,value,cls,detail)=>`<div><small>${label}</small><strong class="${cls}">${value}</strong><span>${detail}</span></div>`;
    const turnover=v=>num(v)+'<em>亿</em>';
    const bar=['up','flat','down'].map(k=>`<i style="flex:${Number(r[k+'Amount'])||0}"></i>`).join('');
    el.innerHTML=head+`<div class="mb-body"><div class="mb-turnover">
      ${block('总成交额',turnover(r.totalAmount),'',num(size,0)+' 家成交')}
      ${block('上涨股成交额',turnover(r.upAmount),'red',num(r.up,0)+' 家上涨')}
      ${block('平盘股成交额',turnover(r.flatAmount),'',num(r.flat,0)+' 家平盘')}
      ${block('下跌股成交额',turnover(r.downAmount),'green',num(r.down,0)+' 家下跌')}
      <div class="mb-bar" aria-label="上涨、平盘、下跌股成交额占比">${bar}</div>
      </div><div class="mb-indicators">
      ${block('TRIN',num(r.trin,3),'','阿姆斯指数')}
      ${block('MCL',sign(r.mcl),'','麦克莱伦指标')}
      </div></div>`
}
async function loadBreadth(){
    clearTimeout(breadthTimer);
    const el=$('#marketBreadth');
    if(!el||el.dataset.busy)return;
    el.dataset.busy='1';
    let next=15000;
    try{
        const data=await api('breadth');
        if(!el.isConnected)return;
        if(data.status==='waiting')next=5000;
        else el.snapshot=data;
        showBreadth(el,el.snapshot||data,data.status==='waiting'&&!!el.snapshot)
    }catch{
        if(el.isConnected)showBreadth(el,el.snapshot,true)
    }finally{
        delete el.dataset.busy;
        if(el.isConnected&&!document.hidden)breadthTimer=setTimeout(loadBreadth,next)
    }
}
actions.breadthInfo=()=>modal('成交与市场广度',`<article>
    <p>新浪财经沪深京 A 股行情，剔除无成交股票。盘中约每 30 秒采集一次，时间为成分股行情时间中位数（北京时间）。数据可能延迟。</p>
    <p>按最新价相对昨收的涨跌分组。每只股票当日累计成交额计入当前所在组，红、灰、绿分别表示上涨、平盘、下跌股的成交额占比。总额包含平盘股，分项四舍五入后可能存在尾差。</p>
    <p>TRIN =（上涨家数 ÷ 下跌家数）÷（上涨股成交量 ÷ 下跌股成交量）。无有效比值时显示 —。</p>
    <p>MCL 使用（上涨家数 − 下跌家数）÷（上涨家数 ＋ 下跌家数）× 1000 的 19 日与 39 日指数均线之差。盘中以当日最新统计试算，每天只计一次，收盘后以复盘数据为准。</p>
    </article>`);
document.addEventListener('visibilitychange',()=>{
    if(document.hidden)clearTimeout(breadthTimer);
    else if(page==='home')loadBreadth()
});

async function preview(){
    const el=$('#preview');if(!el)return;
    try{
        const r=await api('review');
        el.innerHTML=`<section class="panel breadth">${title('收盘涨跌','chart-pie',link('review','收盘复盘'))}${breadth(r)}</section>
          <section class="panel board">${title('收盘强势板块','chart-column',link('review','更多'))}${ranking(r.strong?.slice(0,4),'%')}</section>`;
        if(r.errors?.some(x=>x.includes('正在同步')))setTimeout(()=>{if(el.isConnected)preview()},12000)
    }catch{el.innerHTML=retry()}
}
function breadth(r){
    if(!isNum(r.up)||!isNum(r.down))return empty('暂无完整收盘统计');
    return `<div class="spread"><span>上涨 <b class="red">${r.up}</b></span><span>平盘 <b>${r.flat??'—'}</b></span><span>下跌 <b class="green">${r.down}</b></span></div>
    <div class="bar"><i style="flex:${r.up}"></i><i style="flex:${r.flat||0}"></i><i style="flex:${r.down}"></i></div>
    <div class="spread"><span>涨停 <b class="red">${r.limitUp??'—'}</b></span><span>跌停 <b class="green">${r.limitDown??'—'}</b></span></div><small class="asof">${esc(r.date)} 收盘 · ${esc(r.source)}</small>`
}
function ranking(rows,unit){
    if(!rows?.length)return empty('暂无板块记录');
    const max=Math.max(...rows.map(x=>Math.abs(x.value)),.01);
    return `<div class="ranking">${rows.map((x,i)=>`<div class="rank"><small>${i+1}</small><span title="${esc(x.name)}">${esc(x.name)}</span><div><i style="width:${Math.abs(x.value)*100/max}%;background:${x.value>=0?up:down}"></i></div><b class="${tone(x.value)}">${sign(x.value)}${unit}</b></div>`).join('')}</div>`;
}
let newsErr='',newsBusy=false,loadedQuotes=false,loadedNews=false;
// Keep the notified item available even after it leaves the rolling news feed.
let notifiedNews=storage.get('notifiedNews',[]);
function openNotice(route){
    if(route.startsWith('news-')){
        const id=route.slice(5);
        if(!findArticle(id,'news')){actions.bell();return}
        if(articles[0]?.id==id){
            read=id;storage.set('read',read);$('#bell').classList.remove('unread')
        }
        showArticle(id,'news');return
    }
    const code=route.split('-')[1];
    if(!['nq','kospi'].includes(code))return;
    dialog.close();
    const focus=()=>{
        const card=$(`[data-world="${code}"]`);
        if(!card)return;
        $$('.notice-focus').forEach(el=>el.remove());
        const item=alerts.find(a=>a.id===route);
        if(item){
            const record=document.createElement('div');
            record.className='notice-focus';record.textContent=item.text;
            $('.panel-head',card).after(record)
        }
        card.scrollIntoView({block:'center'});
        card.animate?.([{boxShadow:'0 0 0 3px #2763ef'},{boxShadow:'none'}],{duration:1800})
    };
    if(page==='world')focus();
    else {
        window.addEventListener('hashchange',focus,{once:true});
        location.hash='world'
    }
}
actions.openNotice=openNotice;
function alertRow(item){
    const text=typeof item==='string'?item:item.text;
    const route=item.id||('world-'+(text.includes('KOSPI')?'kospi':'nq'));
    return btn(esc(text)+icon('chevron-right',15),'openNotice',route,'event notice-row')
}
function notify(msg,route){
    toast(msg,()=>openNotice(route));
    if(!storage.get('notify',false))return;
    if(window.Guanlan){Guanlan.notifyMarket(String(msg),route);return}
    if(window.Notification?.permission==='granted'){
        try{
            const notice=new Notification('观澜投研',{body:msg,icon:'/static/logo.svg'});
            notice.onclick=()=>{window.focus();notice.close();openNotice(route)}
        }catch{}
    }
}
async function pollNews(){
    if(newsBusy)return;
    newsBusy=true;
    try{
        const res=await api('news');
        newsErr=(res.errors||[]).join(' ');
        if(res.items?.length){
            let items=res.items;
            const fresh=articles.length&&items.find(a=>a.important&&a.time>articles[0].time&&!articles.some(x=>x.id===a.id));
            if(fresh){
                notifiedNews=[fresh,...notifiedNews.filter(a=>a.id!==fresh.id)].slice(0,40);
                storage.set('notifiedNews',notifiedNews);
                notify(fresh.title,'news-'+fresh.id)
            }
            articles=items;$('#bell').classList.toggle('unread',articles[0].id!=read);
        }
    }catch{newsErr='快讯服务暂未响应'}
    finally{newsBusy=false;loadedNews=true;showNews()}
}
function showNews(){
    const feed=$('#feed');if(!feed)return;
    if(page==='news'){
        if(newsMode!=='archive')paintNewsList();
        return
    }
    const x=articles.find(a=>a.important)||articles[0];
    $('#breaking').innerHTML=x?btn(icon('radio',17)+'<strong>'+(x.important?'要闻':'快讯')+'</strong><small>'+esc(x.time.slice(11,16))+'</small><span>'+esc(x.title)+'</span>'+icon('chevron-right',14),'article',x.id,'breaking'):'';
    const rows=articles.filter(a=>(!important||a.important)&&(newsFilter==='全部'||a.category===newsFilter));
    const scroll=$('.timeline',feed)?.scrollTop||0;
    feed.innerHTML=title('7×24 快讯','radio',link('news'))+
       `<div class="news-filters">${tabs(['全部','国内','国际'].map(x=>[x,x]),newsFilter,'filter','tabbar')}${toggle('只看重要','important',important)}</div><div class="timeline">${rows.map(a=>newsRow(a)).join('')||(!loadedNews?loading():empty(newsErr||'该筛选下暂无快讯'))}</div>`;
    $('.timeline',feed).scrollTop=scroll;
}
function newsRow(a,type='news'){
    const full=type==='flash',day=a.time?.slice(0,10),time=a.time?.slice(11,16);
    return btn(`<span class="stamp">${full?esc(day)+' ':day===cnDate().slice(0,10)?'':esc(day?.slice(5))+' '}${esc(time)} <small class="tag ${a.category==='国际'?'abroad':''}">${esc(a.category)}</small>${a.important?'<small class="tag hot">重要</small>':''}</span><span class="headline">${full?newsMarkup(a.title):esc(a.title)}</span>${full?newsPreview(a):''}`,
        'article',a.id,'story'+(a.important?' important':''),`data-type="${type}"`)
}
let openStory;
function findArticle(id,type){
    return [...(type==='macro'?macroNews:articles),...historyRows,...saved,...notifiedNews,openStory].find(a=>a?.id==id)
}
function showArticle(id,type){
    const a=findArticle(id,type);if(!a)return;
    openStory=a;
    const format=type==='flash'?newsMarkup:esc;
    const starred=saved.some(x=>x.id==id),url=/^https?:\/\//.test(a.url)?a.url:'';
    modal('资讯详情',`<article><small>${esc(a.category)}　${esc(a.time)}　${esc(a.source)}</small><h2>${format(a.title)}</h2><p>${format(a.summary===a.title?'':a.summary)}</p></article><div class="toolbar">${btn(icon(starred?'bookmark-check':'bookmark',16)+(starred?'已收藏':'收藏'),'bookmark',id,'btn',`data-type="${type}"`)}${url?`<a class="btn primary" target="_blank" rel="noopener noreferrer" href="${esc(url)}">查看原文 ${icon('external-link',15)}</a>`:''}</div>`);
}
document.addEventListener('DOMContentLoaded',()=>startDashboard());
