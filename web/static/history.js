'use strict';
const historyStart={weekly:'2000-01-01',funds:'2010-01-01'};
let ranges={weekly:{preset:'all'},funds:{preset:'all'}},bondStyle='gap',pendingImport=null;
const todayCN=()=>cnDate().slice(0,10);
function priorDate(iso,period){
    const date=new Date(iso.slice(0,10)+'T00:00:00Z'),day=date.getUTCDate();
    date.setUTCDate(1);
    date.setUTCMonth(date.getUTCMonth()-parseInt(period,10)*(period.endsWith('y')?12:1));
    const last=new Date(Date.UTC(date.getUTCFullYear(),date.getUTCMonth()+1,0)).getUTCDate();
    date.setUTCDate(Math.min(day,last));return date.toISOString().slice(0,10)
}
function currentRange(){
    const r=ranges[page],floor=historyStart[page],to=todayCN();
    if(r.preset==='custom')return r;
    const from=r.preset==='all'?floor:priorDate(to,r.preset);
    return {...r,from:from<floor?floor:from,to}
}
function historyTools(){
    const r=currentRange(),floor=historyStart[page],periods=[['3m','3个月'],['1y','1年'],['5y','5年'],['10y','10年'],['all',floor.slice(0,4)+' 至今']];
    return `<div class="history-tools">${tabs(periods,r.preset,'rangeSelect')}
       <div class="period-picker"><input type="date" id="fromDate" aria-label="开始日期" min="${floor}" max="${todayCN()}" required value="${r.from}"> 至
       <input type="date" id="toDate" aria-label="结束日期" min="${floor}" max="${todayCN()}" required value="${r.to}">
       ${btn('应用','applyRange')}</div></div>`
}
function effective(points){
    const {from,to}=currentRange();
    return (points||[]).filter(p=>p.date>=from&&p.date<=to)
}
function coverage(points,unit='条'){
    if(!points.length)return '<div class="coverage">该区间内暂无有效记录。可扩展时间范围或导入历史数据。</div>';
    return `<div class="coverage"><span class="scope">实际覆盖</span><b>${esc(points[0].date)} — ${esc(end(points).date)}</b>· ${points.length} ${unit}</div>`
}
function sheet(el,labels,records,render,idx=0){
    const count=50,total=Math.ceil(records.length/count),offset=idx*count;
    const rows=records.slice(Math.max(0,records.length-offset-count),records.length-offset).reverse();
    el.innerHTML=records.length?dataTable(labels,rows.map(render))+(total<=1?'':`<div class="sheet-nav">
       ${btn(icon('chevron-left',16),'sheetPage',idx-1,'icon',`aria-label="上一页" ${idx===0?'disabled':''}`)}
       ${idx+1} / ${total}　共 ${records.length} 条
       ${btn(icon('chevron-right',16),'sheetPage',idx+1,'icon',`aria-label="下一页" ${idx===total-1?'disabled':''}`)}</div>`):empty('该区间暂无记录');
    el._goto=n=>sheet(el,labels,records,render,n);
}
const bondModes={
    cal:{tab:'网站标定',short:'标定重建',series:'二级债基（标定重建）',field:'bond_cal',hint:'天天基金净值重建，按 Wind 参考点位标定'},
    core:{tab:'原始重建',short:'原始重建',series:'二级债基（原始重建）',field:'bond_core',hint:'天天基金净值等权重建，未标定'},
    csv:{tab:'本地 CSV',short:'本地',series:'万得 885007.WI',field:'885007',hint:'使用本机导入的 885007.WI 收盘点位'},
};
function bondSelector(item){
    const modes=['cal','core','csv'].map(key=>btn(bondModes[key].tab,'bondSource',key,key===item.mode?'active':'',
        `aria-pressed="${key===item.mode}"${key==='csv'&&!item.hasCsv?' title="导入 885007.WI 文件"':''}`));
    const site=item.siteUrl==='https://dul30984-cpu.github.io/hs300-vs-2ndbond/'?
        `<a class="link" href="${item.siteUrl}" target="_blank" rel="noopener noreferrer">查看原站${icon('external-link',14)}</a>`:'';
    return `<div class="bond-source">
        <div class="segments" role="group" aria-label="二级债基数据口径">${modes.join('')}</div>
        <div class="toolbar"><small>${esc(bondModes[item.mode].hint)}</small>${site}</div></div>`
}
function bondUnavailable(item){
    const message=item.mode==='csv'?'本地 CSV 缺少可与 H00300 配对的同日点位，请核对文件或切换网站口径。':
        '网站暂无可用的二级债基数据，请稍后刷新或导入本地 CSV。';
    return `<p class="sample-warning" role="status">${message}${item.totalHistory?.length?'当前仅展示沪深300全收益指数。':''}</p>`
}
function weeklyView(){
    const d=weeksData,item=d.items.find(x=>x.id===weekId)||d.items[0];
    const pts=effective(item.points),bond=item.id==='bond',preview=bond&&!item.points.length;
    const list=preview?effective(item.totalHistory):pts,last=end(list),mode=bondModes[item.mode];
    const lines=preview?[['value','沪深300全收益 H00300',blue]]:
        bond&&bondStyle==='base'?[['totalBase','沪深300全收益',blue],['debtBase',mode.series,orange]]:
        bond&&bondStyle==='gap'?[['gap','原始点差（股减债）',blue]]:[['value',item.label,blue]];
    if(item.label2&&!bond)lines.push(['value2',item.label2,orange]);
    const labels=preview?['周内观测日','H00300 点位']:bond?['周内观测日','H00300',mode.series,'原始点差','同基收益差（百分点）']:
        ['周内观测日',item.label+'（'+item.unit+'）',...(item.label2?[item.label2+'（'+item.unit2+'）']:[])];
    const tools=bond&&!hosted?btn(icon('folder-open',15)+'导入指数 CSV','importBond','','btn primary'):'';
    const stamp=bond&&item.generatedAt&&['cal','core'].includes(item.mode)?'　原站生成于 '+item.generatedAt:'';
    const pair=bond&&last&&!preview&&bondStyle!=='base'?
        `<span>H00300 <b>${num(last.total)}</b></span><span>${esc(mode.series)} <b>${num(last.debt)}</b></span>`:'';
    main.innerHTML=heading('周频指标',tools)+`<div class="indicators">${d.items.map(x=>{
        let p=end(x.points),raw=x.id==='bond'&&isNum(p?.gap);
        const caption=(p?.date||'暂无数据')+(x.id==='bond'?' · '+bondModes[x.mode].short:'');
        return btn(`<span>${esc(x.name)}</span><strong>${p?num(raw?p.gap:p.value,x.id==='dividend'?4:2):'—'} <small>${p?esc(raw?'点':x.unit):''}</small></strong><small>${esc(caption)}</small>`,'weekSelect',x.id,'panel indicator '+(x.id===item.id?'chosen':''))
    }).join('')}</div>
    <section class="panel">${title(esc(item.name),'chart-line')}${bond&&!hosted?bondSelector(item):''}${historyTools()}
    ${preview?bondUnavailable(item):''}
    ${bond&&!preview?`<div class="compare-tools">${tabs([['gap','原始点差'],['value','同基收益差'],['base','双指数对比']],bondStyle,'bondStyle')}
    <small>共同基日 ${esc(item.baseDate||'—')}　基点 1,000</small></div>`:''}
    ${coverage(list,list.some(p=>p.frequency==='year')?'条（2000–2004 年为年末值）':'周')}<div class="legends">${legend(lines.map(l=>[...l,last?.[l[0]]]))}${pair}</div>
    <div class="plot" id="weekPlot"></div>${source(preview?'中证指数 · H00300':item.source+stamp,last?.date)}${note(item.description)}${errors(d)}</section>
    <section class="panel">${title('区间记录','history',btn(icon('download',16)+'导出区间 CSV','exportWeek','','btn',list.length?'':'disabled'))}
    <div class="history-sheet" id="weekSheet"></div></section>`;
    const unit=bond?(bondStyle==='value'&&!preview?item.unit:'点'):item.unit;
    plot($('#weekPlot'),list,{lines,calendar:true,breakDays:15,unit,dual:item.label2&&!bond?'value2':undefined,dp:item.id==='dividend'?4:2});
    sheet($('#weekSheet'),labels,list,p=>[esc(p.date)+(p.frequency==='year'?' · 年末':''),...(preview?[num(p.value,4)]:bond?[num(p.total),num(p.debt),sign(p.gap),sign(p.value,4)]:[num(p.value,4),...(item.label2?[num(p.value2)]:[])])])
}
let fundMode='etf', marginData, fundRequest=0;
const fundTabs=()=>tabs([['etf','ETF 日度监测'],['margin','融资融券']],fundMode,'fundMode','segments fund-mode');
actions.fundMode=mode=>{fundMode=mode;fundPage()};
async function fundPage(){
    const requestId=++fundRequest;
    const margin=fundMode==='margin';
    main.innerHTML=fundTabs()+`<section class="panel" id="fund-status">${loading(margin?'正在读取两融账户统计':'正在核对交易所份额与基金净值')}</section>`;
    const active=()=>page==='funds'&&requestId===fundRequest;
    try{
        const d=await api(margin?'margin':'funds');
        if(!active())return;
        if(!margin){funds=d;fundView();return}
        marginData=d; marginView();
        if(d.more){
            const all=await api('margin?older=1');
            if(!active())return;
            marginData=all; marginView()
        }
    }catch(e){
        if(!active())return;
        if($('#fund-status'))$('#fund-status').innerHTML=retry(e.message);
        else if($('#margin-status'))$('#margin-status').innerHTML=note('历史两融数据加载失败，请刷新重试。')
    }
}
function marginView(){
    const d=marginData,points=effective(d.points);
    const fields=[['finance','融资余额','亿元',blue],['lending','融券余额','亿元',violet],['guarantee','平均维持担保比例','%',teal]];
    const charts=fields.map(([key,label,unit,color])=>{
        const valid=points.filter(p=>isNum(p[key])),last=end(valid),prev=valid.at(-2);
        const diff=prev&&last?.date===end(points)?.date&&prev.date===points.at(-2)?.date?last[key]-prev[key]:null;
        return `<section class="panel"><h3>${label}</h3><div class="margin-figure"><strong style="color:${color}">${num(last?.[key])}</strong> ${unit}</div>
        <small>${esc(last?.date||'区间内暂无披露')} ${diff==null?'':` · 较前日 <b class="${tone(diff)}">${sign(diff)} ${unit==='%'?'个百分点':unit}</b>`}</small>
        <div class="plot" id="margin-${key}"></div></section>`
    }).join('');
    main.innerHTML=fundTabs()+`<section class="panel">${historyTools()}${title('融资融券账户统计','chart-line')}
    ${coverage(points,'个披露日')}${source('东方财富 · 融资融券账户统计',end(points)?.date)}
    <div id="margin-status">${d.more?note('正在补充更早的历史记录…'):errors(d)}</div></section>
    <div class="margin-charts">${charts}</div><section class="panel">${title('两融历史明细','clipboard-list')}
    <div class="history-sheet" id="margin-sheet"></div></section>`;
    fields.forEach(([key,label,unit,color])=>plot($('#margin-'+key),points.some(p=>isNum(p[key]))?points:[],{lines:[[key,label,color]],unit,calendar:true,dp:2}));
    sheet($('#margin-sheet'),['日期','融资余额（亿元）','融券余额（亿元）','平均维持担保比例（%）'],points,x=>[esc(x.date),num(x.finance),num(x.lending),num(x.guarantee)])
}
function fundView(){
    const d=funds,item=d.items.find(x=>x.id===fundId)||d.items[0],lines=[['shares','总份额（亿份）',blue],['flow','净流入（亿元）',up]];
    const ratio=effective(d.ratio),series=effective(item.points),p=end(ratio),sum=p?.etfs.reduce((x,y)=>x+y.aum,0);
    const byDay=new Map(ratio.map(x=>[x.date,x]));
    const days=new Set([...byDay.keys(),...d.items.flatMap(g=>effective(g.points).map(r=>r.date))]);
    const timeline=[...days].sort().filter(day=>day>=ratio[0]?.date&&day<=p?.date).map(date=>byDay.get(date)||{date,value:null});
    const missing=timeline.filter(x=>!isNum(x.value));
    const gap=missing.length?' 在已知交易日中，另有 '+missing.length+' 天缺少同日规模或流通市值，图中已留空。':'';
    main.innerHTML=fundTabs()+heading('ETF 日度监测',btn(icon('download',15)+'导出五组 ETF','exportFunds'))+
    `<section class="panel">${historyTools()}${title('四只头部 ETF 占沪深300流通市值比例','chart-pie',btn(icon('download',14)+'导出占比明细','exportRatio','','link',p?'':'disabled'))}
    ${coverage(ratio,'个交易日')}
    <div class="two funds-grid"><div><div class="row statsrow">${metric('规模占比',num(p?.value,4),'accent','%')}${metric('合计规模',num(sum),'','亿元')}${metric('流通市值',num(p?.cap/10000),'','万亿元')}</div>
    <div class="plot mini" id="ratioPlot"></div></div>
    ${dataTable(['基金名称','代码','规模（亿元）'],(p?.etfs||[['华泰柏瑞','510300'],['易方达','510310'],['嘉实','159919'],['华夏','510330']].map(([name,code])=>({name,code}))).map(x=>[esc(x.name),x.code,num(x.aum)]))}</div>
    ${source(d.source,p?.date)}${note(d.description+gap)}${errors(d)}</section>
    <section class="panel">${title('ETF 份额与净流入','layers')}
    <div class="fund-list">${d.items.map(x=>{const v=end(effective(x.points));return btn(`<b>${esc(x.name)}</b><small>${esc(v?.date||'区间暂无记录')}</small><div>${num(v?.shares)} 亿份</div><strong class="${tone(v?.flow)}">${sign(v?.flow)} 亿元</strong>`,'fund',x.id,'fund-item '+(x.id===item.id?'chosen':''))}).join('')}</div>
    ${coverage(series,'个交易日')}${series.some(x=>x.partial)?'<p class="sample-warning">早期仅统计有公开记录的部分样本。各日覆盖数量见下表，样本范围会随时间变化。</p>':''}
    <div class="legends">${legend(lines)}<small>${esc(item.source)}</small></div><div class="plot" id="fundPlot"></div>
    <div class="history-sheet" id="fundSheet"></div></section>`;
    plot($('#ratioPlot'),timeline,{lines:[['value','占比',blue]],dp:4,unit:'%',calendar:true});
    plot($('#fundPlot'),series,{lines,columns:'flow',dual:'flow',area:false,calendar:true});
    sheet($('#fundSheet'),['交易日','样本（只）','总份额（亿份）','净流入（亿元）'],series,x=>[esc(x.date),(x.count??'—')+(x.partial?'（部分）':''),num(x.shares),`<span class="${tone(x.flow)}">${sign(x.flow)}</span>`])
}
function importBond(){
    pendingImport=null;
    modal('导入二级债基指数',`<div class="spread"><b>万得 885007.WI</b>${btn(icon('download',15)+'下载 CSV 模板','bondTemplate','','link')}</div>
        <p class="muted">请选择 UTF-8 编码的 CSV，首行为 date,885007.WI 或 date,885007。日期格式为 YYYY-MM-DD，每行填写一个交易日的收盘点位。可添加 H00300 列，省略时自动匹配中证数据。日期不要重复。</p>
        <div class="import-panel"><input type="file" id="bondFile" accept=".csv,text/csv" aria-label="选择债基指数文件">
        <p id="importMsg" role="status">确认导入后将切换到本地 CSV。可随时切回网站口径。仅计算两项指数都有点位的日期。</p></div>
        ${btn('确认导入','commitBond','','btn primary','disabled id="commitBond"')}`);
    const el=$('#bondFile'),msg=$('#importMsg');
    el.onchange=async()=>{
        const file=el.files[0];pendingImport=null;$('#commitBond').disabled=true;
        if(!file)return;
        if(file.size>800000){msg.textContent='请选择小于 800 KB 的 CSV 文件';return}
        try{
            const csv=await file.text(),r=await api('bond-import',{preview:true,csv});
            if(!el.isConnected||file!==el.files[0])return;
            pendingImport={csv,token:r.token};
            msg.textContent=r.start+' 至 '+r.end+'，'+r.count+' 条记录。'+(r.paired?'文件含两个指数。':'将匹配同日全收益指数。')+(r.existing?'确认后将替换本地数据，并将上一个文件备份为 bond.previous.csv。':'');
            $('#commitBond').disabled=false
        }catch(e){msg.textContent=e.message}
    }
}
function csvRows(headers,rows,name){
    if(!rows.length){toast('选择的区间没有数据');return}
    download([headers,...rows].map(r=>r.join(',')).join('\r\n'),name+'.csv')
}
function redrawHistory(){page==='weekly'?weeklyView():fundMode==='margin'?marginView():fundView()}
Object.assign(actions,{
    bondSource:async(mode,el)=>{
        const item=weeksData.items.find(i=>i.id==='bond');
        if(mode==='csv'&&!item.hasCsv)return importBond();
        if(mode===item.mode)return;
        const controls=$$('button',el.parentElement);
        controls.forEach(b=>b.disabled=true);
        try{
            await api('bond-source',{mode});
            if(page==='weekly')await weeklyPage()
        }finally{controls.forEach(b=>b.disabled=false)}
    },
    bondStyle:key=>{bondStyle=key;weeklyView()},
    importBond,bondTemplate:()=>download('date,885007.WI\r\n','bond-template.csv'),
    commitBond:async(_,el)=>{
        if(!pendingImport)return;
        el.disabled=true;
        try{
            await api('bond-import',pendingImport);pendingImport=null;
            if(!el.isConnected)return;
            dialog.close();ranges.weekly={preset:'all'};toast('导入完成，正在按交易日对齐');weeklyPage()
        }catch(e){$('#importMsg').textContent=e.message;el.disabled=false}
    },
    rangeSelect:preset=>{ranges[page]={preset};redrawHistory()},
    applyRange:()=>{
        const a=$('#fromDate'),b=$('#toDate');
        if(!a.reportValidity()||!b.reportValidity())return;
        if(a.value>b.value){toast('开始日期应早于或等于结束日期');return}
        ranges[page]={preset:'custom',from:a.value,to:b.value};redrawHistory()
    },
    sheetPage:(n,el)=>el.closest('.history-sheet')._goto(+n),
    exportWeek:()=>{
        const item=weeksData.items.find(i=>i.id===weekId);
        if(item.id==='bond'){
            if(!item.points.length)return csvRows(['date','H00300'],effective(item.totalHistory).map(p=>[p.date,p.value]),'H00300');
            const rows=effective(item.points),field=bondModes[item.mode].field;
            if(item.mode==='csv')return csvRows(['date',field,'H00300'],rows.map(p=>[p.date,p.debt,p.total]),'bond');
            return csvRows(['date',field,'H00300','gap','return_diff_pp'],rows.map(p=>[p.date,p.debt,p.total,p.gap,p.value]),field)
        }
        csvRows(['id','date','value','value2'],effective(item.points).map(p=>[item.id,p.date,p.value,p.value2]),'weekly-'+item.id)
    },
    exportFunds:()=>csvRows(['id','date','shares','flow'],funds.items.flatMap(i=>effective(i.points).map(x=>[i.id,x.date,x.shares,x.flow])),'funds'),
    exportRatio:()=>csvRows(['date','cap','510300','510310','159919','510330'],effective(funds.ratio).map(x=>[x.date,x.cap,...['510300','510310','159919','510330'].map(c=>x.etfs.find(e=>e.code===c)?.aum)]),'ratio')
});
