'use strict';
async function trackingPage(){
    const kind=page, hot=kind==='hot';
    const root=pageLoad('读取市场跟踪数据');
    if(account?.tier!=='vip'){
        root.classList.add('track-lock');
        root.innerHTML=`${icon(sections[kind][1],36)}<h2>${sections[kind][0]} <b class="vip-badge">VIP</b></h2>
            <p>${hot?'按概念查看热点主线、周期阶段、龙头候选和冰点修复条件。':'对照近 30 天行业 ETF 的量价、份额变化及财经快讯，筛选蓄势板块。'}</p>
            ${account?'<strong>仅 VIP 可用，请联系管理员开通。</strong>':btn('登录 VIP 账号','account','','btn primary')}`;
        return
    }
    const uid=account.uid;
    let filter='全部',code='',busy=false;
    const status=x=>x.boardDay===data.asof?x.boards+' 连板':x.run>=3?x.run+' 连涨':'跟踪中';
    const filters=hot?['全部','连板','连涨','跟踪中']:['全部','蓄势观察','等待确认','资金转弱','涨速偏快','数据不足'];
    let data,theme='',group;
    function switchGroup(id){
        theme=id;filter='全部';code='';draw()
    }
    function matches(x,f){
        if(f==='全部')return true;
        if(!hot)return x.state===f;
        if(f==='连涨')return x.run>=3;
        if(f==='连板')return x.boardDay===data.asof;
        return x.signal!==data.asof
    }
    function draw(){
        const items=data.items, byCode=new Map(items.map(x=>[x.code,x]));
        if(hot&&!theme)theme=data.themes?.main[0]||data.themes?.groups[0]?.id||'all';
        group=theme==='none'?{id:'none',codes:items.filter(x=>!x.concepts?.length).map(x=>x.code)}:
            data.themes?.groups.find(g=>g.id===theme);
        const subset=group?group.codes.map(k=>byCode.get(k)).filter(Boolean):items;
        const count=f=>subset.filter(x=>matches(x,f)).length;
        const guideOpen=!!$('.cycle-guide',root)?.open;
        if(!count(filter))filter='全部';
        const rows=subset.filter(x=>matches(x,filter));
        if(!rows.some(x=>x.code===code))code=rows[0]?.code;
        const summary=hot?`近 5 个交易日 · 已核验 ${data.checked} / ${data.candidates} 个候选 · 涨停池 ${data.poolDays} / 5 日`:
            `近 30 天 · ${items.length} / ${data.total} 个板块 · ${data.days} 个交易日 · ${num(data.newsCount,0)} 条快讯`;
        const warnings=[];
        if(data.stale)warnings.push('更新延迟，当前为历史快照。');
        if(hot&&(!data.boardToday||data.ranked.length<2))warnings.push('部分榜单暂不可用，候选范围有限。');
        if(!hot&&data.newsDays<30)warnings.push('有快讯记录的日期共 '+data.newsDays+' 天。');
        root.className='track';
        root.innerHTML=`<div class="spread"><div><h3>${summary}</h3><small>${hot?(data.final?'收盘':'盘中，信号待收盘确认'):'份额与行情对齐至'} ${esc(data.asof)}　更新 ${esc(data.updated.slice(5,16))}（北京时间）</small></div>
            <div class="toolbar">${link(hot?'sectors':'hot',hot?'看板块资金':'看短线热点')}</div></div>
            ${note(warnings.join(''))}
            ${hot?themePanel(data,group,byCode,guideOpen):''}
            <div class="track-filters">${filters.filter(f=>f==='全部'||count(f)).map(f=>`<button data-filter="${f}" aria-pressed="${filter===f}">${f} <b>${count(f)}</b></button>`).join('')}</div>
            <small>${hot?"列表显示最新涨跌幅，连涨可包含连板":"列表显示近 5 个交易日净申购估算"} · 迷你图为收盘走势</small>
            ${rows.length?`<div class="track-grid"><div class="panel track-list" aria-label="${hot?'股票与当日涨跌幅':'板块与近5日净申购估算'}">${rows.map(x=>{
                const delta=hot?x.change:x.recent;
                return `<button data-code="${esc(x.code)}" aria-pressed="${x.code===code}">
                <span><b>${esc(x.name)}</b><small>${hot?fmtCode(esc(x.code)):'ETF '+esc(x.code.slice(2))}</small></span>
                ${spark(x.series.map(v=>v.close),hot?x.gain:x.change)}
                <span><b class="${tone(delta)}">${hot?pct(delta):sign(delta)+' 亿'}</b><small>${hot?status(x):esc(x.state)+' · '+x.score+'/5'}</small></span></button>`
            }).join('')}</div><section class="panel track-detail"></section></div>`:empty('当前筛选范围内暂无符合条件的标的')}`;
        const picker=$('#theme-select',root);
        if(picker)picker.onchange=()=>switchGroup(picker.value);
        if(rows.length)select(code)
    }
    function select(value){
        const x=data.items.find(item=>item.code===value);
        if(!x)return;
        code=value;
        $$('.track-list button',root).forEach(b=>{
            const chosen=b.dataset.code===value;
            b.setAttribute('aria-pressed',String(chosen));
            if(chosen){
                const box=b.parentNode;
                if(b.offsetTop<box.scrollTop||b.offsetTop+b.offsetHeight>box.scrollTop+box.clientHeight)
                    box.scrollTop=b.offsetTop-box.clientHeight/2+b.offsetHeight/2
            }
        });
        const detail=$('.track-detail',root);
        detail.innerHTML=`<div class="spread"><div><h2>${esc(x.name)} <small>${fmtCode(esc(x.code))}</small></h2>
            <span class="track-tag">${hot?status(x):esc(x.state)}</span>
            <small>${hot?'最近触发 '+esc(x.signal)+(x.boards?' · '+esc(x.boardDay.slice(5))+' '+x.boards+'连板':'')+' · 连涨 '+x.run+' 日':'满足 '+x.score+' / 5 项 · 资金覆盖 '+x.coverage+' / '+data.days+' 日'}</small></div>
            <div class="toolbar">${favoriteButton(x.code,x.name)}${btn('分时与 K 线','stock',x.code)}</div></div>
            ${hot?hotDetail(x,group,data):sectorDetail(x,data)}
            <small>${hot?'综合新浪、腾讯、东方财富和同花顺的可用数据。仅跟踪榜单样本，除权除息可能影响量价估算。':'来源为上交所 ETF 份额、新浪或腾讯行情及新浪焦点快讯。'} 仅供研究，信号不保证收益。</small>`;
        plot($('.plot',detail),x.series,hot?{candle:true,volume:true,lines:[]}:
            {lines:[['flow','净申购估算（亿）',teal],['close','收盘',blue]],columns:'flow',dual:'flow',dp:3,area:false})
    }
    root.onclick=e=>{
        const b=e.target.closest('[data-filter],[data-code],[data-theme],[data-leader]');
        if(!b||!data)return;
        if(b.dataset.theme){switchGroup(b.dataset.theme);return}
        if(b.dataset.leader){
            filter='全部';code=b.dataset.leader;draw();
            $('.track-detail',root)?.scrollIntoView({block:'start'});return
        }
        if(b.dataset.filter){filter=b.dataset.filter;draw()}
        else select(b.dataset.code)
    };
    async function refresh(){
        if(busy||(data&&document.hidden)||!root.isConnected)return;
        busy=true;
        try{
            const next=await accountAPI('tracking',{kind,uid});
            if(!root.isConnected||uid!==account?.uid||account.tier!=='vip')return;
            if(data?.ts!==next.ts||data?.stale!==next.stale){data=next;draw()}
        }catch(e){
            if(root.isConnected){data=null;root.className='panel';root.innerHTML=retry(e.message)}
        }finally{busy=false}
    }
    await refresh();
    if(!root.isConnected)return;
    const timer=setInterval(()=>root.isConnected?refresh():clearInterval(timer),15*60000);
    window.addEventListener('guanlan:navigate',()=>clearInterval(timer),{once:true})
}

