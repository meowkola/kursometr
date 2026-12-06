"use strict";
const $ = id => document.getElementById(id);
const pairs = {
  "USD/RUB": {name:"Доллар США", symbol:"$", unit:"₽", main:"cbr"},
  "EUR/RUB": {name:"Евро", symbol:"€", unit:"₽", main:"cbr"},
  "EUR/USD": {name:"Кросс-курс EUR/USD", symbol:"€", unit:"$", main:"yahoo"},
  "USDT/RUB": {name:"Tether", symbol:"₮", unit:"₽", main:"royal"}
};
const sources = {
  cbr:{name:"Банк России",color:"#2855bd"}, yahoo:{name:"Yahoo Finance",color:"#a34e20"},
  buy:{name:"ProFX · покупка",color:"#127a70"}, sell:{name:"ProFX · продажа",color:"#874a96"},
  royal:{name:"Royal",color:"#126f78"}, rbc:{name:"Фьючерсы РБК",color:"#575735"}
};
const state = {pair:"USD/RUB", days:30, data:null, hidden:new Set(), revision:0, chart:null};
const dayMs = 86400000;
const epoch = day => Date.parse(day+"T12:00:00Z");
const formatDate = (day, opts={day:"numeric",month:"short"}) =>
  new Intl.DateTimeFormat("ru-RU",{...opts,timeZone:"Europe/Moscow"}).format(new Date(epoch(day)));
