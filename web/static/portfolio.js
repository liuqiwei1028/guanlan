'use strict';
const portfolioPage=(()=>{
    let book,day='',unit='day',view='calendar',seq=0,timer,offset=0,anchor='';
    const money=v=>v==null?'—':(v/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
    const amount=v=>`<b class="${v>0?'red':v<0?'green':''}">${v>0?'+':''}${money(v)}</b>`;
    const cost=p=>p?.qty?(p.basis/p.qty/100).toFixed(3):'—';
    const sum=values=>values.some(v=>v==null)?null:values.reduce((s,v)=>s+v,0);
    const call=(op,data={})=>accountAPI('portfolio',{...identity(),revision:book?.revision,op,...data});
    const feeText=f=>`佣金 ${money(f.commission)} · 印花税 ${money(f.tax)} · 过户费 ${money(f.transfer)}`+
        (f.handling||f.supervision?` · 经手费 ${money(f.handling)} · 证管费 ${money(f.supervision)}`:'');
    const asDate=d=>`<input aria-label="复盘日期" id="pf-date" type="date" min="${book.start}" max="${book.today}" value="${d}">`;
    const instructions=`<details class="pf-help"><summary>费用与盈亏口径</summary>
        <p>沪深普通 A 股，每笔成交单独计费并四舍五入到分。全佣已含经手费、证管费。净佣另计经手费 0.00341%、证管费 0.002%。过户费双向 0.001%，卖出印花税 0.05%。请按交割单核对最低佣金及实际费用。</p>
        <p>摊薄成本 = 本轮净投入 ÷ 剩余股数，可能为负，清仓后重新起算。累计盈亏 = 现有市值 + 全部卖出净收入 − 全部买入总支出。日盈亏按累计值较上个交易日的变化计算，月、年按日汇总。</p>
        <p>采用腾讯不复权行情，可能延迟。缺价时暂停相关统计，历史补录按收盘价回算。未自动处理分红送转、配股和其他公司行动。仅用于个人记账，不下单。</p></details>`;

    const percent=(value,base)=>value==null||!base?'—':num(value/base*100)+'%';
    let reviewing='';
    function summary(){
        const last=book.series.at(-1), positions=book.holdings;
        const value=sum(positions.map(p=>p.price==null?null:p.price*p.qty));
        const capital=book.capital?.amount;
        const totalFees=sum(book.trades.map(t=>sum(Object.values(t.fees))));
        return `<section class="panel pf-top">
        <div class="pf-bar"><div><h2>持仓概览</h2><small>沪深 A 股 · 人民币 · ${last?last[0]:'暂无成交'}</small></div>
        <div class="pf-buttons">${btn('成本测算','pfTrial')}${btn('＋ 记交易','pfTrade','','btn primary')}</div></div>
        <div class="pf-exposure"><div class="pf-bar"><div>总仓位（总资产） <b>${capital?money(capital)+' 元':'尚未设置'}</b>
        ${btn(capital?'调整':'录入总仓位','pfCapital','','link')}</div>
        <span>股票持仓占比　<strong>${percent(value,capital)}</strong></span></div>
        ${capital?`<div class="pf-meter"><i style="width:${Math.min(100,100*value/capital)}%"></i></div>
        <small>资产基准日 ${book.capital.date} · ${value==null?'缺少市价，暂不计算占比':value>capital?'持仓市值超过总资产，请核对基准金额':'未占用额度 '+money(capital-value)+' 元'}</small>`:'<small>填写包含股票市值和现金的账户总资产，即可查看持仓占比。</small>'}</div>
        <div class="pf-metrics">${[['持仓市值',money(value)],[last&&last[0]!==book.today?'最近交易日盈亏':'当日盈亏',amount(last?last[1]:0)],['累计盈亏',amount(last?last[2]:0)],['累计费用',money(totalFees)]].map(([k,v])=>`<div><small>${k}</small><strong>${v}</strong></div>`).join('')}</div>
        ${last&&last[2]==null?note('有持仓缺少当日价格，等待行情同步。'):''}${instructions}</section>
        <section class="panel"><div class="pf-bar"><h2>当前持仓 · ${positions.length}</h2><small>交易时段约每分钟更新</small></div>
        ${positions.length?positions.map(p=>`<div class="pf-stock">
        <div><b>${esc(book.names[p.code])}</b><small>${fmtCode(p.code)}</small></div>
        <div><small>持有股数</small>${p.qty}</div>
        <div><small>摊薄成本</small>${cost(p)}</div>
        <div><small>最新价</small>${money(p.price)}</div>
        <div><small>占总仓位</small>${percent(p.price==null?null:p.price*p.qty,capital)}</div>
        <div><small>持仓盈亏</small>${amount(p.profit)}</div>
        <div class="pf-buttons">${btn('买卖','pfTrade',p.code,'link')}${btn('测算','pfTrial',p.code,'link')}</div>
        <small>${p.price?'行情 '+p.asof:'暂无当日行情'}</small></div>`).join(''):empty(book.trades.length?'当前已清仓，历史盈亏仍保留':'点击「记交易」录入第一笔买入')}</section>`
    }
    function periods(){
        const grouped=new Map(),len={day:10,month:7,year:4}[unit];
        for(const [date,gain] of book.series){
            const key=date.slice(0,len);
            if(!grouped.has(key))grouped.set(key,[]);
            grouped.get(key).push(gain)
        }
        return new Map([...grouped].map(([key,list])=>[key,sum(list)]))
    }
    function calendar(values){
        const y=Number(anchor.slice(0,4)),m=Number(anchor.slice(5,7)),daily=unit==='day',monthly=unit==='month';
        const start=2023+12*Math.floor((y-2023)/12);
        const keys=Array.from({length:daily?new Date(y,m,0).getDate():12},(_,i)=>
            daily?anchor.slice(0,7)+'-'+String(i+1).padStart(2,'0'):monthly?y+'-'+String(i+1).padStart(2,'0'):String(start+i));
        const first=daily?(new Date(y,m-1,1).getDay()+6)%7:0;
        const title=daily?anchor.slice(0,7):monthly?y+' 年':start+' – '+(start+11);
        const shown=keys.filter(k=>values.has(k)).map(k=>values.get(k));
        return `<div class="pf-bar pf-period">
        <div class="pf-buttons">${btn('‹','pfStep','-1','btn',keys[0]<=book.start.slice(0,keys[0].length)?'disabled':'')}<b>${title}</b>${btn('›','pfStep','1','btn',keys.at(-1)>=book.today.slice(0,keys[0].length)?'disabled':'')}</div>
        <span>合计 ${shown.length?amount(sum(shown)):'—'}</span></div>
        <div class="pf-grid ${daily?'pf-week':''}">${daily?[...'一二三四五六日'].map(v=>`<small>${v}</small>`).join('')+'<span></span>'.repeat(first):''}
        ${keys.map((k,i)=>{
            const v=values.get(k),label=daily?i+1:monthly?i+1+'月':k;
            const text=Math.abs(v)>=1000000?(v/1000000).toFixed(1)+'万':money(v);
            return `<button data-act="pfPick" data-val="${k}" class="${v>0?'gain':v<0?'loss':''} ${k===day?'picked':''}" ${k>book.today.slice(0,k.length)||k<book.start.slice(0,k.length)?'disabled':''}>
                <span>${label}${book.notes[k]?' •':''}</span><b>${v===undefined?'':text}</b></button>`
        }).join('')}</div><small>${daily?'选择日期查看分时和笔记，圆点表示有笔记。':'点选有记录的时段可下钻。'} 红盈绿亏，缺价显示 —。</small>`
    }

    function chart(entries,label){
        if(!entries.some(([,v])=>v!=null))return empty('暂无'+label+'数据');
        return `<div class="pf-chart"><div class="pf-bar"><small>${label}（元）</small><output></output></div><canvas height="210" aria-label="${label}"></canvas></div>`
    }
    function plot(root,entries,minute=false){
        const canvas=$(root+' canvas');
        if(!canvas)return;
        const output=$(root+' output'),ctx=canvas.getContext('2d');
        const w=canvas.clientWidth,h=210,scale=window.devicePixelRatio||1;
        canvas.width=w*scale;canvas.height=h*scale;ctx.scale(scale,scale);
        const data=entries.map(x=>x[1]).filter(v=>v!=null);
        let lo=Math.min(...data),hi=Math.max(...data);
        if(minute){
            const pad=Math.max(1,Math.round((hi-lo)*.08));
            lo-=pad;hi+=pad;
            if(lo>0&&lo<pad*2)lo=0;
            if(hi<0&&-hi<pad*2)hi=0
        }else{
            lo=Math.min(0,lo);hi=Math.max(0,hi)||(!lo?100:0)
        }
        const left=Math.min(93,Math.max(money(hi).length,money(lo).length)*6.5+6);
        const x=i=>entries.length===1?(w+left)/2:left+(w-left-8)*i/(entries.length-1);
        const y=v=>12+169*(hi-v)/(hi-lo);
        const points=entries.map(([,v],i)=>v==null?-1:i).filter(i=>i>=0),last=points.at(-1);
        const estimated=new Set(book.estimated||[]);
        const levels=new Set([hi,lo]);
        if(lo<=0&&hi>=0)levels.add(0);
        if(minute){
            for(let i=1;i<4;i++){
                const value=Math.round(lo+(hi-lo)*i/4);
                if([...levels].every(v=>Math.abs(y(v)-y(value))>20))levels.add(value)
            }
        }
        function draw(index){
            ctx.clearRect(0,0,w,h);ctx.font='11px Arial';ctx.fillStyle='#697b95';
            for(const v of levels){
                if(minute||!v||Math.abs(y(v)-y(0))>=15)ctx.fillText(money(v),0,y(v)+4,left-3);
                ctx.fillStyle=v?'#eaf0f7':'#bbc9dc';ctx.fillRect(left,y(v),w-left,1);ctx.fillStyle='#697b95'
            }
            ctx.fillText(entries[0][0],left,203);
            if(entries.length>1)ctx.fillText(entries.at(-1)[0],w-ctx.measureText(entries.at(-1)[0]).width-4,203);
            ctx.lineWidth=2;ctx.lineJoin='round';ctx.lineCap='round';ctx.strokeStyle='#2763ef';
            if(minute){
                const steps=w-left>380?4:2;
                for(let n=1;n<steps;n++){
                    const i=Math.round((entries.length-1)*n/steps);
                    if(x(i)-left<62||w-x(i)<65)continue;
                    const label=entries[i][0];
                    ctx.fillText(label,x(i)-ctx.measureText(label).width/2,203);
                    ctx.fillStyle='#eff3fa';ctx.fillRect(x(i),12,1,169);ctx.fillStyle='#697b95'
                }
                ctx.beginPath();
                points.forEach(i=>ctx.lineTo(x(i),y(entries[i][1])));
                ctx.stroke();
                const wash=ctx.createLinearGradient(0,12,0,182);
                wash.addColorStop(0,'#3378ff30');wash.addColorStop(1,'#3378ff03');
                ctx.lineTo(x(last),182);ctx.lineTo(x(points[0]),182);ctx.closePath();
                ctx.fillStyle=wash;ctx.fill()
            }else{
                ctx.fillStyle=ctx.strokeStyle;
                points.forEach(i=>{
                    const v=entries[i][1],prev=entries[i-1];
                    if(prev&&prev[1]!=null){
                        ctx.beginPath();ctx.moveTo(x(i-1),y(prev[1]));ctx.lineTo(x(i),y(v));ctx.stroke()
                    }
                    ctx.beginPath();ctx.arc(x(i),y(v),entries.length<60?2:1,0,Math.PI*2);ctx.fill()
                })
            }
            const [date,v]=entries[index];
            output.innerHTML=date+(estimated.has(date)?' 估算':'')+'　'+amount(v);
            if(!minute||index!==last){
                ctx.fillStyle='#2763ef44';ctx.fillRect(x(index),8,1,176)
            }
            if(v!=null){
                ctx.beginPath();ctx.arc(x(index),y(v),4.5,0,Math.PI*2);
                ctx.fillStyle='#2763ef';ctx.fill();ctx.strokeStyle='white';ctx.stroke()
            }
        }
        canvas.onpointerdown=canvas.onpointermove=e=>{
            const p=(e.clientX-canvas.getBoundingClientRect().left-left)/(w-left-8);
            draw(Math.max(0,Math.min(entries.length-1,Math.round(p*(entries.length-1)))))
        };
        canvas.onpointerleave=e=>{if(e?.pointerType==='mouse')draw(last)};
        draw(last)
    }
    function stats(){
        const values=periods();
        return `<section class="panel" id="pf-stats"><div class="pf-bar"><h2>盈亏统计</h2>
        ${tabs([['day','日'],['month','月'],['year','年']],unit,'pfUnit')}
        ${tabs([['calendar','日历'],['curve','曲线']],view,'pfView')}</div>
        ${view==='calendar'?calendar(values):chart([...values],{day:'每日盈亏',month:'每月盈亏',year:'每年盈亏'}[unit])}</section>`
    }
    function journal(){
        const entry=book.notes[day]||{},gain=book.series.find(r=>r[0]===day);
        const dates=Object.keys(book.notes).sort().reverse();
        return `<section class="panel pf-journal"><div class="pf-bar"><h2>交易日回看</h2>${asDate(day)}</div>
        <div class="pf-bar"><span>当日盈亏　${amount(gain?.[1])}</span><span>累计　${amount(gain?.[2])}</span></div>
        <div id="pf-intra">${book.ticks.length?chart(book.ticks,'盘中盈亏'):empty('暂无可回放的持仓分时行情')}</div>
        ${book.ticks.length?`<small>按持仓股分时价格、成交时间和费用逐分钟回算，午休时段已合并。${book.estimated?.length?'其中 '+book.estimated.length+' 分钟缺价，按当时最近的行情或成交价估算。':''}</small>`:''}
        <div class="pf-bar pf-writing"><h3>复盘与计划</h3><div class="pf-buttons">
        ${btn(icon('sparkles',15)+(reviewing?'回看中…':'AI 回看'),'pfReview','','btn primary',reviewing?'disabled':'')}
        ${btn(entry.summary||entry.plan?'编辑笔记':'写笔记','pfNote','','btn')}</div></div>
        <small>回看基准　${book.selectedCapital?.amount?money(book.selectedCapital.amount)+' 元 · '+book.selectedCapital.date:'未设置总仓位，无法判断整体仓位'}</small>
        <small>点击 AI 回看会把所选日的交易、总资产、持仓和价格发送给已配置的模型，可能计费。生成后自动保存，建议仅供参考。</small>
        ${dates.length?`<select aria-label="历史笔记" id="pf-history"><option value="">历史笔记（${dates.length}）</option>${dates.map(d=>`<option>${d}</option>`).join('')}</select>`:''}
        <small>操作总结</small><p>${esc(entry.summary||'还没有写总结')}</p><small>明日交易计划</small><p>${esc(entry.plan||'还没有写计划')}</p></section>`
    }
    function ledger(){
        const list=book.trades.slice().reverse();
        return `<section class="panel"><div class="pf-bar"><h2>交易流水 · ${list.length}</h2>${list.length>10?`<div class="pf-buttons">${btn('上一页','pfMove','-10','btn',offset?'':'disabled')}${btn('下一页','pfMove','10','btn',offset+10<list.length?'':'disabled')}</div>`:''}</div>
        ${list.slice(offset,offset+10).map(t=>`<div class="pf-row"><div class="pf-bar">
        <b>${esc(book.names[t.code])} <small>${t.code.slice(2)}</small></b>
        <span class="${t.side==='buy'?'red':'green'}">${t.side==='buy'?'买入':'卖出'} ${t.qty} 股 × ${money(t.price)}</span>
        <span>净额 ${money(t.cash)}</span>${btn('撤销','pfUndo',t.id,'link')}</div>
        <small>${t.day} ${t.minute}　${feeText(t.fees)}</small></div>`).join('')||empty('尚无交易记录')}</section>`
    }

    function charts(){
        if(!book||page!=='portfolio')return;
        if(view==='curve')plot('#pf-stats',[...periods()]);
        plot('#pf-intra',book.ticks,true)
    }
    function renderBook(){
        main.innerHTML=summary()+`<div class="pf-columns">${stats()}${journal()}</div>`+ledger();
        $('#pf-date').onchange=e=>pick(e.target.value);
        if($('#pf-history'))$('#pf-history').onchange=e=>pick(e.target.value);
        charts()
    }
    async function refresh(silent=false){
        clearTimeout(timer);
        const token=++seq;
        if(!account){
            main.innerHTML=`<section class="panel"><div class="empty">登录后可同步持仓与交易笔记 ${btn('登录','account','','btn primary')}</div></section>`;
            return
        }
        if(!silent)main.innerHTML=loading('正在同步持仓');
        try{
            const res=await call('read',{day:day===book?.today&&cnDate().slice(0,10)!==day?'':day});
            if(token!==seq||page!=='portfolio')return;
            if(dialog.open&&silent){day=book.day;return}
            book=res;day=res.day;anchor=anchor||day;
            if(offset>=book.trades.length)offset=0;
            renderBook()
        }catch(e){
            if(token!==seq)return;
            if(e.detail?.expired){book=null;dialog.close();main.innerHTML=retry(e.message);location.reload()}
            else if(!silent)main.innerHTML=retry(e.message);
            else {day=book.day;renderBook();toast('持仓同步失败，仍显示上次记录')}
        }finally{
            if(token===seq&&page==='portfolio')timer=setTimeout(poll,30000)
        }
    }
    function poll(){
        if(page!=='portfolio')return;
        if(document.hidden||dialog.open||main.contains(document.activeElement)&&document.activeElement.matches('input,select'))timer=setTimeout(poll,5000);
        else refresh(true)
    }
    function pick(date){
        if(!date||date<book.start||date>book.today){renderBook();return}
        day=anchor=date;
        refresh(true)
    }
    function form(title,fields,submit,handler){
        const revision=book.revision;
        modal(title,`<form id="pf-form">${fields}<div role="alert"></div><button type="submit" class="btn primary">${submit}</button></form>`,'pf-modal');
        const el=$('#pf-form'),button=$('[type=submit]',el);
        el.onsubmit=async e=>{
            e.preventDefault();button.disabled=true;
            const error=$('[role=alert]',el);
            error.textContent='';
            try{
                const payload=handler(Object.fromEntries(new FormData(el)));
                const result=await call(payload.op,{...payload,revision});
                if(!el.isConnected||!dialog.open)return;
                if(payload.op==='preview'){
                    const {trade:t,before,after}=result;
                    $('#pf-result').innerHTML=`<b>${before.qty||0} → ${after.qty} 股</b>
                    <p>摊薄成本　${cost(before)} → ${after.qty?cost(after):'清仓'}</p>
                    ${!after.qty?`<p>本轮清仓盈亏　${amount(after.realized-(before.realized||0))}</p>`:''}
                    <p>资金净额　${money(t.cash)} 元</p><small>${feeText(t.fees)}</small>`;
                    return
                }
                dialog.close();offset=0;toast('已保存');
                if(payload.day)day=anchor=payload.day;
                await refresh();
                if(payload.op==='trade')setTimeout(()=>{if(page==='portfolio'&&!dialog.open)refresh(true)},3500)
            }catch(err){error.textContent=err.message}
            finally{button.disabled=false}
        };
        el.oninput=()=>{if($('#pf-result'))$('#pf-result').replaceChildren()}
    }
    function trade(trial,code){
        const {rate,minimum,mode}=book.settings,tm=cnDate().slice(11,16);
        const minute=tm<'09:25'||tm>'15:00'?'15:00':tm>'11:30'&&tm<'13:00'?'11:30':tm;
        form(trial?'成本测算':'记录交易',`<p class="muted">${trial?'按当前持仓模拟，不受当日可卖限制，不写入账本。':'仅记账。请按实际成交录入，卖出遵循 T+1。'}</p>
        <div class="pf-fields">
        <label>沪深 A 股代码<input name="code" required inputmode="numeric" pattern="[0-9]{6}" maxlength="6" placeholder="六位代码" value="${code.slice(2)}"></label>
        <label>方向<select name="side"><option value="buy">买入 / 补仓</option><option value="sell">卖出</option></select></label>
        <label>数量（股）<input name="qty" inputmode="numeric" required pattern="[1-9][0-9]{0,7}"></label>
        <label>价格（元）<input name="price" inputmode="decimal" required></label>
        ${trial?'':`<label>成交日期<input name="day" type="date" min="${book.start}" max="${book.today}" value="${book.today}" required></label>
        <label>北京时间<input name="minute" type="time" value="${minute}" required></label>`}
        <label>佣金（万分之）<input name="rate" inputmode="decimal" value="${rate}" required></label>
        <label>最低佣金（元）<input name="minimum" inputmode="decimal" value="${minimum}" required></label>
        <label>佣金口径<select name="mode"><option value="all">全佣（含规费）</option><option value="net" ${mode==='net'?'selected':''}>净佣（另加规费）</option></select></label></div>
        ${instructions}<div id="pf-result" aria-live="polite"></div>`,trial?'开始测算':'保存交易',d=>({...d,op:trial?'preview':'trade'}))
    }
    async function aiReview(){
        if(reviewing||!book||day!==book.day)return;
        const selected=book.day,revision=book.revision,user=account;
        if(user.aiAllowed===false){toast('当前账号暂无 AI 复盘权限');return}
        if(book.notes[selected]&&!confirm('已有 '+selected+' 的交易笔记。生成成功后会替换操作总结和明日交易计划，是否继续？'))return;
        reviewing=selected;renderBook();
        try{
            const cfg=await api(aiPath());
            if(user!==account)return;
            if(!cfg.ready){toast('请先填写模型接口和密钥');if(page==='portfolio')await actions.settings();return}
            await api('report',{kind:'portfolio',ai:true,date:selected,revision,uid:user.uid});
            if(user===account){
                aiCompleted(selected,'AI 回看','操作总结与明日交易计划已保存。');
                if(page==='personal')personalPage()
            }
        }catch(e){toast(e.message)}
        finally{
            reviewing='';
            if(page==='portfolio'&&book&&user===account){
                if(!dialog.open)await refresh(true);
                else renderBook()
            }
        }
    }
    Object.assign(actions,{
        pfReview:aiReview,
        pfCapital:()=>{
            form('录入总仓位',`<label>账户总资产（元）<input name="amount" required inputmode="decimal" placeholder="股票市值与现金合计" value="${book.selectedCapital?.amount?(book.selectedCapital.amount/100).toFixed(2):''}"></label>
            <label>生效日期<input name="day" type="date" required min="${book.start}" max="${book.today}" value="${book.day}"></label>
            <p class="muted">持仓占比 = 股票市值 ÷ 总资产。金额从所选日期沿用至下次调整，同日重复录入会覆盖。总资产按手填值固定，调整不会改变交易和盈亏。</p>`,
            '保存总仓位',data=>({...data,op:'capital'}))
        },
        pfTrial:code=>trade(true,code),pfTrade:code=>trade(false,code),
        pfUnit:key=>{unit=key;anchor=day;renderBook()},
        pfView:key=>{view=key;renderBook()},
        pfPick:key=>{
            if(unit==='day'){pick(key);return}
            anchor=key+(unit==='year'?'-01-01':'-01');
            unit=unit==='year'?'month':'day';renderBook()
        },
        pfStep:key=>{
            const d=new Date(anchor.slice(0,7)+'-01T00:00:00Z');
            d.setUTCMonth(d.getUTCMonth()+Number(key)*{day:1,month:12,year:144}[unit]);
            anchor=d.toISOString().slice(0,10);renderBook()
        },
        pfMove:key=>{offset+=Number(key);renderBook()},
        pfUndo:id=>{
            const t=book.trades.find(t=>t.id===id);
            form('撤销交易',`<p>确认删除 ${t.day} ${t.minute} 的${esc(book.names[t.code])}${t.side==='buy'?'买入':'卖出'} ${t.qty} 股记录？将重新计算后续盈亏。</p>`,'确认撤销',()=>({op:'remove',id}))
        },
        pfNote:()=>{
            const d=book.day,n=book.notes[d]||{};
            form(d+' · 交易笔记',`<label>操作总结<textarea maxlength="4000" name="summary" rows="5">${esc(n.summary)}</textarea></label>
            <label>明日交易计划<textarea maxlength="4000" name="plan" rows="5">${esc(n.plan)}</textarea></label>`,'保存笔记',data=>({...data,day:d,op:'note'}))
        }
    });
    window.addEventListener('resize',charts);
    window.addEventListener('guanlan:navigate',()=>{
        clearTimeout(timer);seq++;book=null;day=anchor='';offset=0
    });
    return ()=>refresh()
})();