function sectorDetail(x,d){
    return `<div class="track-stats">
        ${metric('30天净申购估算',sign(x.net),tone(x.net),'亿')}
        ${metric('近5日净申购估算',sign(x.recent),tone(x.recent),'亿')}
        ${metric('近5日涨幅',pct(x.short),tone(x.short))}
        ${metric('近7天相关快讯',x.mentions,'','条')}</div>
        <div class="spread"><h3>ETF 收盘与资金变化</h3><small>蓝线为价格，红绿柱为净申购估算（亿元）</small></div>
        <div class="plot"></div>
        <h3>筛选依据</h3>
        <div class="track-checks">${x.checks.map(([label,ok],i)=>`<div class="${ok?'passed':''}"><b>${ok?'✓':'–'}</b> ${esc(label)} <small>${['30天涨跌 '+pct(x.change),'增份 '+x.positive+' / 5 日','量比 '+num(x.volume)+' 倍','距高点 '+num(100*(x.high/x.close-1))+'%','30天共 '+x.count+' 条'][i]}</small></div>`).join('')}</div>
        <h3>相关快讯 <small>近 30 天 · 最近 ${x.news.length} 条</small></h3>
        <div class="track-news">${x.news.map(n=>`<a href="${esc(n.url)}" target="_blank" rel="noopener noreferrer"><small>${esc(n.time.slice(5,16))}</small>${esc(n.title)}</a>`).join('')||'暂无匹配快讯'}</div>
        <details><summary>如何判定蓄势</summary>自 ${esc(d.start)} 起，以单只代表 ETF 的份额增减乘当日收盘价估算净申购，缺失日不计。窗口内覆盖至少 80% 且净申购为正，近 5 日净流入且至少 3 日增份，距最高收盘价不超过 6%，5 日涨幅在 −2% 至 6%，近 7 天有相关快讯，并满足至少 4 项才入选。放量指 5 日均量为此前 10 日的 1.05 至 2 倍。近 7 天至少 2 条且日均多于此前 23 天即为升温。标题关键词匹配只表示关注度，可能包含利空。ETF 申赎不能代表全板块资金。</details>`
}

