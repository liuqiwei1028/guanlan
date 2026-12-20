'use strict';
// Keep signals in the active chart only. Paid results never enter the public history cache.
function flowOn(){
    return account?.tier==='vip'&&storage.get(account.uid+':flow',false)===true
}
function flowControl(){
    if(microPeriod==='minute')return '';
    const on=flowOn();
    return `<div class="flow-control">
        ${btn('资金进出 <span class="vip-badge">VIP</span><i></i>','flowToggle','','flow-switch',`role="switch" aria-checked="${on}"`)}
        <span class="flow-key" ${on?'':'hidden'}><b class="red">B</b> 疑似流入　<b class="green">S</b> 疑似流出</span>
        ${btn('计算说明','flowHelp','','link')}
        </div>`
}
function pricePlot(el,bars,options,count){
    const visible=bars.slice(-count);
    const values=bars.slice(-128).map(b=>[b.time.slice(0,10),b.high,b.low,b.close,b.volume]);
    const status=document.createElement('div');
    status.className='flow-status';
    el.after(status);
    const draw=points=>plot(el,visible,{...options,flow:points});
    el._flow=async()=>{
        const seq=el._flowRequest=(el._flowRequest||0)+1;
        draw(null);
        status.textContent='';
        if(!flowOn())return;
        const uid=account.uid;
        const current=()=>el.isConnected&&el._flowRequest===seq&&flowOn()&&account.uid===uid;
        status.textContent='正在计算量价信号…';
        try{
            const data=await accountAPI('tracking',{kind:'flow',uid,bars:values});
            if(!current())return;
            const map=new Map(data.points.map(p=>[p.time,p]));
            const result=visible.map(b=>map.get(b.time.slice(0,10)));
            draw(result);
            const signals=result.filter(p=>p?.signal);
            const last=signals.at(-1);
            if(!result.some(Boolean)){status.textContent='缺少连续 11 根有效量价数据，暂无法判断';return}
            status.innerHTML=last?`最近 <b class="${last.signal==='B'?'red':'green'}">${last.signal}</b> · ${esc(last.time)}　压力 ${sign(last.value)}　量比 ${num(last.ratio)}`:'图内尚未触发资金信号';
            if(!result.at(-1))status.textContent+=' · 最新数据不足';
        }catch(e){
            if(current())status.textContent=e.message+'，可重新启用'
        }
    };
    el._flow()
}
Object.assign(actions,{
    flowToggle:(_,button)=>{
        if(!account)return accountModal();
        if(account.tier!=='vip')return toast('资金进出指标仅向 VIP 会员开放');
        storage.set(account.uid+':flow',!flowOn());
        button.setAttribute('aria-checked',String(flowOn()));
        $('.flow-key',button.parentElement).hidden=!flowOn();
        for(const el of $$('#stockPlot,.pane-plot'))el._flow?.()
    },
    flowHelp:()=>modal('资金进出 · 量价估算',`<p>红色 <b class="red">B</b> 标在 K 线下方，表示疑似流入。绿色 <b class="green">S</b> 标在 K 线上方，表示疑似流出。点按或悬停查看当根数据。</p>
    <p>将收盘价在本根高低区间的位置映射到 −1 至 +1，高低相同记为 0。用最近 5 根成交量加权求平均，得到资金压力。量比为本根成交量除以前 10 根均量。</p>
    <p>量比至少为 1 时，压力达到 +0.10、收在区间上半部且较前收上涨，标 B。压力降至 −0.10、收在下半部且较前收下跌，标 S。同一方向要等压力回到零或穿越零才会重新标记。</p>
    ${note('仅按当时已有的 K 线推算。未收盘信号可能变化，量价不能确认实际交易主体或真实资金流向。')}`)
});
