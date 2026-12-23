'use strict';
function supportsMinuteFlow(code){
    return isUSCode(code)||/^(?:sh(?:60|68)\d{4}|sz(?:00|30)\d{4}|bj\d{6})$/.test(code)
}
function flowPanel(code){
    return supportsMinuteFlow(code)?`<section class="panel minute-flow" id="minuteFlow">${loading('正在分析分钟量价')}</section>`:''
}
function showMinuteFlow(panel,data){
    if(!panel?.isConnected)return;
    const points=data.minuteFlow||[],stamp=data.bars?.at(-1)?.time;
    const heading=title('主力资金监控','radio',`<small>${esc(stamp||'')} ${isUSCode(data.code)?'美东时间':'北京时间'}</small>`);
    if(!stamp){
        panel.innerHTML=heading+empty(data.error||'暂无分时成交数据');
        return
    }
    const rows=points.map(p=>{
        const incoming=p.side==='in',color=incoming?'red':'green';
        return btn(`<time>${esc(p.time.slice(11,16))}</time>
            <b class="${color}">● 疑似${incoming?'进场':'离场'}</b>
            <span>${num(p.price)} <em class="${color}">${pct(p.move)}</em></span>
            <span>${num(p.volume,0)} 股</span><strong>${num(p.multiple)} 倍</strong>${icon('chevron-right',14)}`,
            'pinMinute',p.time,'minute-hit','title="在分时图定位"')
    }).join('');
    panel.innerHTML=heading+`<div class="spread"><span><b class="red">●</b> 疑似进场　<b class="green">●</b> 疑似离场</span>
        <small>仅本交易日 · 最多 5 条</small></div>
        ${rows?`<div class="minute-head"><span>时间</span><span>方向</span><span>成交价 / 分钟涨跌</span><span>分钟成交量</span><span>放量倍数</span></div>${rows}`:
        empty(data.bars.length<7?'正在积累分钟样本':'暂未发现明显的放量异动')}
        <details><summary>判断依据</summary><p>取此前最多 20 个有效分钟，至少需要 5 个样本。成交量达到中位数的 1.8 倍，且分钟涨跌幅绝对值达到中位数的 1.6 倍并不低于 0.08% 时，按涨跌方向标记。按放量和价格变化的相对强度取前五，再按时间倒序展示。点击记录可定位分时图。公开量价只能推测资金方向，无法确认交易者身份。</p></details>`
}
async function loadMinuteFlow(){
    const panel=$('#minuteFlow');
    if(!panel||microPeriod==='minute'||panel.dataset.busy)return;
    panel.dataset.busy='1';
    try{
        const data=await api('history?period=minute&code='+stock);
        showMinuteFlow(panel,data)
    }catch(e){showMinuteFlow(panel,{error:e.message,code:stock})}
    finally{delete panel.dataset.busy}
}
actions.pinMinute=async time=>{
    const code=stock;
    if(microPeriod!=='minute'){
        microPeriod='minute';
        await microPage()
    }
    if(page!=='micro'||stock!==code)return;
    const chart=$('#intraday .plot');
    if(!chart?._pinMinute?.(time)){toast('该分钟已不在最新分时数据中');return}
    chart.scrollIntoView({block:'center',behavior:'smooth'})
};
function minuteChart(el,data,compact=false){
    const bars=data.bars,last=bars.at(-1);
    const q=data.quote?.time?.slice(0,10)===last.time.slice(0,10)?data.quote:{};
    const price=last.close,change=q.prev?(price/q.prev-1)*100:null;
    let volume=0,weighted=0;
    for(const b of bars){
        volume+=b.volume||0;
        weighted+=b.close*(b.volume||0);
        b.avg=volume?weighted/volume:null
    }
    const lines=[['close','分时',blue,price],['avg','量加权均价',orange,last.avg]];
    const stats=compact?
        `<div class="spread pane-quote"><div class="pane-price ${tone(change)}"><strong>${num(price)}</strong> ${pct(change)}</div><small class="tick-label">${esc(last.time)}</small></div>`:
        `<div class="row statsrow">${metric('最新分时价',num(price),tone(change))}${metric('涨跌幅',pct(change),tone(change))}${metric('昨收',num(q.prev))}${metric('最高',num(q.high))}${metric('最低',num(q.low))}</div>`;
    el.innerHTML=stats+`<div class="legends">${legend(lines)}${data.minuteFlow?.length&&!compact?'<span class="red">● 疑似进场</span><span class="green">● 疑似离场</span>':''}</div><div class="plot ${compact?'pane-plot':''}" ${compact?'':'id="stockPlot"'}></div>
        ${source(data.source,last.time)}`;
    plot($('.plot',el),bars,{intra:true,session:!isUSCode(data.code),volume:true,prev:q.prev,lines,marks:data.minuteFlow})
    if(!compact)showMinuteFlow($('#minuteFlow'),data)
}
let refreshingMinute=false;
function inRefreshWindow(code){
    const t=cnDate().slice(11,16);
    // Include the US daylight-saving and standard-time windows in Beijing time.
    return isUSCode(code)?(t>='21:25'||t<='05:10'):(t>='09:25'&&t<='15:05')
}
async function refreshMinute(force=true){
    if(refreshingMinute||document.hidden||page!=='micro')return;
    if(microPeriod!=='minute'){
        if(force||inRefreshWindow(stock))await loadMinuteFlow();
        return
    }
    const target=$('#intraday');
    refreshingMinute=true;
    try{
        if(layout!=='1')await Promise.all($$('.pane').filter(el=>force||inRefreshWindow(el.dataset.code)).map(el=>fillPane(el,true)));
        else if(target&&(force||inRefreshWindow(stock))){
            const d=await api('history?period=minute&code='+stock);
            if(!target.isConnected)return;
            if(d.bars?.length)minuteChart(target,d);
            else if($('#minuteFlow'))showMinuteFlow($('#minuteFlow'),d)
        }
    }catch{/* Keep the previous timestamp visible when the source is unavailable. */}
    finally{refreshingMinute=false}
}
setInterval(()=>refreshMinute(false),30000);
document.addEventListener('visibilitychange',refreshMinute);
