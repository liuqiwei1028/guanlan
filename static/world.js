'use strict';
const worldPeriods={nq:'minute',kospi:'minute'};
const worldOptions=[['minute','全天分时'],['day','日 K'],['week','周 K'],['seconds','秒级']];

function worldPage(){
    main.innerHTML=heading('外围市场异动',btn(icon(paused?'play':'pause',15)+(paused?'继续监测':'暂停监测'),'pause'),false)+
    `<div class="two">${Object.keys(worldPeriods).map(c=>`<section class="panel world-card" data-world="${c}">
        ${title(c==='nq'?'纳指期货 CFD':'韩国 KOSPI',c==='nq'?'activity':'globe')}
        <div id="w-${c}" class="world-quote">${paused?'异动监测已暂停':loading('读取最新报价')}</div>
        <div class="segments">${worldOptions.map(([k,v])=>btn(v,'worldPeriod',k)).join('')}</div>
        <div class="world-series"></div>
    </section>`).join('')}</div>
    <section class="panel world-config"><div class="toolbar">
        <div class="toolbar"><b>监测窗口</b>${tabs(['10','30','60','120'].map(x=>[x,x+' 秒']),seconds,'seconds')}</div>
        <div class="toolbar"><label for="threshold"><b>涨跌阈值</b></label>
        <input type="number" min=".01" step=".01" max="20" id="threshold" value="${threshold}"> % ${btn('应用','applyThreshold','','btn primary')}</div>
    </div>${note('分时显示最近交易时段的分钟报价，跨午夜按北京时间连续显示。秒级曲线使用监测期间的最近 180 笔报价。报价延迟超过 12 秒或休市时暂停异动判断，同方向 60 秒内只提醒一次。')}</section>
    <section class="panel">${title('异动记录','bell-ring','<small>北京时间</small>')}<div id="alerts"></div></section>`;
    for(const card of $$('.world-card'))worldSwitch(card,worldPeriods[card.dataset.world]);
    renderAlerts();pollWatch()
}

actions.worldPeriod=(period,button)=>worldSwitch(button.closest('.world-card'),period);

function worldSwitch(card,period){
    const code=card.dataset.world;
    worldPeriods[code]=period;
    for(const b of $$('[data-act=worldPeriod]',card)){
        b.classList.toggle('active',b.dataset.val===period);
        b.setAttribute('aria-pressed',String(b.dataset.val===period))
    }
    // Replacing the plot detaches pending requests for the previous period.
    $('.world-series',card).innerHTML=`<div id="p-${code}" class="plot"></div><div class="world-caption"></div>`;
    const panel=$('.plot',card);
    if(period==='seconds'){
        panel.innerHTML=empty(paused?'监测已暂停':'等待有效报价');
        panel.nextElementSibling.textContent='最近 180 笔报价 · 北京时间'
    }else{
        panel.innerHTML=loading('读取历史行情');
        worldLoad(code,period,panel)
    }
}

async function worldLoad(code,period,panel){
    if(panel.dataset.busy)return;
    panel.dataset.busy='1';
    const caption=panel.nextElementSibling;
    try{
        const data=await api(`world-history?code=${code}&period=${period}`);
        if(!panel.isConnected)return;
        const rows=data.bars;
        if(!rows?.length)throw Error('本周期暂无可用数据');
        const minute=period==='minute',first=rows[0],last=end(rows);
        const options=minute?{intra:true,prev:data.prev,lines:[['close','价格',blue]]}:
            {candle:true,volume:rows.some(b=>b.volume>0),lines:[],long:period==='week'};
        plot(panel,rows,options);
        const timing=minute?`${first.time.slice(5)} 至 ${last.time.slice(5)}（北京时间）`:
            `${first.time} 至 ${last.time} · ${rows.length} ${period==='day'?'日':'周'}`;
        const description=minute?`${data.samples} 个分钟点 · 最新 ${num(last.close)}${data.prev?' · 昨收 '+num(data.prev):''}`:
            `开 ${num(last.open)}　高 ${num(last.high)}　低 ${num(last.low)}　收 ${num(last.close)}`;
        const warning=data.fallback?note(code==='nq'?'备用图表为 NQ=F 期货，与顶部 CFD 报价可能有差异。':'备用图表仅显示数据源提供的交易时段。'):'';
        caption.innerHTML=`<div>${esc(description)}</div><div>${esc(data.source)} · ${esc(timing)}</div>${warning}`
    }catch(e){
        if(!panel.isConnected)return;
        if($('canvas',panel)){
            if(!$('.world-delay',caption))caption.insertAdjacentHTML('beforeend','<b class="world-delay">更新延迟，保留上次数据</b>')
        }else{
            panel.innerHTML=`<div class="empty">${esc(e.message)} ${btn('重试','worldPeriod',period,'link')}</div>`
        }
    }finally{delete panel.dataset.busy}
}

function worldTick(q){
    if(worldPeriods[q.code]!=='seconds')return;
    const panel=$('#p-'+q.code);
    if(!panel||panel.dataset.stamp===String(q.ts))return;
    panel.dataset.stamp=String(q.ts);
    if(q.points?.length>1){
        const bars=q.points.map(([t,v])=>({time:new Date(t*1000+28800000).toISOString().slice(11,19),close:v}));
        plot(panel,bars,{seconds:true})
    }else panel.innerHTML=empty(q.closed?'休市期间无新增样本':'等待下一笔有效报价')
}

function refreshWorld(){
    if(page!=='world'||document.hidden||paused)return;
    for(const [code,period] of Object.entries(worldPeriods)){
        const panel=$('#p-'+code);
        if(panel&&period!=='seconds')worldLoad(code,period,panel)
    }
}
setInterval(refreshWorld,60000);
document.addEventListener('visibilitychange',refreshWorld);
