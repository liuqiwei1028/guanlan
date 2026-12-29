'use strict';
// Independent of the current route and any open editor. Queue simultaneous completions.
const aiNotices=[];
function aiCompleted(day,kind,message){
    aiNotices.push({day,kind,message});
    if($('#completedAI'))return;
    const box=document.createElement('dialog');
    box.id='completedAI';document.body.appendChild(box);
    const show=()=>{
        const item=aiNotices.shift();
        if(!item){box.remove();return}
        box.innerHTML=`<form method="dialog" class="modal-body"><h2>${esc(item.kind)}已生成</h2>
            <p>${esc(item.day)} · ${esc(item.message)}</p><button class="btn primary" autofocus>知道了</button></form>`;
        box.showModal()
    };
    box.onclose=show;show()
}

const personalPage=(()=>{
    let snapshot;
    const money=n=>n==null?'—':(n/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
    const gain=n=>`<strong class="${n>0?'red':n<0?'green':''}">${n>0?'+':''}${money(n)}</strong>`;
    const until=t=>t?new Date(t*1000+28800000).toISOString().slice(0,16).replace('T',' ')+' 到期':'长期有效';
    const stockLink=(code,name)=>btn(esc(name||fmtCode(code))+'<small>'+esc(fmtCode(code))+'</small>','stock',code,'plain me-symbol');
    function benefits(user){
        const gift=user.gift,days=gift?.days,vip=user.tier==='vip';
        const label=days<0?-days+' 个月':days+' 天';
        const eligible=gift?.eligible&&!gift.claimed&&days&&(!vip||user.vipUntil);
        const status=gift?.claimed?'新用户 VIP 礼包已领取':!gift?.eligible?'暂无可领取的礼包':
            !days?'新用户礼包暂未开放':!eligible?'已享长期 VIP':'新用户专享 · 免费 VIP '+label+(vip?'，有效期顺延':'，领取后生效');
        return `<section class="panel me-benefits"><div><small>当前权益</small>
          <h2>${vip?'VIP 会员':'普通会员'}</h2><small>${vip?until(user.vipUntil):esc(user.email)}</small></div>
          <div><h3>我的礼包</h3><span>${status}</span></div>
          ${eligible?btn('免费领取','meClaim',String(days),'btn primary'):''}</section>`
    }
    actions.meClaim=async(days,el)=>{
        if(!account||el.disabled)return;
        el.disabled=true;
        try{
            const info=await accountAPI('portfolio',{...identity(),op:'claim',days:Number(days)});
            Object.assign(account,info);
            toast('领取成功，VIP '+until(info.vipUntil));
            if(page==='personal')personalPage()
        }catch(e){toast(e.message);el.disabled=false;if(page==='personal')personalPage()}
    };
    function earnings(book){
        const last=book.series.at(-1);
        const sum=n=>{
            const rows=book.series.filter(([d])=>d.startsWith(book.today.slice(0,n)));
            return rows.some(([,v])=>v==null)?null:rows.reduce((s,[,v])=>s+v,0)
        };
        return `<section class="panel">${title('我的收益','chart-line',link('portfolio','查看日历与曲线'))}
            <div class="me-numbers">${[['今日',sum(10)],['本月',sum(7)],['本年',sum(4)],['累计',last?last[2]:0]].map(([label,v])=>
                `<div><small>${label}盈亏（元）</small>${gain(v)}</div>`).join('')}</div></section>`
    }
    function positions(book){
        return `<section class="panel">${title('我的持仓','layers',link('portfolio','管理持仓'))}
            <div class="me-list">${book.holdings.map(p=>`<div class="me-row">${stockLink(p.code,book.names[p.code])}
            <span>${p.qty} 股<small>现价 ${money(p.price)}</small></span><div>${gain(p.profit)}<small>持仓盈亏</small></div></div>`).join('')||empty('当前没有持仓')}</div></section>`
    }
    function side(rows,sell){
        const levels=new Map();
        let qty=0,value=0;
        for(const t of rows){
            qty+=t.qty;value+=t.price*t.qty;
            levels.set(t.price,(levels.get(t.price)||0)+t.qty)
        }
        return `<div><b class="${sell?'green':'red'}">${sell?'卖出':'买入'} · ${qty} 股</b>
            ${qty?`<small>均价 ${(value/qty/100).toFixed(3)} · 共 ${money(value)} 元</small>
            ${[...levels].map(([price,n])=>`<div class="me-level"><span>${money(price)} 元</span><span>${n} 股</span></div>`).join('')}`:'<small>暂无成交</small>'}</div>`
    }
    function trades(book){
        const grouped=new Map(),open=new Map(book.holdings.map(p=>[p.code,p]));
        for(const t of [...book.trades].reverse()){
            if(!grouped.has(t.code))grouped.set(t.code,{buy:[],sell:[],net:0});
            const row=grouped.get(t.code);
            row[t.side].push(t);row.net+=t.cash
        }
        return `<section class="panel">${title('历史交易','clipboard-list',link('portfolio','交易流水'))}
            <small>按股票汇总全部成交，同价合并。累计盈亏含费用和未卖出部分的最新市值。缺少行情时显示 —。</small>
            <div class="me-ledger">${[...grouped].map(([code,row])=>{
                const p=open.get(code),total=p&&p.price==null?null:row.net+(p?p.qty*p.price:0);
                return `<article><div class="me-row">${stockLink(code,book.names[code])}
                    <div><small>${p?'持有 '+p.qty+' 股':'已清仓'} · 累计盈亏</small>${gain(total)}</div></div>
                    <div class="me-sides">${side(row.buy,false)}${side(row.sell,true)}</div></article>`
            }).join('')||empty('暂无交易流水')}</div></section>`
    }
    function dates(days,act,label){
        return days.map(d=>btn(`<span>${esc(d)}</span><small>${label}</small>${icon('chevron-right',15)}`,act,d,'plain me-day')).join('')
    }
    function journals(book){
        const reviews=book.reviews||{};
        const others=Object.keys(book.notes).filter(d=>!reviews[d]).sort().reverse();
        const days=Object.keys(reviews).sort().reverse();
        return `<section class="panel">${title('历史 AI 回看','sparkles')}
          <div class="me-list">${dates(days,'meJournal','总结与计划')||'<small>暂无单独归档的 AI 回看</small>'}
          ${others.length?`<details><summary>其他笔记与旧版回看（${others.length}）</summary>${dates(others,'meJournal','交易笔记')}</details>`:''}</div></section>`
    }
    actions.meJournal=d=>{
        const review=snapshot.reviews?.[d],entry=review||snapshot.notes[d];
        modal(esc(d)+(review?' · AI 回看':' · 交易笔记'),`<article class="me-note"><h3>操作总结</h3><p>${esc(entry.summary)}</p>
        <h3>明日交易计划</h3><p>${esc(entry.plan)}</p></article>`)
    };
    actions.meReport=async date=>{
        modal(esc(date)+' · AI 深度报告',loading());
        const body=$('.modal-body',dialog),cached=storedReports().get(date)?.data;
        try{
            let report;
            try{report=(await accountAPI('reports',{...identity(),date})).report}
            catch(e){if(!cached)throw e}
            if(!body.isConnected)return;
            const item=report&&cached?.previous!==report.updated?report:cached;
            body.innerHTML=item?formatReport(item.content):empty('未找到该报告')
        }catch(e){body.innerHTML=empty(e.message)}
    };
    async function personalPage(){
        if(!account){
            main.innerHTML=`<section class="panel"><div class="empty">登录后查看个人数据与礼包 ${btn('登录 / 注册','account','','btn primary')}</div></section>`;return
        }
        const user=account,el=pageLoad('正在同步个人数据');
        const [ledger,cloud]=await Promise.allSettled([accountAPI('portfolio',{...identity(),op:'read'}),
            accountAPI('reports',{...identity(),date:cnDate().slice(0,10)})]);
        if(page!=='personal'||!el.isConnected||user!==account)return;
        const book=snapshot=ledger.value;
        const days=[...new Set([...(cloud.value?.dates||[]),...storedReports().keys()])].sort().reverse();
        main.innerHTML=benefits(user)+(book?earnings(book):retry(ledger.reason.message))+
            `<div class="two"><section class="panel">${title('我的自选','star',link('micro','微观分析'))}
            <div class="me-list me-pool">${favorites.map(x=>stockLink(x.code,x.name)).join('')||empty('暂无自选股票')}</div></section>
            ${book?positions(book):''}</div>
            <div class="two"><section class="panel">${title('历史复盘报告','clipboard-list',link('review','收盘复盘'))}
            <div class="me-list">${cloud.reason?note('云端报告暂时无法加载，刷新后重试'):''}${dates(days,'meReport','AI 深度报告')||(!cloud.reason?empty('暂无 AI 报告'):'')}</div></section>
            ${book?journals(book):''}</div>`+(book?trades(book):'')
    }
    return personalPage
})();
