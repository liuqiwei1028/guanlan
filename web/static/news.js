'use strict';
// Polling refreshes the live list only. Never replace the keyboard or reset a history cursor.
let newsMode='live',newsQuery='',newsFrom='',newsTo='',newsRange='all';
let historyRows=[],newsSeq=0,newsTimer,newsBefore=null,archiveInfo=null;
function newsDates(){
    const today=cnDate().slice(0,10),d=new Date(today+'T00:00:00Z');
    d.setUTCFullYear(d.getUTCFullYear()-3);
    return {today,floor:d.toISOString().slice(0,10)}
}
function newsPage(){
    const {today,floor}=newsDates();
    main.innerHTML=`<section class="panel feed" id="feed">
        ${title('7×24 快讯','radio',btn('推送设置','settings','','link'))}
        <form id="newsSearch" class="news-search">
            <label>${icon('search',17)}<input type="search" aria-label="搜索快讯标题和正文" maxlength="100" autocomplete="off" placeholder="搜索标题和正文，多个关键词用空格分隔" value="${esc(newsQuery)}"></label>
            <button class="btn primary">搜索</button><button type="button" class="link" id="clearNews">清空</button>
        </form>
        <div class="news-modes"></div>
        <div id="newsDates" hidden>
            <div class="news-presets"></div>
            <div class="news-period"><input type="date" aria-label="起始日期" min="${floor}" max="${today}" id="newsFrom">
            至 <input type="date" aria-label="结束日期" min="${floor}" max="${today}" id="newsTo"></div>
        </div>
        <div class="news-filters"></div><div class="news-summary" role="status"></div>
        <div class="timeline"></div></section>`;
    const input=$('#newsSearch input');
    const commit=()=>{
        clearTimeout(newsTimer);
        newsQuery=input.value.trim();
        if(newsQuery&&newsMode==='live')newsMode='archive';
        refreshNewsPanel()
    };
    input.oninput=e=>{
        clearTimeout(newsTimer);
        if(!e.isComposing)newsTimer=setTimeout(()=>{if(input.isConnected)commit()},400)
    };
    $('#newsSearch').onsubmit=e=>{e.preventDefault();commit()};
    $('#clearNews').onclick=()=>{
        input.value='';newsFrom=newsTo='';newsRange='all';commit();input.focus()
    };
    $('#newsFrom').onchange=$('#newsTo').onchange=()=>{
        newsFrom=$('#newsFrom').value;newsTo=$('#newsTo').value;newsRange='custom';refreshNewsPanel()
    };
    refreshNewsPanel()
}
actions.newsMode=mode=>{
    clearTimeout(newsTimer);
    newsMode=mode;
    const input=$('#newsSearch input');
    if(mode==='live')input.value='';
    newsQuery=input.value.trim();
    refreshNewsPanel()
};
actions.newsRange=range=>{
    const {today}=newsDates();
    const back=days=>new Date(Date.parse(today)-days*86400000).toISOString().slice(0,10);
    newsRange=range;
    newsFrom=range==='all'?'':back(range==='yesterday'?1:Number(range)-1);
    newsTo=range==='all'?'':range==='yesterday'?newsFrom:today;
    refreshNewsPanel()
};
function newsWords(){return newsQuery.toLowerCase().split(/\s+/).filter(Boolean)}
function matchNews(a){
    if(important&&!a.important||newsFilter!=='全部'&&a.category!==newsFilter)return false;
    if(newsMode==='live')return true;
    const day=a.time.slice(0,10);
    if(newsMode==='archive'&&(day<(newsFrom||archiveInfo?.floor||newsDates().floor)||day>(newsTo||archiveInfo?.today||newsDates().today)))return false;
    const text=(a.title+'\n'+a.summary).toLowerCase();
    return newsWords().every(w=>text.includes(w))
}
function newsMarkup(text){
    const words=newsWords();
    if(!words.length)return esc(text);
    const lower=text.toLowerCase();
    let html='',i=0;
    while(i<text.length){
        const word=words.find(w=>lower.startsWith(w,i));
        if(word){html+='<mark>'+esc(text.slice(i,i+word.length))+'</mark>';i+=word.length}
        else html+=esc(text[i++])
    }
    return html
}
function newsPreview(a){
    const text=a.summary||'',lower=text.toLowerCase();
    const matches=newsWords().map(w=>lower.indexOf(w)).filter(i=>i>=0);
    if(!matches.length)return '';
    const start=Math.max(0,Math.min(...matches)-30);
    return `<span class="news-excerpt">${start?'…':''}${newsMarkup(text.slice(start,start+135))}${text.length>start+135?'…':''}</span>`
}
function newsRows(){
    const archive=newsMode==='archive';
    if(newsMode==='saved')return saved.filter(matchNews);
    if(!archive)return articles.filter(matchNews);
    const byId=new Map(historyRows.map(a=>[a.id,a]));
    // Include live headlines that arrived between two archive writes.
    const oldest=newsBefore&&historyRows.at(-1)?.time;
    for(const a of articles){
        if((!oldest||a.time>=oldest)&&matchNews(a))byId.set(a.id,a)
    }
    return [...byId.values()].sort((a,b)=>b.time.localeCompare(a.time)||String(b.id).localeCompare(String(a.id)))
}
function paintNewsList(reset=false){
    const list=$('#feed .timeline');
    if(page!=='news'||!list)return;
    const pos=reset?0:list.scrollTop,rows=newsRows(),archive=newsMode==='archive';
    const info=archive?archiveInfo:null;
    const unavailable=info?.pending&&newsTo&&newsTo<info.earliest?.slice(0,10);
    const label=info?.earliest?'最早记录 '+info.earliest.slice(0,16)+(info.pending?' · 正在补录':''):'';
    if(newsMode==='saved')$('.news-summary').innerHTML=newsBookmarks.status();
    else $('.news-summary').textContent=archive?[label,'最长保留三年','已显示 '+rows.length+' 条'].filter(Boolean).join('　'):'';
    const more=newsBefore?btn('加载更早的快讯','moreNews','','btn news-more'):'';
    list.innerHTML=(rows.map(a=>newsRow(a,'flash')).join('')||(!loadedNews&&newsMode==='live'?loading():empty(newsMode==='saved'&&!saved.length?'暂无收藏的快讯':unavailable?'所选日期的快讯尚未补录，请稍后查看':'没有匹配的快讯，请调整关键词或筛选条件')))+
        more+note(archive?info?.warning:newsMode==='live'?newsErr:'');
    list.scrollTop=pos
}
function refreshNewsPanel(){
    const feed=$('#feed');
    if(!feed||page!=='news')return;
    const archive=newsMode==='archive';
    $('.news-modes',feed).innerHTML=tabs([['live','最新快讯'],['archive','历史快讯'],['saved','收藏']],newsMode,'newsMode');
    $('#newsDates').hidden=!archive;
    if(archive){
        $('.news-presets').innerHTML=tabs([['yesterday','昨天'],['7','近 7 天'],['30','近 30 天'],['all','全部日期']],newsRange,'newsRange');
        $('#newsFrom').value=newsFrom;$('#newsTo').value=newsTo
    }
    $('.news-filters',feed).innerHTML=tabs(['全部','国内','国际'].map(x=>[x,x]),newsFilter,'filter','tabbar')+
        toggle('只看重要','important',important);
    ++newsSeq;
    historyRows=[];newsBefore=null;archiveInfo=null;
    if(archive)loadArchive(false);
    else {
        paintNewsList(true);
        if(newsMode==='saved')newsBookmarks.sync()
    }
}
actions.moreNews=()=>loadArchive(true);
async function loadArchive(more){
    const token=++newsSeq,list=$('#feed .timeline'),button=$('.news-more',list);
    if(!more){
        $('.news-summary').textContent='';
        list.innerHTML=loading('正在查找历史快讯');
        if(newsFrom&&newsTo&&newsFrom>newsTo){list.innerHTML=empty('开始日期不能晚于结束日期');return}
    }
    if(button){button.disabled=true;button.textContent='加载中…'}
    try{
        const d=await api('archive',{keyword:newsQuery,start:newsFrom,end:newsTo,category:newsFilter,important,before:newsBefore});
        if(!list.isConnected||token!==newsSeq)return;
        historyRows=more?historyRows.concat(d.items):d.items;
        newsBefore=d.before;archiveInfo=d;
        paintNewsList(!more)
    }catch(e){
        if(!list.isConnected||token!==newsSeq)return;
        if(more){button.disabled=false;button.textContent='重新加载';toast(e.message)}
        else if(e.detail?.error&&/日期|关键词/.test(e.message))list.innerHTML=empty(e.message);
        else {archiveInfo={warning:e.message+'。仅显示当前已加载的快讯。'};paintNewsList(true)}
    }
}
