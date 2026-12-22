'use strict';

function cycleGuide(open){
    const steps=[
        ['潜伏酝酿','指数窄幅整理，先记录哪些股票反复走强。'],
        ['启动','热度从低位上穿 52，观察能否出现同题材跟涨。'],
        ['持续发酵','五日涨幅为正，强势股从少数扩散到更多成员。'],
        ['加速','量价升温、指数走强，留意冲高回落。'],
        ['高潮一致','连续处于强势区，检查利好是否还能推动上涨。'],
        ['高位分歧','指数从高热区回落，看龙头能否稳住、跟随股是否掉队。'],
        ['分歧修复','强势回落后热度反弹，可能再发酵；修复失败则转弱。'],
        ['退潮扩散','五日走势转弱，警惕补跌和回流失败。'],
        ['情绪冰点','深回撤叠加低热度，仍可能继续下跌。'],
        ['混沌试错','低位反弹或方向未明，等下一轮启动得到确认。']
    ];
    return `<details class="cycle-guide" ${open?'open':''}><summary>题材周期指南 · 如何识别分歧、退潮与冰点</summary>
        <p>先看主线，再看概念指数，最后核对龙头。不同题材可处于不同阶段，周期允许跳过、反复或提前结束。</p>
        <ol>${steps.map(([s,t])=>`<li><b>${s}</b>${t}</li>`).join('')}</ol>
        <p><b>如何读热度</b>　只用同花顺概念指数。近 20 日收盘位置占 35 分，五日涨幅占 30 分，单日涨幅占 20 分，方向量比占 15 分。涨幅分别在 ±6% 和 ±2.5% 间线性计分，量比用当日成交量除以前五日均量，放量上涨加分，放量下跌减分。比较前五日热度路径判阶段，同分可能处在不同阶段。</p>
        <p><b>如何找主线</b>　指数热度折算 30 分，今日连板或连涨样本数占 20 分，连板数占 15 分，今日与近五日涨停原因与概念关键词吻合度占 25 分，组内上涨占比占 10 分。总分至少 55、今日至少 3 只触发、有涨停题材佐证和活跃龙头，排除潜伏、退潮、冰点和混沌，取前三个重叠较少的方向。排名限于已核验样本，分数不代表上涨概率。</p>
        <p><b>如何找龙头</b>　仅选今日触发、当日与五日均上涨的成员。按连板高度、连涨天数、涨停原因匹配及一日和五日涨幅综合排序，最多列两只。概念归属来自同花顺 F10，涨停原因按关键词匹配，所属概念未必是上涨原因。</p>
        <p><b>如何观察冰点</b>　以前最多 120 个交易日的滚动十日收盘回撤为样本，取第 85 至 95 百分位，投射到近十日最高收盘点位。进入深回撤区且热度 ≤ 25、当日未上涨才标记冰点。检测到冰点后，沿用当时区间最多三个交易日。若跌穿下沿，停止沿用该试错情景。</p>
        <p><b>龙头股联动估算</b>　只在指数高于观察区且近期未触发冰点时测算。用同一组 20 个交易日的 19 组日收益，估算个股对指数的敏感度 β。情景价 = 个股现价 ×（1 + β × 指数到区间的涨跌幅）。仅展示相关系数 ≥ 0.5、β 介于 0.2 到 3 且数据充分的结果。样本较短，除权、停牌、个股消息均可能使估算失效。</p>
        <p><b>何时再看轻仓试错</b>　只有收盘后、覆盖充分、至少三只样本，且观察区的四项同时满足才提示修复观察。再核对候选股能否缩量回踩支撑并企稳。一字行情、跌破个股失效位或板块再转弱都应放弃。阈值为研究假设，未经收益回测，不预测确切底部。</p>
    </details>`
}

