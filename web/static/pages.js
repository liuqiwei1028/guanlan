'use strict';
let macroTab='美联储',assetPeriod='3m',weekId='buffett',fundId='000300',funds,weeksData;
let stock=storage.get('stock','sz300750'),microPeriod='day',ind='macd',microData;
let seconds=String(storage.get('seconds','60')),threshold=Number(storage.get('threshold',0.35)),paused=false,alerts=storage.get('alerts',[]),watchBusy=false,lastSeen={};
let currentReview,reviewDate='',reportBusy=false;
const end=a=>a?.[a.length-1];
const source=(s,date)=>`<small class="asof">${esc(s)}${date?'　截至 '+esc(date):''}</small>`;
const metric=(label,v,cls='',suffix='')=>`<div class="metric"><span>${esc(label)}</span><strong class="${cls}">${esc(v)}<small>${esc(suffix)}</small></strong></div>`;
const heading=(str,extra='')=>`<div class="spread"><div class="toolbar"><h3>${str}</h3></div><div class="toolbar">${extra}</div></div>`;
const dataTable=(labels,rows)=>`<div class="table-wrap"><table><thead><tr>${labels.map(l=>'<th>'+esc(l)+'</th>').join('')}</tr></thead><tbody>${rows.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`;
function download(text,filename){
    if(window.Guanlan){Guanlan.saveFile(filename,'\ufeff'+text);return}
    const url=URL.createObjectURL(new Blob(['\ufeff'+text],{type:'text/plain;charset=utf-8'}));
    const el=document.createElement('a');el.href=url;el.download=filename;el.click();setTimeout(()=>URL.revokeObjectURL(url),2000)
}
function pageLoad(str){
    main.innerHTML=`<section class="panel">${loading(str)}</section>`;return main.firstChild
}
function macroPage(){
    main.innerHTML=heading('全球资产 · 美元计价',tabs([['1m','近1月'],['3m','近3月'],['1y','近1年'],['3y','近3年'],['5y','近5年']],assetPeriod,'assetPeriod'),false)+
    `<div class="two">${['gold','btc'].map(c=>`<section class="panel" id="a-${c}"><div class="aquote"></div><div class="plot short">${loading()}</div><small></small></section>`).join('')}</div>
    <section class="panel"><div id="macroTabs"></div><div id="econ">${loading('正在同步政策与经济数据')}</div></section>`;
    assets();assetPlots();macroList();
    const el=$('#econ');
    api('macro').then(r=>{if(el.isConnected){macroNews=r.items;macroList(r)}}).catch(e=>el.innerHTML=retry(e.message))
}
function assets(){
    for(const c of ['gold','btc']){
        const el=$('#a-'+c+' .aquote'), q=quotes.find(x=>x.code===c);
        if(el)el.innerHTML=title(c==='btc'?'比特币 BTC':'COMEX 黄金期货',c==='btc'?'bitcoin':'coins',`<span class="${tone(q?.pct)}"><b>${num(q?.price)}</b>　${pct(q?.pct)}</span>`)+`<small>${esc(q?.source)}　${esc(q?.time)}</small>`
    }
}
async function assetPlots(){
    for(const c of ['gold','btc']){
        const el=$('#a-'+c+' .plot');let count=assetPeriod;
        api('history?code='+c).then(r=>{
            if(!el.isConnected||count!==assetPeriod)return;
            const last=end(r.bars),cutoff=last?priorDate(last.time,count):'';
            const bars=r.bars.filter(x=>x.time>=cutoff),first=bars[0];
            plot(el,bars,{lines:[['close','收盘',c==='gold'?'#e69b20':blue]],calendar:true});
            if(last)el.nextElementSibling.textContent=first.time+' 至 '+last.time+'　区间变化 '+pct((last.close/first.close-1)*100)
        }).catch(e=>el.innerHTML=retry(e.message))
    }
}
function macroList(r){
    const cats=['美联储','美国经济','全球央行','国内政策'];
    $('#macroTabs').innerHTML=tabs(cats.map(k=>[k,k]),macroTab,'macroTab','tabbar');
    if(!macroNews.length&&!r)return;
    const rows=macroNews.filter(a=>a.category===macroTab);
    $('#econ').innerHTML=(rows.map(a=>btn(`<span class="eDate">${esc(a.time.slice(0,10))}</span><div><b>${esc(a.title)}</b><small>${esc(a.source)}${a.report?' · '+esc(a.report):''}</small></div>${icon('chevron-right',17)}`,'article',a.id,'econ-row','data-type="macro"')).join('')||empty('暂无相关数据'))+(r?errors(r):'')
}
async function weeklyPage(){
    let el=pageLoad('正在更新周频指标');
    try{let data=await api('weekly');if(!el.isConnected)return;weeksData=data;weeklyView()}catch(e){el.innerHTML=retry(e.message)}
}