const price = (value,pair=state.pair) => Number(value).toLocaleString("ru-RU",{
  minimumFractionDigits:pair==="EUR/USD"?4:2,maximumFractionDigits:4
});
const quoteDay = row => formatDate(row.day);
const unitFor = pair => pairs[pair].unit;
const sourceId = key => key.split(":")[0];
const sourceKeys = () => Object.keys(state.data.series).filter(key=>state.data.series[key][0]===state.pair);
const shown = key => !state.hidden.has(key);
const svg = (tag, attrs, parent, content) => {
  const el = document.createElementNS("http://www.w3.org/2000/svg",tag);
  for (const [k,v] of Object.entries(attrs)) el.setAttribute(k,String(v));
  if (content!==undefined) el.textContent=content;
  parent.append(el); return el;
};
const button = (label, pressed, handler) => {
  const el=document.createElement("button");
  el.type="button"; el.textContent=label; el.setAttribute("aria-pressed",String(pressed));
  el.addEventListener("click",handler); return el;
};
for (const pair of Object.keys(pairs)) {
  const el=button(pair.replace("/"," / "),pair===state.pair,()=>{
    state.pair=pair;
    for (const b of $("pairs").children) b.setAttribute("aria-pressed",String(b.dataset.pair===pair));
    if(state.data){renderLead();renderLegend();renderChart();renderMetrics();renderTable();}
  });
  el.dataset.pair=pair; $("pairs").append(el);
}
for (const b of $("periods").children) b.onclick=()=>load(Number(b.dataset.days));
async function load(days=state.days) {
  const rev=++state.revision;
  try {
    const res=await fetch("/api/dashboard?days="+days,{cache:"no-store"});
    if(!res.ok) throw Error();
    const data=await res.json();
    if(rev!==state.revision) return;
    state.data=data;state.days=days;
    for (const b of $("periods").children) b.setAttribute("aria-pressed",String(Number(b.dataset.days)===days));
    $("load-error").hidden=true;
    renderCollectionStatus();renderLead();renderLegend();renderChart();renderMetrics();renderTable();
  } catch {
    if(rev!==state.revision) return;
    $("load-error").textContent="Связь с сервисом прервалась. Обновить данные";
    $("load-error").hidden=false;
    $("load-error").replaceChildren(document.createTextNode("Связь с сервисом прервалась. "),
      button("Повторить загрузку",false,()=>load(days)));
    if(!state.data) $("collect-status").textContent="Данные недоступны";
  }
}
function renderCollectionStatus() {
  const {today,runs,schedule,provider_count}=state.data;
  $("table-date").textContent="На "+formatDate(today,{day:"numeric",month:"short",year:"numeric"});
  $("schedule").textContent="Ежедневно в "+schedule+" МСК";
  const count=runs.filter(r=>r.state==="ok").length;
  const busy=runs.some(r=>r.state==="running");
  const last=runs.map(r=>r.touched).sort().at(-1);
  const clock=last&&new Date(last).toLocaleTimeString("ru-RU",{hour:"2-digit",minute:"2-digit",timeZone:"Europe/Moscow"});
  $("collect-status").textContent=count===provider_count?"Собрано в "+clock+" МСК":busy?"Идёт сбор":runs.length?"Собрано источников: "+count+" из "+provider_count:"Ожидаем сбор";
}
function renderLead() {
  const pair=state.pair, meta=pairs[pair], key=meta.main+":"+pair, item=state.data.latest[key];
  $("pair-name").textContent=meta.name;$("note-symbol").textContent=meta.symbol;
  $("note-source").textContent=sources[meta.main].name;$("unit").textContent=meta.unit;
  $("lead").textContent=item?price(item.value):"—";
  $("note-foot").textContent=item?"Котировка за "+formatDate(item.day,{day:"numeric",month:"long"}):"Котировка пока не поступила";
  const prev=item&&state.data.history.filter(r=>r.series===key&&r.day<item.day).at(-1);
  if(prev){
    const diff=item.value-prev.value;
    const pct=Math.abs(diff/prev.value*100).toLocaleString("ru-RU",{minimumFractionDigits:2,maximumFractionDigits:2});
    $("move").textContent=(diff>0?"↑ +":diff<0?"↓ −":"")+pct+"% к "+formatDate(prev.day);
  }else $("move").textContent="";
  drawEngraving();
}
function drawEngraving(){
  const canvas=$("engraving"), box=canvas.getBoundingClientRect();
  if(!box.width||!box.height) return;
  const ratio=window.devicePixelRatio||1,w=box.width,h=box.height;
  canvas.width=Math.round(w*ratio);canvas.height=Math.round(h*ratio);
  const ctx=canvas.getContext("2d");ctx.scale(ratio,ratio);
  const cx=w*.92,cy=h*.94,r=Math.max(h*.96,w*.34);
  for(let n=0;n<60;n++){
    const k=n/60;ctx.beginPath();
    for(let j=0;j<=620;j++){
      const a=j/620*Math.PI*2, rad=r*(.34+.67*k+.115*Math.cos(9*a+2.7*k)+.065*Math.cos(17*a-5*k));
      const x=cx+1.3*rad*Math.cos(a-.4),y=cy+rad*Math.sin(a-.4);
      if(j===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);
    }
    ctx.strokeStyle=n%5===0?"rgba(165,210,255,.55)":"rgba(125,175,234,.36)";
    ctx.lineWidth=n%5===0?.83:.57;ctx.stroke();
  }
}
function renderLegend(){
  $("legend").replaceChildren();
  for(const key of sourceKeys()){
    const s=sources[sourceId(key)];
    const el=button(s.name,shown(key),()=>{
      if(shown(key))state.hidden.add(key);else state.hidden.delete(key);
      el.setAttribute("aria-pressed",String(shown(key)));renderChart();
    });
    const mark=document.createElement("i");mark.className="swatch";mark.style.setProperty("--series",s.color);
    el.prepend(mark);$("legend").append(el);
  }
}
function renderChart(){
  const plot=$("plot"), data=state.data, keys=sourceKeys().filter(shown);
  const w=plot.clientWidth,h=plot.clientHeight;
  if(!w||!h) return;
  $("tip").hidden=true;state.chart=null;plot.replaceChildren();
  $("window").textContent=formatDate(data.start)+" — "+formatDate(data.today)+"  /  "+unitFor(state.pair)+" за 1 "+state.pair.split("/")[0];
  const rows=data.history.filter(r=>keys.includes(r.series));
  if(!rows.length){
    const el=document.createElement("div");el.className="plot-empty";el.textContent=keys.length?"За этот период котировок пока нет":"Выберите источник под графиком";
    plot.append(el);return;
  }
  const left=w<440?48:55,right=12,top=12,bottom=24,iw=w-left-right,ih=h-top-bottom;
  const start=epoch(data.start),end=epoch(data.today),span=Math.max(dayMs,end-start);
  const values=rows.map(r=>r.value),min=Math.min(...values),max=Math.max(...values);
  const pad=Math.max((max-min)*.10,Math.abs(max)*.00065);
  const low=min-pad,high=max+pad;
  const x=day=>left+(epoch(day)-start)/span*iw, y=v=>top+(high-v)/(high-low)*ih;
  const image=svg("svg",{viewBox:"0 0 "+w+" "+h,class:"plot-image","aria-hidden":true},plot);
  for(let i=0;i<5;i++){
    const v=high-(high-low)*i/4,py=y(v);
    svg("line",{x1:left,x2:w-right,y1:py,y2:py,stroke:"#dfe5eb","stroke-dasharray":"3 4"},image);
    svg("text",{x:left-7,y:py+4,"text-anchor":"end",class:"axis"},image,
      v.toLocaleString("ru-RU",{maximumFractionDigits:state.pair==="EUR/USD"?4:2}));
  }
  const ticks=w<460?3:5;
  for(let i=0;i<ticks;i++){
    const day=new Date(start+Math.round((end-start)/dayMs*i/(ticks-1))*dayMs).toISOString().slice(0,10);
    svg("text",{x:x(day),y:h-3,"text-anchor":i===0?"start":i===ticks-1?"end":"middle",class:"axis"},image,formatDate(day));
  }
  for(const key of keys){
    const points=rows.filter(r=>r.series===key);
    if(!points.length)continue;
    const color=sources[sourceId(key)].color;
    let path="",previous=null;
    for(const pt of points){
      const gap=previous&&(epoch(pt.day)-epoch(previous.day))/dayMs;
      path+=(previous&&gap<=5?"L":"M")+x(pt.day).toFixed(2)+" "+y(pt.value).toFixed(2)+" ";
      previous=pt;
    }
    svg("path",{d:path,stroke:color,"stroke-width":2.05,"stroke-linejoin":"round","stroke-linecap":"round",fill:"none"},image);
    for(const pt of points)svg("circle",{cx:x(pt.day),cy:y(pt.value),r:points.length<3?2.8:1.55,fill:color},image);
  }
  const marker=svg("g",{visibility:"hidden"},image);
  const dates=[...new Set(rows.map(r=>r.day))].sort();
  state.chart={marker,dates,rows,x,y,w,top,ih,index:-1};
}
function highlight(index){
  const g=state.chart;if(!g)return;
  const i=Math.max(0,Math.min(index,g.dates.length-1));g.index=i;
  const day=g.dates[i],px=g.x(day),tip=$("tip");
  g.marker.setAttribute("visibility","visible");g.marker.replaceChildren();
  svg("line",{x1:px,x2:px,y1:g.top,y2:g.top+g.ih,class:"cross"},g.marker);
  const head=document.createElement("strong");head.textContent=formatDate(day,{day:"numeric",month:"long"});
  tip.replaceChildren(head);
  for(const r of g.rows.filter(r=>r.day===day)){
    const src=sources[sourceId(r.series)];
    svg("circle",{cx:px,cy:g.y(r.value),r:3.8,fill:src.color,stroke:"white","stroke-width":1.5},g.marker);
    const row=document.createElement("div"),name=document.createElement("span"),v=document.createElement("b");
    name.textContent=src.name;v.textContent=price(r.value);row.append(name,v);tip.append(row);
  }
  tip.hidden=false;tip.style.left=Math.max(0,Math.min(g.w-tip.offsetWidth,px<g.w*.52?px+10:px-tip.offsetWidth-10))+"px";tip.style.top="4px";
  $("plot-readout").textContent=tip.innerText;
}
function hideTip(){if(state.chart)state.chart.marker.setAttribute("visibility","hidden");$("tip").hidden=true;}
function renderMetrics(){
  const {pair,data}=state,source=pairs[pair].main, unit=unitFor(pair);
  const points=data.history.filter(r=>r.series===source+":"+pair);
  const min=points.length?points.reduce((a,b)=>a.value<=b.value?a:b):null;
  const max=points.length?points.reduce((a,b)=>a.value>=b.value?a:b):null;
  const list=$("metrics");list.replaceChildren();
  function metric(label,value,detail){
    const el=document.createElement("div"),title=document.createElement("span"),v=document.createElement("strong"),note=document.createElement("small");
    title.textContent=label;v.textContent=value;note.textContent=detail;el.append(title,v,note);list.append(el);
  }
  for(const [label,r] of [["Минимум за период",min],["Максимум за период",max]]){
    metric(label,r?price(r.value)+" "+unit:"—",sources[source].name+(r?" · "+quoteDay(r):""));
  }
  const buy=data.latest["buy:"+pair],sell=data.latest["sell:"+pair];
  if(source==="cbr"){
    const same=buy&&sell&&buy.stamp===sell.stamp;
    metric("Спред ProFX",same?price(sell.value-buy.value)+" "+unit:"—",same?"Продажа − покупка · "+quoteDay(sell):"Нет парной котировки");
  } else {
    const first=points[0],last=points.at(-1),change=first&&last?last.value-first.value:0;
    metric("Изменение за период",points.length>1?(change>0?"+":"")+price(change)+" "+unit:"—",
      points.length>1?quoteDay(first)+" — "+quoteDay(last):"Нужны две котировки");
  }
}
$("plot").addEventListener("pointermove",e=>{
  const g=state.chart;if(!g)return;const px=e.clientX-$("plot").getBoundingClientRect().left;
  let pick=0;for(let i=1;i<g.dates.length;i++)if(Math.abs(px-g.x(g.dates[i]))<Math.abs(px-g.x(g.dates[pick])))pick=i;
  highlight(pick);
});
$("plot").addEventListener("pointerleave",hideTip);$("plot").addEventListener("blur",hideTip);
$("plot").addEventListener("keydown",e=>{
  const g=state.chart;if(!g)return;
  if(e.key==="Escape")return hideTip();
  if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;
  e.preventDefault();highlight(e.key==="Home"?0:e.key==="End"?g.dates.length-1:g.index<0?(e.key==="ArrowLeft"?g.dates.length-1:0):g.index+(e.key==="ArrowRight"?1:-1));
});
function renderTable(){
  const data=state.data, surface=document.createElement("div");surface.className="table-surface";
  surface.tabIndex=0;surface.setAttribute("role","region");surface.setAttribute("aria-label","Котировки по источникам. Таблицу можно прокрутить горизонтально.");
  const t=document.createElement("table"),head=t.createTHead().insertRow(),body=t.createTBody();
  for(const label of ["Источник",...Object.keys(pairs)]){
    const th=document.createElement("th");th.scope="col";th.textContent=label;head.append(th);
    if(label!=="Источник"&&label!==state.pair)th.className="other-pair";
  }
  for(const [code,s] of Object.entries(sources)){
    const tr=body.insertRow(),th=document.createElement("th");th.scope="row";th.textContent=s.name;
    const k=document.createElement("i");k.className="table-key";k.style.setProperty("--series",s.color);th.prepend(k);tr.append(th);
    for(const pair of Object.keys(pairs)){
      const key=code+":"+pair,r=data.latest[key],td=tr.insertCell();
      if(pair!==state.pair)td.classList.add("other-pair");
      if(pair===state.pair&&!data.series[key])tr.classList.add("other-pair");
      if(!r){td.classList.add("absent");td.textContent=data.series[key]?"Нет данных":"—";continue;}
      td.append(document.createTextNode(price(r.value,pair)));
      const stamp=document.createElement("small");stamp.textContent=quoteDay(r);td.append(stamp);
      const basis=r.kind==="cross"?(code==="rbc"?"EURRUBF ÷ USDRUBF. ":"EUR/RUB ÷ USD/RUB. "):"";
      td.title=basis+(code==="rbc"?"Дата наблюдения: ":"Дата котировки: ")+quoteDay(r)+(r.collected?" · Сбор: "+new Date(r.collected).toLocaleTimeString("ru-RU",{hour:"2-digit",minute:"2-digit",timeZone:"Europe/Moscow"})+" МСК":" · Архив источника");
    }
  }
  surface.append(t);$("table-wrap").replaceChildren(surface);
  $("asof").textContent="EUR/USD у ЦБ рассчитывается как EUR/RUB ÷ USD/RUB на одну дату, у РБК — как EURRUBF ÷ USDRUBF за один сбор. Yahoo публикует EUR/USD напрямую. Под фьючерсами указана дата наблюдения, под остальными курсами — дата источника.";
}
new ResizeObserver(()=>{if(state.data){renderChart();drawEngraving();}}).observe($("plot"));
load();setInterval(()=>{if(!document.hidden)load();},60000);