function themePanel(data,g,byCode,open){
    const t=data.themes, groups=t?.groups||[], stale=data.stale||!data.final;
    const primary=(t?.main||[]).map(id=>groups.find(v=>v.id===id)).filter(Boolean);
    const title=data.stale?'历史主线候选':data.final?'热点主线候选':'盘中主线观察';
    const groupOption=v=>`<option value="${esc(v.id)}" ${g===v?'selected':''}>${esc(v.name)} · ${v.codes.length} 只 · ${esc(v.cycle?.stage||'待核验')}</option>`;
    return `<section class="panel themes">
        <div class="spread"><h2>${title} <small>${esc(data.asof)}</small></h2>
        <small>${t?`概念匹配 ${t.mapped}/${data.items.length} · 指数核验 ${t.indexed}/${groups.length} · 涨停原因 ${t.days}/5 日`:'等待概念快照'}</small></div>
        ${primary.length?`<div class="theme-cards">${primary.map((v,i)=>`<button data-theme="${esc(v.id)}" aria-pressed="${v===g}">
            <div class="spread"><b>${i+1}　${esc(v.name)}</b><strong>${v.score}<small> 分</small></strong></div>
            <div>${esc(v.cycle.stage)} · ${v.active} 只触发 · ${v.boards} 只连板</div>
            <small>龙头候选　${v.leaders.map(code=>esc(byCode.get(code)?.name)).join(' / ')}</small></button>`).join('')}</div>`:
            note(t?.coverage?'暂未形成符合条件的主线，可在概念列表逐个观察。':'概念、榜单或涨停原因覆盖不足，暂不判断主线。')}
        ${groups.length?`<div class="theme-pick"><select aria-label="按概念查看股票" id="theme-select">
            <option value="all" ${!g?'selected':''}>全部股票 · ${data.items.length} 只</option>
            ${t.mapped<data.items.length?`<option value="none" ${g?.id==='none'?'selected':''}>未归类 · ${data.items.length-t.mapped} 只</option>`:''}
            ${groups.map(groupOption).join('')}
            </select><button class="link" data-theme="all">全部股票</button>
            ${t.mapped<data.items.length?`<button class="link" data-theme="none">未归类 (${data.items.length-t.mapped})</button>`:''}
            <small>一股可属多个概念 · 成组需至少两只</small></div>`:''}
        ${g?themeDetail(data,g,byCode,stale):''}
        ${cycleGuide(open)}
    </section>`
}

function themeDetail(data,g,byCode,stale){
    if(g.id==='none')return note('缺少可核验的概念归属，暂不参与板块判断。');
    const c=g.cycle, ice=c?.ice;
    const leaders=g.leaders.map(code=>{
        const x=byCode.get(code);
        if(!x)return '';
        return `<button class="btn" data-leader="${esc(code)}">${esc(x.name)} · ${x.boardDay===data.asof?x.boards+' 连板':x.run+' 连涨'} ${pct(x.change)} ↘</button>`
    }).join('');
    const projections=g.leaders.map(code=>{
        const s=g.scenarios?.[code];
        if(!s||stale)return '';
        return `<span>${esc(byCode.get(code).name)} <b>${num(s.zone[0])} – ${num(s.zone[1])} 元</b>（β ${num(s.beta)}，相关 ${num(s.correlation)}）</span>`
    }).join('');
    const intro=`<div class="spread"><h3>${esc(g.name)} <small>${esc(g.id)} · ${g.codes.length} 只样本</small></h3>
        <small>上涨占比 ${num(g.breadth,1)}%　今日触发 ${g.active} 只　涨停归因匹配 ${g.hits} 只</small></div>`;
    if(!c)return intro+note('概念指数缺少同日行情或可用历史不足，暂不计算阶段与冰点。');
    const mode=data.stale?'历史快照，等待更新':!data.final?'盘中，待收盘核验':ice?.status;
    const checks=['此前三日有冰点','指数转涨并收复上沿','组内过半上涨','龙头换手且守住支撑'];
    return intro+`<div class="cycle-overview">
        <div><div class="spread"><b>${esc(c.stage)} · 热度 ${c.heat}</b><small>五日 ${pct(c.gain)}</small></div>
            <p>${esc(c.why)}。</p><div class="cycle-days">${c.history.map(([d,s,v])=>`<span><small>${esc(d.slice(5))}</small><strong>${v}</strong>${esc(s)}</span>`).join('')}</div></div>
        <div class="ice-box"><div class="spread"><b>冰点观察区 · 指数点位</b><small>现值 ${num(c.close)}　${pct(c.move)}</small></div>
            ${ice?`<div class="ice-price">${num(ice.band[0])} – ${num(ice.band[1])} <small>${ice.invalid?'已失效':ice.distance>0?'距上沿还需回落 '+num(ice.distance)+'%':'已触及或跌破上沿'}</small></div>
            <small>${esc(ice.date.slice(5))} 十日最高收盘 ${num(ice.anchor)} · ${ice.samples} 个历史回撤样本 · 当前回撤 ${num(c.dd)}%</small>
            <div class="ice-status ${!stale&&ice.ready?'confirmed':''}">试错条件 · ${esc(mode)}</div>
            <div class="ice-checks">${checks.map((label,i)=>`<span class="${ice.checks[i]?'passed':''}">${ice.checks[i]?'✓':'○'} ${label}</span>`).join('')}</div>`:
            note('历史回撤分布过于集中，暂不估算。')}</div>
        </div><div class="theme-leaders"><b>组内龙头候选</b>${leaders||'<small>暂无符合条件的标的</small>'}</div>
        ${projections?`<div class="leader-scenarios"><b>若指数回落至观察区</b>${projections}<small>仅为联动估算，不是买入价。联动不足或数据不齐的个股不显示。</small></div>`:''}
        <small>同花顺概念指数与 F10 · 仅统计跟踪池内股票。区间是历史回撤情景，触及不等于见底。${g.codes.length<3?'不足三只，不作试错判断。':''}</small>`
}