async function microPage(){
    if(layout!=='1')return multiPage();
    main.innerHTML=microToolbar()+`<div class="toolbar stock-picks">${[...stockChoices.slice(7),...usStocks.slice(0,3)].map(([c,n])=>btn(isUSCode(c)?'美股 · '+usTicker(c):n,'stock',c,'btn'+(stock===c?' tint':''))).join('')}</div><div id="analysis" class="stack"></div>`;
    const el=$('#analysis');
    const periodsBar=tabs(periods.slice(0,3),microPeriod,'microPeriod');
    const failed=msg=>{el.innerHTML=periodsBar+retry(msg||'暂无该周期行情')};
    el.innerHTML=periodsBar+loading(microPeriod==='minute'?'读取分时行情':'正在计算技术指标');
    try{
        const d=await api('history?period='+microPeriod+'&code='+stock);
        if(!el.isConnected)return;
        if(!d.bars?.length)return failed(d.error);
        storage.set(account?account.uid+':stock':'stock',stock);microData=d;
        const us=isUSCode(stock);
        const stockTitle=us?esc(usTicker(stock))+' <small>美股 · 美元</small>':esc(d.name)+' <small>'+esc(fmtCode(d.code))+'</small>';
        const usLabel=us?source(d.name+' · 美东时间 · 常规交易时段，行情可能延迟'):'';

        if(microPeriod==='minute'){
            el.innerHTML=`<section class="panel">${title(stockTitle+favoriteButton(stock,d.name,true),'chart-line',periodsBar)}
                ${usLabel}<div id="intraday"></div>${note('均价按分钟价格和成交量加权。行情可能延迟，请核对数据时间。')}</section>
                ${us?'':'<section class="panel">'+title('秒级量价监测','radio','<small>60 秒窗口</small>')+'<div id="stockWatch">'+loading()+'</div></section>'}`;
            minuteChart($('#intraday'),d);pollWatch();return
        }
        const a=d.analysis,week=d.week;
        el.innerHTML=`<section class="panel">${title(stockTitle+favoriteButton(stock,d.name,true),'chart-candlestick',periodsBar)}
        ${usLabel}<div class="row statsrow">${metric('收盘 / 最新',num(a.close),tone(a.pct))}${metric('涨跌幅',pct(a.pct),tone(a.pct))}${metric('支撑位',num(a.support))}${metric('阻力位',num(a.resistance))}${metric('周线趋势',week.trend)}</div>
        <div class="spread"><div class="legends">${legend(maLines(a))}</div>${flowControl()}</div><div id="stockPlot" class="plot"></div>
        <div id="indhead" class="spread"></div><div class="plot mini" id="subPlot"></div>
        ${source(d.source,a.time)}</section>
        <div class="three">
        <section class="panel">${title('KDJ · '+a.kdj,'activity')}<div class="spread">K　${num(a.k)}　 D　${num(a.d)}　 J　${num(a.j)}</div></section>
        <section class="panel">${title('MACD · '+a.momentum,'chart-line')}<div class="spread">DIF　${num(a.dif)}　 DEA　${num(a.dea)}</div></section>
        <section class="panel">${title('RSI · 相对强弱','gauge')}<div class="spread">RSI (14)　${num(a.rsi)}</div></section></div>
        ${us?'':`<section class="panel">${title('秒级量价监测','radio','<small>60 秒窗口</small>')}<div id="stockWatch">${loading('读取源站报价')}</div>
        ${note('按相邻报价涨跌归类新增成交量。60 秒净方向量占比超过 25% 且价格未下跌时标为疑似吸筹，低于 −25% 且价格未上涨时标为疑似出货。快照无法识别真实交易意图。')}</section>`}
        <section class="panel">${title('计算口径','info')}<p class="muted">从 MA5、10、20、60 和前 20 根 K 线的最高与最低价中，取最接近当前价的上下界。周收盘价在上升的 20 周均线上方记为上升，反向记为下跌。最新一周可能尚未收盘。KDJ（9,3,3）的 K、D 均低于 20 为超卖，均高于 80 为超买。MACD（12,26,9）柱值为两倍 DIF 与 DEA 之差，连续三根绝对值均低于最新价的 0.2% 时标记趋稳。仅供研究。</p></section>`;
        pricePlot($('#stockPlot'),d.bars,{candle:true,volume:true,lines:maLines(),long:true},95);
        subPlot();pollWatch()
    }catch(e){failed(e.message)}
}
function subPlot(){
    const lines={macd:[['macd','MACD',up],['dif','DIF',blue],['dea','DEA',orange]],kdj:[['k','K',blue],['d','D',orange],['j','J',violet]],rsi:[['rsi','RSI 14',blue]]}[ind];
    $('#indhead').innerHTML=tabs([['macd','MACD'],['kdj','KDJ'],['rsi','RSI']],ind,'indicator')+`<div class="toolbar">${legend(lines)}</div>`;
    plot($('#subPlot'),microData.bars.slice(-95),{lines,columns:ind==='macd'?'macd':null,area:false,long:true})
}

