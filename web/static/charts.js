const up='#ec4355',down='#0ba77d',blue='#2969f6',orange='#f5a12c',violet='#905de6',teal='#0da4b0';
const isNum=x=>x!==undefined && x!==null && x!=='' && Number.isFinite(+x);
const num=(x,n=2)=>isNum(x)?Number(x).toLocaleString('en-US',{minimumFractionDigits:n,maximumFractionDigits:n}):'—';
const sign=(x,n=2)=>isNum(x)?(x>0?'+':'')+num(x,n):'—';
const pct=(x,n=2)=>isNum(x)?sign(x,n)+'%':'—';
const tone=x=>x>0?'red':x<0?'green':'';
const amount=x=>!isNum(x)||!x?'—':x>=1e12?num(x/1e12)+'万亿':x>=1e8?num(x/1e8)+'亿':x>=1e4?num(x/1e4)+'万':num(x,0);
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let sid=0;
function spark(arr,delta) {
    if(!arr||arr.length<2)return '';
    const a=arr.filter(isNum), min=Math.min(...a),max=Math.max(...a),id='grad'+ ++sid,c=delta>=0?up:down;
    const pts=a.map((v,i)=> (i*120/(a.length-1)).toFixed(1)+','+(44-39*(v-min)/(max-min||1)).toFixed(1)).join(' ');
    return `<svg class="spark" viewBox="0 0 120 52" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1"><stop stop-color="${c}" stop-opacity=".24"/><stop offset="1" stop-color="${c}" stop-opacity=".01"/></linearGradient></defs><polygon points="0,52 ${pts} 120,52" fill="url(#${id})"/><polyline fill="none" points="${pts}" stroke="${c}" stroke-width="1.5" vector-effect="non-scaling-stroke" stroke-linejoin="round"/></svg>`;
}
function legend(lines) {
    return lines.map(([key,label,color,value])=>`<span class="legend" style="--ink:${color}">${esc(label)}${isNum(value)?' '+num(value):''}</span>`).join('');
}
function plot(el,rows,opt={}) {
    if(!el) return;
    if(!rows?.length){el.innerHTML='<div class="empty">暂无可用数据</div>';return}
    el.innerHTML='<canvas></canvas><div class="tooltip" hidden></div>';
    const cvs=el.firstChild, tip=el.lastChild, ctx=cvs.getContext('2d'), n=rows.length;
    const {candle,volume,intra,prev,unit='',columns,dual}=opt;
    const lines=opt.lines||[['close','价格',blue]], ref=intra&&prev>0?prev:null;
    let hover=-1,pin=-1;
    const marks=new Map((opt.marks||[]).map(p=>[p.index,p]));
    const dateOf=b=>String(b.time||b.date||'');
    const days=opt.calendar?rows.map(b=>Date.parse(dateOf(b).slice(0,10))/86400000):[];
    const span=days[n-1]-days[0];
    const calendar=opt.calendar&&span>0;
    const broken=(i,j)=>i!==j+1||(calendar&&days[i]-days[j]>(opt.breakDays||10));
    function draw(){
        const w=el.clientWidth,h=el.clientHeight,ratio=window.devicePixelRatio||1;
        if(w<1||h<1)return;
        cvs.width=Math.round(w*ratio);cvs.height=Math.round(h*ratio);
        ctx.scale(ratio,ratio);ctx.font='12px Arial, Microsoft YaHei';ctx.textBaseline='middle';ctx.lineJoin='round';
        const grid='#e5eaf1', muted='#8692a6';
        function label(str,x,y,align='left',color=muted){
            ctx.fillStyle=color;ctx.textAlign=align;ctx.fillText(str,x,y)
        }
        const axis=(v,d=opt.dp??2)=>num(v,Math.abs(v)>9999?0:d);
        function range(vals,zero=false) {
            if(!vals.length) return [0,1];
            let lo=Math.min(...vals),hi=Math.max(...vals),pad=(hi-lo)*.08||Math.max(Math.abs(lo)*.003,0.001);
            return [zero?Math.min(0,lo-pad):lo-pad,zero?Math.max(0,hi+pad):hi+pad];
        }
        let main=rows.flatMap(b=>[...(candle?[b.low,b.high]:[]),...lines.filter(l=>l[0]!==dual).map(l=>b[l[0]])]).filter(isNum);
        let [lo,hi]=range(main,columns&&!dual);
        let [lo2,hi2]=range(rows.map(r=>r[dual]).filter(isNum),!!columns);
        if(ref) {let m=Math.max(Math.abs(ref-lo),Math.abs(ref-hi));lo=ref-m;hi=ref+m}
        const peak=volume?Math.max(...rows.map(b=>b.volume||0),1):0;
        const wide=(...labels)=>Math.ceil(Math.max(...labels.map(s=>ctx.measureText(s).width)))+12;
        let left=wide(axis(lo),axis(hi),volume?amount(peak):'');
        let right=w-(ref?54:dual?Math.max(46,wide(axis(lo2),axis(hi2))):9);
        let top=10, bottom=h-27,base=volume?Math.round(bottom*.754):bottom;
        let width=right-left; if(width<=0)return;
        const count=intra&&opt.session?Math.max(242,n):n;
        const half=candle||columns?.length>0;
        const step=width/Math.max(1,count-(half?0:1));
        const x=i=>calendar?left+(days[i]-days[0])/span*width:left+(i+(half?.5:0))*step;
        if(opt.flow?.some(p=>p?.signal)){
            const pad=(hi-lo)*Math.min(.42,14/Math.max(32,base-top-26));
            lo-=pad;hi+=pad
        }
        const y=v=>base-(v-lo)*(base-top)/(hi-lo);
        const y2=v=>base-(v-lo2)*(base-top)/(hi2-lo2);
        const seg=(x1,y1,x2,y2,color=grid,sw=1,dash=[])=>{
            ctx.lineWidth=sw;ctx.strokeStyle=color;ctx.setLineDash(dash);
            ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.stroke();ctx.setLineDash([]);
        };
        const ticks=h<200?2:4;
        for(let i=0;i<=ticks;i++){
            let v=hi-(hi-lo)*i/ticks, yy=y(v);
            let c=ref?(i===ticks/2?muted:i>ticks/2?down:up):muted;
            label(axis(v),left-10,yy,'right',c);
            if(ref)label(pct((i===ticks/2?0:(v/ref-1)*100)),w-1,yy,'right',c);
            if(dual)label(axis(hi2-(hi2-lo2)*i/ticks),w,yy,'right');
            seg(left,yy,right,yy,ref&&i===ticks/2?'#aab5c8':grid,1,ref&&i===ticks/2?[4,4]:[3,3])
        }
        const t=n===1?0:width<135?1:w<430?2:4;
        for(let i=0;i<=t;i++){
            if(i===0&&t===1&&width<90)continue;
            const j=Math.round((n-1)*i/(t||1)), xx=left+width*i/(t||1);
            const dt=calendar?new Date((days[0]+Math.round(span*i/t))*86400000).toISOString().slice(0,10):dateOf(rows[j]);
            const text=intra&&opt.session?['09:30','10:30',w<470?'11:30':'11:30 / 13:00','14:00','15:00'][4*i/(t||1)]:
              intra?dt.slice(11,16):opt.seconds?dt.slice(-8):span>365?dt.slice(0,7).replace('-','/'):dt.length>=10?(opt.long?dt.slice(2,7).replace('-','/'):dt.slice(5).replace('-','/')):dt;
            label(text,xx,bottom+18,i===0?'left':i===t?'right':'center');
            if(i&&i<t)seg(xx,top,xx,bottom,'#ecf0f6',1,[3,3])
        }
        if(volume){
            const compact=bottom-base<34;
            const barTop=base+(compact?8:16);
            seg(left,barTop-2,right,barTop-2);seg(left,bottom,right,bottom);
            label(amount(peak),left-10,compact?bottom-3:base+17,'right');
            if(!compact)label('0',left-10,bottom,'right');
            rows.forEach((b,i)=>{
                const bh=Math.max(0,bottom-barTop)*(b.volume||0)/peak;
                ctx.fillStyle=b.close>=(candle?b.open:rows[i-1]?.close??b.open)?'#ef7782':'#48bf9f';
                ctx.fillRect(x(i)-Math.max(1,step*.72)/2,bottom-bh,Math.max(1,step*.72),bh)
            })
        }
        if(candle)rows.forEach((b,i)=>{
            let c=b.close>=b.open?up:down,bw=Math.max(1,step*.68);
            seg(x(i),y(b.low),x(i),y(b.high),c,1.1);
            ctx.fillStyle=c;ctx.fillRect(x(i)-bw/2,y(Math.max(b.close,b.open)),bw,Math.max(1,Math.abs(y(b.open)-y(b.close))))
        });
        lines.forEach(([key,,color],idx)=>{
            const yy=key===dual?y2:y, pts=rows.map((b,i)=>[i,b[key]]).filter(p=>isNum(p[1]));
            if(!pts.length)return;
            if(key===columns) {
                seg(left,yy(0),right,yy(0),'#bbc6d8');
                for(const [i,v] of pts){
                    ctx.fillStyle=v>=0?'#f38f99':'#6acdb2';
                    const bw=Math.min(28,Math.max(.8,step*.68));
                    ctx.fillRect(x(i)-bw/2,yy(0),bw,yy(v)-yy(0))
                }
                return
            }
            const path=new Path2D();
            let gap=false;
            pts.forEach(([i,v],p)=>{
                if(p&&!broken(i,pts[p-1][0]))path.lineTo(x(i),yy(v));
                else {
                    if(p)gap=true;
                    path.moveTo(x(i),yy(v));
                    if(!pts[p+1]||broken(pts[p+1][0],i)){
                        ctx.fillStyle=color;ctx.beginPath();ctx.arc(x(i),yy(v),2.5,0,7);ctx.fill()
                    }
                }
            });
            if(!gap&&!candle&&!idx&&opt.area!==false&&pts.length===n) {
                let grad=ctx.createLinearGradient(0,top,0,base);grad.addColorStop(0,color+'39');grad.addColorStop(1,color+'03');
                const fill=new Path2D(path);fill.lineTo(x(n-1),base);fill.lineTo(x(0),base);fill.closePath();
                ctx.fillStyle=grad;ctx.fill(fill)
            }
            ctx.lineWidth=candle?1.4:idx?1.65:1.9;ctx.strokeStyle=color;ctx.stroke(path);
            if(!candle&&(!idx||pts.length===1)){
                const [i,v]=pts[pts.length-1];ctx.fillStyle=color;ctx.beginPath();ctx.arc(x(i),yy(v),3.2,0,7);ctx.fill()
            }
        });
        if(candle&&opt.flow){
            ctx.save();
            ctx.font='bold '+(h<180?10:12)+'px Arial';
            ctx.textAlign='center';ctx.lineWidth=3;ctx.strokeStyle='#fff';
            let nearby={};
            opt.flow.forEach((p,i)=>{
                if(!p?.signal)return;
                const buy=p.signal==='B',xx=x(i),sgn=buy?1:-1;
                let yy=y(buy?rows[i].low:rows[i].high)+sgn*(h<180?7:10);
                const prev=nearby[p.signal];
                if(prev&&xx-prev.x<10&&Math.abs(yy-prev.y)<11)
                    yy=prev.y+sgn*12;
                yy=Math.max(7,Math.min(base+4,yy));
                nearby[p.signal]={x:xx,y:yy};
                ctx.strokeText(p.signal,xx,yy);
                label(p.signal,xx,yy,'center',buy?up:down)
            });
            ctx.restore()
        }
        for(const [i,p] of marks){
            if(!rows[i])continue;
            ctx.beginPath();ctx.arc(x(i),y(rows[i].close),h<180?4:5.5,0,Math.PI*2);
            ctx.fillStyle=p.side==='in'?up:down;ctx.fill();
            ctx.strokeStyle='#fff';ctx.lineWidth=1.6;ctx.stroke()
        }
        if(pin>=0)hover=x(pin);
        if(hover>=0){
            let i=Math.max(0,Math.min(n-1,Math.round((hover-left)/step-(half?.5:0))));
            if(calendar){
                let a=0,b=n-1;
                while(a<b){const mid=(a+b)>>1;if(x(mid)<hover)a=mid+1;else b=mid}
                i=a&&Math.abs(x(a-1)-hover)<Math.abs(x(a)-hover)?a-1:a
            }
            const b=rows[i];
            const v=candle?b.close:b[lines[0][0]];
            seg(x(i),top,x(i),bottom,'#8195b5',1,[4,3]);
            if(isNum(v)){
                seg(left,y(v),right,y(v),'#8195b5',1,[4,3]);
                ctx.beginPath();ctx.arc(x(i),y(v),4,0,7);ctx.fillStyle=marks.has(i)?(marks.get(i).side==='in'?up:down):blue;ctx.fill()
            }
            let fields=[...(candle?[['open','开盘'],['high','最高'],['low','最低'],['close','收盘']]:[]),...lines,
                        ...(volume?[['volume','成交量'],['amount','成交额']]:[])];
            tip.innerHTML='<b>'+esc(dateOf(b))+'</b>'+fields.filter(([k])=>isNum(b[k])).map(([k,name])=>`<div>${esc(name)} <strong>${['amount','volume'].includes(k)?amount(b[k]):num(b[k],opt.dp??2)}${k===lines[0]?.[0]?esc(unit):''}</strong></div>`).join('');
            const hit=marks.get(i);
            if(hit)tip.innerHTML+=`<div class="${hit.side==='in'?'red':'green'}">● 疑似${hit.side==='in'?'进场':'离场'} · ${num(hit.multiple)} 倍量</div>`;
            const point=opt.flow?.[i];
            if(point){
                const mark=point.signal==='B'?'<b class="red">B 疑似流入</b>':point.signal==='S'?'<b class="green">S 疑似流出</b>':'';
                tip.innerHTML+=mark+'<div>资金压力 <strong>'+sign(point.value)+'</strong></div><div>量比 <strong>'+num(point.ratio)+'</strong></div>'
            }
            if(!isNum(v))tip.innerHTML+='<div>当日数据缺失</div>';
            tip.hidden=false;tip.style.left=Math.max(0,Math.min(w-tip.offsetWidth,x(i)>w*.52?x(i)-tip.offsetWidth-12:x(i)+12))+'px';
        } else tip.hidden=true;
    }
    if(opt.marks)el._pinMinute=time=>{
        pin=rows.findIndex(b=>b.time.slice(0,16)===time);
        if(pin<0)return false;
        draw();return true
    };
    cvs.onpointermove=e=>{pin=-1;hover=e.clientX-cvs.getBoundingClientRect().left;draw()};
    cvs.onpointerleave=()=>{pin=-1;hover=-1;draw()};
    el._draw=draw;resizeChart.observe(el);draw()
}
const resizeChart=new ResizeObserver(entries=>entries.forEach(e=>{if(e.target.isConnected)e.target._draw?.();else resizeChart.unobserve(e.target)}));
