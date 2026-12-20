'use strict';
async function derivativesPage(){
    const root=pageLoad('读取中金所日行情与持仓排名');
    if(account?.tier!=='vip'){
        root.classList.add('track-lock');
        root.innerHTML=`${icon('chart-column',36)}<h2>股指期货与指数期权 <b class="vip-badge">VIP</b></h2>
        <p>查看中金所各期限的多空持仓、远月升贴水、认沽认购比和隐含波动率变化。</p>
        ${account?'<strong>仅 VIP 可用，请联系管理员开通。</strong>':btn('登录 VIP 账号','account','','btn primary')}`;
        return
    }
    const uid=account.uid;
    let d,code='IF',trend='net';
    const fmt=(v,n=0,unit='')=>isNum(v)?num(v,n)+unit:'—';
    const change=(v,n=0,unit='')=>isNum(v)?sign(v,n)+unit:'—';
    function renderContracts(){
        const x=d.items.find(i=>i.code===code)||d.items[0];
        if(!x){root.innerHTML=empty('当日暂无股指合约');return}
        code=x.code;
        const far=x.futures.at(-1),near=x.options?.[0],t=x.totals;
        const opts=[['net','净空持仓','手',blue],['basisPct','远月升贴水','%',teal]];
        if(x.option)opts.push(['oiPCR','持仓 PCR','',violet],['iv','近月 IV','%',orange]);
        if(!opts.some(a=>a[0]===trend))trend='net';
        const [,name,unit,color]=opts.find(a=>a[0]===trend);
        const hist=x.history||[];
        const key=trend==='basisPct'?'basisCode':trend==='iv'?'ivCode':'';
        const rolls=key?hist.slice(1).filter((p,i)=>p[key]&&hist[i][key]&&p[key]!==hist[i][key]):[];
        const values=hist.filter(p=>isNum(p[trend]));
        const label=trend==='basisPct'?'远月合约收盘相对现货':trend==='iv'?'近月平值年化隐含波动率':trend==='oiPCR'?'认沽持仓量 ÷ 认购持仓量':'排名会员空单 − 多单';
        root.className='deriv';
        root.innerHTML=`<div class="spread"><h3>中金所 · 盘后跟踪</h3><small>交易日 ${esc(d.asof)}　更新 ${esc(d.updated)}（北京）</small></div>
        ${d.stale?note('数据更新延迟，当前展示最近一次成功采集的快照。'):''}
        <div class="contract-switch">${d.items.map(i=>`<button data-index="${esc(i.code)}" aria-pressed="${i.code===code}">
            <span>${esc(i.name)} <small>${esc(i.code)}${i.option?' / '+esc(i.option):''}</small></span>
            <strong>${num(i.spot)}</strong></button>`).join('')}</div>
        <section class="panel">
            <div class="spread"><h2>${esc(x.name)} · 股指期货</h2><small>各合约前 20 名 · ${x.ranked} / ${x.futures.length} 个合约</small></div>
            <div class="der-stats">
            ${metric('多单（手）',fmt(x.long))}
            ${metric('空单（手）',fmt(x.short))}
            ${metric('净空单（手）',fmt(x.net))}
            ${metric('净空日变化',change(x.netChange))}
            ${metric('远月升贴水',pct(far?.basisPct),tone(far?.basisPct))}
            ${metric('远月价差（点）',change(far?.basis,2),tone(far?.basis))}</div>
            ${x.ranked<x.futures.length?note('部分合约未取得排名数据，汇总仅以已披露合约为准。'):''}
            ${dataTable(['合约 / 到期日','收盘','升贴水点数','升贴水率','总持仓（手）','多单','空单','净空单','净空日变动'],x.futures.map(f=>[
                `<b>${esc(f.code)}</b><small>${esc(f.expiry||"日期待核实")}</small>`,num(f.close),`<span class="${tone(f.basis)}">${change(f.basis,2)}</span>`,
                pct(f.basisPct),fmt(f.oi),fmt(f.long),fmt(f.short),fmt(f.net),change(f.netChange)]))}
            <small>升贴水为期货收盘减去指数收盘，正数为升水，负数为贴水。净空为负表示排名会员净多。</small>
        </section>
        <section class="panel">
            <div class="spread"><h2>近 ${hist.length} 个交易日</h2><div class="der-trends">${opts.map(([k,v])=>`<button data-trend="${k}" aria-pressed="${k===trend}">${v}</button>`).join('')}</div></div>
            <div class="spread"><span>${label}${unit?'（'+unit+'）':''}</span><small>${rolls.map(p=>esc(p.time.slice(5))+' 换月至 '+esc(p[key])).join('　')}</small></div>
            <div class="plot" id="derTrend"></div>
            ${values.length&&values.length<hist.length?'<small>未披露的日期留空。</small>':''}
        </section>
        <section class="panel">
            <div class="spread"><h2>${esc(x.name)} · 指数期权</h2><small>${esc(x.option||'')}</small></div>
            ${!x.option?'<p class="muted">该指数暂无对应的中金所指数期权。可切换至沪深 300、上证 50 或中证 1000。</p>':!t||!near?empty('当日期权数据暂缺'):`
            <div class="der-stats">${metric('成交 PCR',num(t.volumePCR,3))}${metric('持仓 PCR',num(t.oiPCR,3))}
                ${metric('总持仓（手）',fmt(t.oi))}${metric('持仓日变化',change(t.oiChange))}
                ${metric('近月平值 IV',fmt(near.iv,2,'%'))}${metric('IV 日变动',change(near.ivChange,2),'','百分点')}</div>
            ${dataTable(['合约 / 到期日','平值行权价','IV','IV 变化（百分点）','成交 PCR','持仓 PCR','认沽持仓','认购持仓','总持仓','持仓日变动','认沽成交','认购成交'],x.options.map(o=>[
                `<b>${esc(o.code)}</b><small>${esc(o.expiry||"日期待核实")}</small>`,num(o.strike),fmt(o.iv,2,'%'),change(o.ivChange,2),num(o.volumePCR,3),num(o.oiPCR,3),fmt(o.putOI),fmt(o.callOI),fmt(o.oi),change(o.oiChange),fmt(o.putVolume),fmt(o.callVolume)]))}
            <small>PCR 按认沽除以认购计算，汇总先合计各期限的手数。IV 变化与上一交易日的同到期合约相比。</small>`}
        </section>
        <details class="panel"><summary>数据来源与计算说明</summary>
        <p>每日收盘后更新，覆盖中金所未到期的股指期货和股指期权。多单和空单按每个合约持买、持卖排名分别统计，排名名单可能不同。净空日变化只比较前后两日相同的合约。净空单仅描述这些会员的差额，不能代表全市场方向。</p>
        <p>远月指最晚到期的合约，升贴水率为价差除以当日指数收盘价。换月可能引起曲线跳变。指数期权 IV 采用平值认购及认沽结算价，通过平价关系估算远期价格，再按 Black 76 模型反推，采用零利率和实际天数 / 365 的假设。缺失或不满足计算条件显示横线。</p>
        <p>日行情与持仓排名来自中金所，指数收盘取自公开行情。对比交易日 ${esc(d.previous)}。仅供研究。</p></details>`;
        const target=$('#derTrend',root);
        if(values.length)plot(target,hist,{lines:[[trend,name,color]],columns:trend==='net'||trend==='basisPct'?trend:null,dp:trend==='net'?0:trend==='oiPCR'?3:2,unit:unit,area:false});
        else target.innerHTML=empty('该指标暂无有效历史记录')
    }
    root.onclick=e=>{
        const b=e.target.closest('[data-index],[data-trend]');
        if(!b||!d)return;
        if(b.dataset.index)code=b.dataset.index;
        if(b.dataset.trend)trend=b.dataset.trend;
        renderContracts()
    };
    try{
        d=await accountAPI('tracking',{kind:'derivatives',uid});
        if(root.isConnected&&account?.uid===uid&&account.tier==='vip')renderContracts()
    }catch(e){if(root.isConnected)root.innerHTML=retry(e.message)}
}
