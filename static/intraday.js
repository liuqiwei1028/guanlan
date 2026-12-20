'use strict';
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
    el.innerHTML=stats+`<div class="legends">${legend(lines)}</div><div class="plot ${compact?'pane-plot':''}" ${compact?'':'id="stockPlot"'}></div>
        ${source(data.source,last.time)}`;
    plot($('.plot',el),bars,{intra:true,session:!isUSCode(data.code),volume:true,prev:q.prev,lines})
}
let refreshingMinute=false;
function inRefreshWindow(code){
    const t=cnDate().slice(11,16);
    // Include the US daylight-saving and standard-time windows in Beijing time.
    return isUSCode(code)?(t>='21:25'||t<='05:10'):(t>='09:25'&&t<='15:05')
}
async function refreshMinute(force=true){
    if(refreshingMinute||document.hidden||page!=='micro'||microPeriod!=='minute')return;
    const target=$('#intraday');
    refreshingMinute=true;
    try{
        if(layout!=='1')await Promise.all($$('.pane').filter(el=>force||inRefreshWindow(el.dataset.code)).map(el=>fillPane(el,true)));
        else if(target&&(force||inRefreshWindow(stock))){
            const d=await api('history?period=minute&code='+stock);
            if(target.isConnected&&d.bars?.length)minuteChart(target,d)
        }
    }catch{/* Keep the previous timestamp visible when the source is unavailable. */}
    finally{refreshingMinute=false}
}
setInterval(()=>refreshMinute(false),30000);
document.addEventListener('visibilitychange',refreshMinute);