function renderAlerts(){
    if($('#alerts'))$('#alerts').innerHTML=alerts.length?alerts.map(a=>'<div class="event">'+esc(a)+'</div>').join(''):empty('尚未触发异动提醒')
}
function watchStatus(q){
    return q.error||(q.closed?'休市':!q.time?'等待首次报价':!q.fresh?'报价延迟':!isNum(q.move)?'积累样本中':'监测中')
}
async function pollWatch(){
    if(watchBusy||!['home','world','micro'].includes(page)&&!storage.get('monitor',true))return;
    const watchStock=page==='micro'&&$('#stockWatch')&&/^(sh|sz|bj)\d{6}$/i.test(stock);
    const codes=page==='micro'&&$('#multiGrid')?slots.slice(0,Number(layout)).filter(c=>/^(sh|sz|bj)\d{6}$/.test(c)):[];
    if(page==='micro'&&$('#stockWatch')&&!watchStock)$('#stockWatch').innerHTML=note('该板块暂无秒级行情，可查看上方 K 线。');
    const includeWorld=!paused&&(page==='world'||storage.get('monitor',true));
    if(!includeWorld&&!watchStock&&!codes.length)return;
    watchBusy=true;
    try{
        const queries=[];
        if(includeWorld)queries.push(api('watch?seconds='+seconds));
        if(watchStock)queries.push(api('watch?seconds=60&codes='+stock));
        if(codes.length)queries.push(api('watch?seconds=60&codes='+codes.join(',')));
        const items=(await Promise.all(queries)).flatMap(x=>x.items);
        for(const q of items){
            const status=watchStatus(q);
            if(codes.includes(q.code)&&$('#multiGrid')){updateTicker(q);continue}
            if(q.code===stock&&$('#stockWatch')){
                $('#stockWatch').innerHTML=`<div class="row statsrow">${metric('最新报价',num(q.price),tone(q.pct))}${metric('60 秒变化',pct(q.move),tone(q.move))}${metric('净方向量占比',pct(q.bias*100),tone(q.bias))}${metric('量价信号',q.signal||status)}</div>`+source(q.source||'腾讯证券',q.time);
                continue
            }
            if(!['nq','kospi'].includes(q.code)||paused)continue;
            const jump=q.fresh&&Math.abs(q.move)>=threshold,kind=jump?(q.move>0?'突发拉升':'突发下跌'):status;
            const id=q.code+Math.sign(q.move);
            if(jump&&q.ts-(lastSeen[id]||0)>60){
                lastSeen[id]=q.ts;
                let str=q.time+'　'+q.name+' '+kind+'　'+(q.elapsed||seconds)+' 秒 '+pct(q.move);
                alerts=[str,...alerts].slice(0,100);storage.set('alerts',alerts);notify(str);renderAlerts()
            }
            const el=$('#w-'+q.code);if(!el)continue;
            el.innerHTML=`<div class="row statsrow">${metric('最新',num(q.price),tone(q.pct))}${metric('涨跌幅',pct(q.pct),tone(q.pct))}${metric((q.elapsed||seconds)+' 秒变化',pct(q.move),tone(q.move))}</div>
            <div class="spread"><span class="state ${q.fresh?'live':''}">${kind}</span><small>${esc(q.source)}　${esc(q.time)}</small></div>`;
            worldTick(q)
        }
    }catch{if(page==='world')for(let el of $$('#w-nq,#w-kospi'))el.innerHTML=retry('暂未接到报价')}
    finally{watchBusy=false}
}
const localReviewKey=day=>(account?account.uid+':':'')+'localReport-'+day;
const legacyKey=day=>(account?account.uid+':':'')+'report2-'+day+'false';
const pendingReportKey=day=>account.uid+':pendingReport-'+day;
function storedReports(){
    const reports=new Map();
    if(!account)return reports;
    try{
        for(const key of Object.keys(localStorage)){
            if(!key.startsWith('gl'+account.uid+':'))continue;
            const day=key.match(/\d{4}-\d{2}-\d{2}/)?.[0];
            if(!day||!(key==='gl'+legacyKey(day)||key==='gl'+pendingReportKey(day)))continue;
            const d=storage.get(key.slice(2),null);
            if(d?.date===day&&d.source&&d.source!=='本地规则'&&typeof d.content==='string'&&d.content.trim()){
                if(!reports.has(day)||key==='gl'+pendingReportKey(day))reports.set(day,{key,data:d})
            }
        }
    }catch{}
    return reports
}
let syncingReports=false;
async function syncStoredReports(){
    if(syncingReports||!account||account.aiAllowed===false||reportBusy)return;
    syncingReports=true;
    try{
        for(const [date,{key,data}] of [...storedReports()].slice(0,3)){
            const {source,content,previous}=data;
            const op=key==='gl'+legacyKey(date)?'import':'retry';
            const result=await accountAPI('reports',{...identity(),op,date,source,content,previous});
            if(storage.get(key.slice(2),null)?.content===content)localStorage.removeItem(key);
            if(page==='review'&&currentReview?.date===date&&!reportBusy)reviewPage();
            if(result.saved&&date===cnDate().slice(0,10)&&page==='home'&&op==='import')location.hash='review'
        }
    }catch{/* 网络恢复后重试 */}
    finally{syncingReports=false}
}
async function reviewPage(){
    const el=pageLoad('同步收盘快照'),requested=reviewDate,user=account;
    async function snapshot(day){
        try{return await api('review?date='+encodeURIComponent(day))}
        catch(e){
            if(!user)throw e;
            // A saved report remains readable even if the local market cache is unavailable.
            return {date:day||cnDate().slice(0,10),dates:[],indices:[],source:'暂无数据',
                description:'行情快照读取失败，请稍后刷新。',errors:[e.message]}
        }
    }
    try{
        let r=await snapshot(requested);
        if(!el.isConnected||account!==user)return;
        const stored=storedReports();
        let cloud={dates:[],report:null},warning='';
        if(user){
            try{
                cloud=await accountAPI('reports',{...identity(),date:r.date,latest:!requested})
            }catch{warning=note('暂时无法读取云端 AI 报告，请稍后刷新。')}
        }
        const aiDays=new Set([...cloud.dates,...stored.keys()]);
        const dates=[...new Set([r.date,...r.dates,...aiDays])].sort().reverse();
        if(!requested&&dates[0]>r.date)r=await snapshot(dates[0]);
        if(!el.isConnected||account!==user)return;
        const cached=stored.get(r.date)?.data,remote=cloud.report?.date===r.date?cloud.report:null;
        r.aiReport=remote&&cached?.previous!==remote.updated?remote:cached;
        const old=storage.get(legacyKey(r.date),null);
        r.shownReport=r.aiReport||storage.get(localReviewKey(r.date),null)||(old?.source==='本地规则'?old:null);
        currentReview=r;
        const picker=`<select id="date" aria-label="复盘交易日">${dates.map(d=>`<option value="${esc(d)}" ${d===r.date?'selected':''}>${esc(d)}${aiDays.has(d)?' · AI':''}</option>`).join('')}</select>`;
        main.innerHTML=heading('交易日复盘',picker)+
        `<div class="two"><section class="panel">${title('市场涨跌','chart-pie')}${breadth(r)}</section>
        <section class="panel">${title('成交与市场广度','activity')}<div class="two">
        ${metric('上涨股成交额',num(r.upAmount),'red','亿')}${metric('下跌股成交额',num(r.downAmount),'green','亿')}
        ${metric('TRIN',num(r.trin,3))}${metric('MCL',num(r.mcl))}</div></section></div>
        <section class="panel reportBox">${title('指数复盘报告','sparkles',`<div class="toolbar">${btn('本地复盘','report','local')}${btn(icon('sparkles',16)+'生成 AI 深度报告','report','ai','btn primary')}</div>`)}
        <div class="row statsrow">${r.indices.map(x=>metric(x.name,num(x.price),tone(x.change),pct(x.change))).join('')}</div>
        ${focusCards(r)}<div id="reportText">${warning}${r.shownReport?reportHTML(r.shownReport):note('本地报告按规则选出关注板块并列出跟踪条件。AI 深度复盘将该日市场与个股榜、两项指数和历史指标发送到配置的模型接口。')}</div></section>
        <div class="two">${[['strong','强势概念','trending-up'],['weak','弱势概念','trending-down'],['inflow','资金净流入','arrow-up-right'],['outflow','资金净流出','arrow-down-right']].map(([k,label,ic],i)=>
        `<section class="panel">${title(label,ic,'<small>TOP 10</small>')}${ranking(r[k],i>=2?' 亿':'%')}</section>`).join('')}</div>
        ${stockBoards(r)}<section class="panel">${title('数据口径','info')}<p class="muted">${esc(r.description)}</p>${source(r.source,r.date)}${errors(r)}</section>`;
        let openToday=false;
        try{openToday=r.aiReport&&sessionStorage.getItem('glOpenToday')===user?.uid}catch{}
        if(openToday){
            sessionStorage.removeItem('glOpenToday');
            if($('#reportText').getBoundingClientRect().top>innerHeight*.75)$('.reportBox').scrollIntoView()
        }
        $('#date').onchange=e=>{reviewDate=e.target.value;reviewPage()};
        if(r.errors?.some(x=>x.includes('正在同步')))setTimeout(()=>{if(page==='review'&&r===currentReview&&!reportBusy)reviewPage()},10000);
    }catch(e){el.innerHTML=retry(e.message)}
}
function reportHTML(d){
    const local=d.source==='本地规则';
    const label=local?d.source:`AI 深度报告 · ${d.saved?'已同步':'待同步'} · ${d.source}`;
    const back=local&&currentReview.aiReport?btn('查看 AI 报告','showAI','','link'):'';
    return `<div class="spread">${source(label,d.date)}<div class="toolbar">${back}${btn(icon('download',16)+'下载报告','saveReport','','link')}</div></div>${formatReport(d.content)}`
}
actions.showAI=()=>{
    currentReview.shownReport=currentReview.aiReport;
    $('#reportText').innerHTML=reportHTML(currentReview.aiReport)
};
async function generateReport(mode){
    const ai=mode==='ai';
    if((hosted||ai)&&!account){accountModal();return}
    if(ai&&account.aiAllowed===false){toast('AI 深度报告仅对 VIP 会员开放');return}
    if(reportBusy){toast('已有报告正在生成');return}
    const r=currentReview,el=$('#reportText'),user=account;
    reportBusy=true;const previous=el.innerHTML;
    try{
        if(ai&&!(await api(aiPath())).ready){actions.settings();return}
        el.innerHTML=loading(ai?'正在分析指数、个股资金和重点板块，生成深度报告…':'正在核对指数走势与板块资金…');
        const data=await api('report',{...identity(),ai,date:r.date});
        if(user!==account)return;
        if(ai){
            const key=pendingReportKey(r.date);
            if(data.saved){
                try{localStorage.removeItem('gl'+key)}catch{}
            }else{
                data.previous=r.aiReport?.updated??r.aiReport?.previous??null;
                storage.set(key,data);
                toast(storage.get(key,null)?.content===data.content?'报告暂存在本机，将自动重试同步':'报告未保存，请下载备份')
            }
            r.aiReport=data
        }else storage.set(localReviewKey(r.date),data);
        r.shownReport=data;
        if(el.isConnected){
            el.innerHTML=reportHTML(data);
            if(ai){
                $('#date').selectedOptions[0].textContent=r.date+' · AI';
                if(data.saved)account.reportRevision=data.updated
            }
        }else if(page==='review'&&currentReview?.date===r.date)reviewPage()
    }catch(e){el.innerHTML=previous;toast(e.message)}
    finally{reportBusy=false}
}
actions.checkUpdates=()=>window.Guanlan?.checkUpdates();
async function showContact(row){
    try{
        const {contact}=await accountAPI('contact');
        if(!row.isConnected)return;
        if(!contact){row.textContent='管理员暂未设置';return}
        const address=document.createElement('span');
        address.textContent=contact;
        const copy=document.createElement('button');
        copy.className='link';copy.textContent='复制';
        copy.onclick=async()=>{
            try{
                await navigator.clipboard.writeText(contact);
                copy.textContent='已复制'
            }catch{
                const selection=window.getSelection();
                selection.selectAllChildren(address);
                copy.textContent=document.execCommand('copy')?'已复制':'请手动复制'
            }
        };
        row.replaceChildren(address,copy)
    }catch{row.textContent='暂时无法获取'}
}
async function settings(){
    const cfg=await api(aiPath());
    const phone=!!window.Guanlan;
    const update=phone&&Guanlan.appVersion?`<div class="spread"><h3>应用更新 <small>当前版本 ${esc(Guanlan.appVersion())}</small></h3>${btn('检查更新','checkUpdates','','btn')}</div><hr>`:'';
    modal('系统设置',`${update}<div class="spread"><h3>观澜账号</h3>${btn(esc(accountLabel()),'account','','link')}</div><hr><div class="spread"><h3>重大快讯与异动</h3>${toggle(phone?'手机通知':'桌面通知','notification',storage.get('notify',false)&&(phone?Guanlan.canNotify():window.Notification?.permission==='granted'))}</div>
    <div class="spread"><span>其他页面也监测外围行情</span>${toggle('后台监测','monitor',storage.get('monitor',true))}</div>
    ${note(phone?'应用在前台时每 30 秒检查快讯。手机通知需要系统授权，切到后台或锁屏后可能暂停。':'网页打开时每 30 秒自动更新快讯。桌面通知需要浏览器授权，关闭页面后停止。地区和重要性按源站标签与关键词筛选。')}
    <hr><div class="spread"><h3>复盘大模型</h3><span class="state ${cfg.ready?'live':''}">${cfg.ready?'已配置':'未配置'}</span></div>
    <form id="aiConfig"><label>OpenAI 兼容接口地址<input name="url" type="url" required value="${esc(cfg.url)}"></label>
    <label>模型名称<input name="model" required value="${esc(cfg.model)}"></label>
    <label>API Key<input type="password" autocomplete="off" name="key" required placeholder="${cfg.ready?'已配置，修改时需重新输入':'输入服务商提供的密钥'}"></label>
    <small>${account?'填完后移开焦点即自动保存至当前账号，密钥在账号服务中加密保存。':'游客密钥仅本次运行有效，登录后可跨端保存。'}仅在主动生成 AI 报告时请求模型，服务商可能计费。</small>
    <div class="toolbar"><button class="btn primary" type="submit">保存配置</button>${cfg.ready?btn('清除配置','clearConfig','','btn','type="button"'):''}<span class="sub" id="formMsg"></span></div></form>
    <hr><div class="spread contact-line"><h3>联系邮箱</h3><div id="contactValue" aria-live="polite">正在获取…</div></div>
    <hr><h3>数据说明</h3><p class="muted">公开行情可能延迟或中断，美股微观行情按美东时间展示，外围分时按北京时间展示。行情与技术指标仅供研究，不构成投资建议。${phone?'二级债基 CSV 可在宏观指标页导入。':'二级债基 CSV 的导入格式见项目 README。版本 2.3.6'}</p>`);
    showContact($('#contactValue',dialog));
    if(hosted&&!account){
        $('#aiConfig').outerHTML=note('请登录后配置和使用大模型。')+btn('登录 / 注册','account');
        return
    }
    const form=$('#aiConfig'),status=$('#formMsg');
    let submitted='',saving=Promise.resolve();
    function save(){
        const data=Object.fromEntries(new FormData(form)),snapshot=JSON.stringify(data);
        if(snapshot===submitted)return saving;
        submitted=snapshot;
        status.textContent='正在保存…';
        saving=saving.catch(()=>{}).then(()=>api('ai',{...identity(),...data})).then(()=>{
            if(snapshot===submitted)status.textContent=account?'已同步至账号':'已保存至本机进程'
        }).catch(err=>{
            if(snapshot===submitted){submitted='';status.textContent=err.message}
            if(!dialog.open||!form.isConnected)toast('模型配置未保存，'+err.message);
            throw err
        });
        return saving
    }
    if(account)form.onchange=()=>{
        if(form.checkValidity())save().catch(()=>{})
    };
    form.onsubmit=async e=>{
        e.preventDefault();
        try{
            await save();
            if(form.isConnected){dialog.close();toast('模型配置已保存'+(account?'至当前账号':'至本机进程'))}
        }catch{/* The form shows the save error. */}
    };
    const clear=$('[data-act=clearConfig]',form);
    if(clear)clear.onclick=async e=>{
        e.stopPropagation();clear.disabled=true;
        try{await saving.catch(()=>{});await actions.clearConfig()}
        catch(err){status.textContent=err.message;clear.disabled=false}
    }

}
Object.assign(actions,{
    settings,clearConfig:async()=>{await api('ai',{...identity(),clear:true});settings()},
    notification:async(_,el)=>{
        let enabled=!el.classList.contains('on');
        if(enabled&&window.Guanlan&&!Guanlan.canNotify()){
            Guanlan.askNotify();return
        }
        if(enabled&&!window.Guanlan&&(!window.Notification||await Notification.requestPermission()!=='granted')){
            el.textContent='浏览器未授予通知权限';return
        }
        storage.set('notify',enabled);el.classList.toggle('on',enabled);el.setAttribute('aria-pressed',enabled)
    },
    monitor:(_,el)=>{let on=el.classList.toggle('on');el.setAttribute('aria-pressed',on);storage.set('monitor',on)},
    macroTab:id=>{macroTab=id;macroList()},assetPeriod:id=>{assetPeriod=id;macroPage()},
    weekSelect:id=>{
        weekId=id;
        window.history.replaceState(null,'',id==='bond'?'#weekly/bond':'#weekly');
        weeklyView()
    },
    fund:id=>{fundId=id;fundView()},
    microPeriod:id=>{microPeriod=id;microPage()},
    indicator:id=>{ind=id;subPlot()},
    seconds:n=>{seconds=n;storage.set('seconds',n);worldPage()},
    applyThreshold:()=>{
        const el=$('#threshold');if(!el.value||!el.reportValidity())return;
        threshold=Number(el.value);storage.set('threshold',threshold);toast('异动阈值已更新')
    },
    pause:()=>{paused=!paused;worldPage()},
    report:generateReport,
    saveReport:()=>{
        const r=currentReview,report=r.shownReport;
        if(report)download(report.source+'\n'+report.content,'观澜复盘-'+r.date+'.txt')
    }
});
