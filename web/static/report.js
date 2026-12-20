'use strict';
function stockBoards(r){
    return `<div class="two">${[['stockInflow','个股资金净流入','arrow-up-right'],['stockOutflow','个股资金净流出','arrow-down-right']].map(([k,label,ic])=>`
        <section class="panel">${title(label,ic,'<small>TOP 10</small>')}
          <div class="stock-row stock-caption"><small>#</small><b>股票</b><span>涨跌幅</span><span>净额（亿）</span></div>
          ${r[k]?.map((row,i)=>`<div class="stock-row">
             <small>${i+1}</small>
             ${btn('<b>'+esc(row.name)+'</b><small>'+esc(fmtCode(row.code))+'</small>','stock',row.code,'plain','title="打开微观分析"')}
             <span class="${tone(row.change)}">${pct(row.change)}</span><strong class="${tone(row.value)}">${sign(row.value)}</strong>
          </div>`).join('')||empty('该日暂无个股净额数据')}
          ${r.stockSource?source(r.stockSource,r.date):''}${note(r.stockDescription)}
        </section>`).join('')}</div>`
}
function focusCards(r){
    if(!r.focus?.length)return '';
    return `<div class="preview-focus">${r.focus.map((x,i)=>`<div class="focus-item">
        <small>观察 ${i+1} · 涨幅与净流入双榜</small><b>${esc(x.name)}</b>
        <div class="${tone(x.change)}">${pct(x.change)}　${sign(x.flow)} 亿元</div></div>`).join('')}</div>`;
}
function formatReport(text){
    const groups=[];
    const lineHTML=s=>esc(s).replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>');
    for(const raw of text.split('\n')){
        let line=raw.trim();if(!line)continue;
        const heading=/^#{1,5} |^(?:\*\*)?[一二三四五六七八九十]+[、.．]/.test(line);
        line=line.replace(/^#{1,5}\s*/,'').replace(/^[-*] /,'• ');
        if(heading||!groups.length)groups.push([]);
        groups.at(-1).push(heading?'<h3>'+lineHTML(line)+'</h3>':'<p>'+lineHTML(line)+'</p>')
    }
    return groups.map(g=>'<div class="report-section">'+g.join('')+'</div>').join('')
}