function hotDetail(x,group,data){
    const range=a=>a?a.map(v=>num(v)).join(' – '):'暂不触发';
    const proxy=!isNum(x.cost);
    const ice=group?.cycle?.ice;
    const trial=ice?.ready&&!data.stale&&data.final&&group.leaders.includes(x.code)&&x.entry;
    const tags=`<div class="stock-tags">${group?.leaders?.includes(x.code)?'<b>龙头候选</b>':''}${(x.concepts||[]).map(name=>{
        const t=data.themes?.groups.find(g=>g.name===name);
        return t?`<button data-theme="${esc(t.id)}" aria-pressed="${group===t}">${esc(name)}</button>`:`<span>${esc(name)}</span>`
    }).join('')||'概念待核验'}</div>`;
    return `<div>${tags}
        ${x.triggerReason?`<small>${esc(x.triggerReason[0])} 涨停归因 · ${esc(x.triggerReason[1])}</small>`:''}</div>
        ${trial?note(`板块出现冰点后修复，仅作轻仓试错观察。等待个股缩量企稳，跌破 ${num(x.invalid)} 元或指数跌破 ${num(ice.band[0])} 点即失效。`):''}
        <div class="track-stats">
        ${metric('最新价',num(x.price),tone(x.change))}
        ${metric('当日涨幅',pct(x.change),tone(x.change))}
        ${metric('近5日涨幅',pct(x.gain),tone(x.gain))}
        ${metric('10日量加权价',num(x.typical))}</div>
        <div class="spread"><h3>近 20 个交易日</h3><small>${esc(x.source)} · 成交量</small></div><div class="plot"></div>
        <h3>短线情景测算 <small>价格单位为元</small></h3>
        <div class="track-scenarios">
        <div><span>${proxy?'放量阳线成本参考':'主力成本估算'}</span><b>${num(proxy?x.proxy:x.cost)}</b><small>${proxy?'主力数据不足 · '+x.expanded+' 日放量阳线':x.flowDays+' 日净流入加权'}</small></div>
        <div><span>上行参考区间</span><b>${range(x.target)}</b><small>${x.target?x.target.map(v=>pct((v/x.price-1)*100,1)).join(' 至 '):'波动数据不足'}</small></div>
        <div><span>个股回踩参考区</span><b>${range(x.entry)}</b><small>${esc(x.basis)} ${num(x.anchor)}${x.entry?' · 跌破 '+num(x.invalid)+' 失效':''}</small></div></div>
        ${note((data.stale?'历史快照，不作当前判断。':'')+x.risk+'。主力真实持仓不可直接观测，区间仅为波动情景。')}
        <details><summary>样本、成本和区间算法</summary>近 5 个交易日出现过连续 2 板，或在榜单及跟踪池中核验连续上涨至少 3 日，信号中断后仍保留至最近触发日移出窗口。连涨含连板。成本用近 10 日典型价（高、低、收的均值）按资金净流入正值加权，以新浪 R0 或东方财富主力净额作为主力交易代理，要求全覆盖且至少 2 日流入。资金不足时另列放量阳线参考价，按上涨阳线超出前 5 日均量的部分加权，至少 2 日有效，仅反映量价。上行区间为现价加 1 至 2 倍 14 日平均真实波幅（${num(x.atr)}）。突破时观察前 20 日高点，否则观察 5 日均线，上下各 0.25 倍波幅且不高于现价。跌破支撑下方 1 倍波幅失效，跳空或涨跌停可能无法成交。</details>`
}
