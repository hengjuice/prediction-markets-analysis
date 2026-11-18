import { useEffect, useRef, useState } from "react";
import { api, type DiscoveryMarket, type HistoryRange, type MarketPriceHistory } from "../api/client";
import "./MarketHistoryChart.css";

const RANGES: [HistoryRange,string][] = [["1h","1H"],["6h","6H"],["1d","1D"],["1w","1W"],["1m","1M"],["max","All"]];
const WIDTH=800,HEIGHT=260,LEFT=48,RIGHT=20,TOP=15,BOTTOM=34;
const pct=(p:number)=>`${(p*100).toFixed(1)}%`;

export default function MarketHistoryChart({markets,marketId,onMarketChange}:{markets:DiscoveryMarket[];marketId:string;onMarketChange:(id:string)=>void}) {
  const primary=markets.reduce((best,m)=>(m.volume_24hr??m.volume??0)>(best.volume_24hr??best.volume??0)?m:best,markets[0]);
  const market=markets.find(m=>m.id===marketId) ?? primary;
  const plotRef=useRef<HTMLDivElement>(null);
  const [plotWidth,setPlotWidth]=useState(WIDTH);
  useEffect(()=>{
    if(!plotRef.current||typeof ResizeObserver==="undefined")return;
    const observer=new ResizeObserver(entries=>setPlotWidth(Math.max(260,Math.round(entries[0].contentRect.width))));
    observer.observe(plotRef.current);
    return()=>observer.disconnect();
  },[]);
  const [choice,setChoice]=useState<{market:string;index:number}|null>(null);
  const index=choice?.market===market?.id ? choice.index : 0;
  const outcome=market?.outcomes[index] ?? market?.outcomes[0];
  const [range,setRange]=useState<HistoryRange>("1d");
  const signature=`${outcome?.token_id ?? ""}|${range}`;
  const [state,setState]=useState<{signature:string;data:MarketPriceHistory}|null>(null);
  const [error,setError]=useState<{signature:string;message:string}|null>(null);
  const [retry,setRetry]=useState(0);
  const [hover,setHover]=useState<{signature:string;index:number}|null>(null);
  useEffect(()=>{
    if(!outcome?.token_id)return;
    const token=outcome.token_id;
    const controller=new AbortController();
    let timer:ReturnType<typeof setTimeout>;
    async function load(){
      try{const data=await api.polymarketHistory(token,range,controller.signal);if(!controller.signal.aborted){setState({signature,data});setError(null);}}
      catch{if(!controller.signal.aborted)setError({signature,message:"Price history could not refresh. Please retry."});}
      finally{if(!controller.signal.aborted)timer=setTimeout(load,30000);}
    }
    void load();return()=>{controller.abort();clearTimeout(timer);};
  },[outcome?.token_id,range,signature,retry]);
  const data=state?.signature===signature ? state.data : null;
  const currentError=error?.signature===signature ? error.message : null;
  const points=data?.history ?? [];
  const first=points[0],last=points[points.length-1];
  const active=hover?.signature===signature ? points[Math.min(hover.index,points.length-1)] : last;
  const start=data?.start || first?.t || 0;
  const end=Math.max(data?.end ?? 1,start+1);
  const x=(t:number)=>LEFT+(t-start)/(end-start)*(plotWidth-LEFT-RIGHT);
  const y=(p:number)=>TOP+(1-p)*(HEIGHT-TOP-BOTTOM);
  const path=points.map((p,i)=>`${i===0||p.t-points[i-1].t>(data?.resolution_minutes??1)*180 ? "M" : "L"}${x(p.t).toFixed(2)},${y(p.p).toFixed(2)}`).join(" ");
  const delta=first&&last ? (last.p-first.p)*100 : null;
  function nearest(time:number){
    let lo=0,hi=points.length-1;
    while(lo<hi){const mid=Math.floor((lo+hi)/2);if(points[mid].t<time)lo=mid+1;else hi=mid;}
    const previous=Math.max(0,lo-1);
    return points[lo]&&Math.abs(points[previous].t-time)<Math.abs(points[lo].t-time) ? previous : lo;
  }
  function inspect(clientX:number,element:SVGSVGElement){
    if(!points.length)return;
    const rect=element.getBoundingClientRect();
    const ratio=Math.max(0,Math.min(1,((clientX-rect.left)/rect.width*plotWidth-LEFT)/(plotWidth-LEFT-RIGHT)));
    setHover({signature,index:nearest(start+ratio*(end-start))});
  }
  function date(stamp:number){return new Date(stamp*1000).toLocaleString(undefined,{month:"short",day:"numeric",...(end-start<=86400 ? {hour:"numeric",minute:"2-digit"} : {})});}
  return <section className="price-history" aria-label="Market price history">
    <div className="price-history-heading"><div><span className="price-history-eyebrow">Price history</span><h4>{market?.label ?? "Market"}</h4></div>
      {markets.length>1&&<label><span className="sr-only">Chart market</span><select aria-label="Chart market" value={market?.id??""} onChange={e=>onMarketChange(e.target.value)}>{markets.map(m=><option key={m.id} value={m.id}>{m.label===m.question ? m.label : `${m.label} · ${m.question}`}</option>)}</select></label>}
    </div>
    <div className="price-history-controls"><div className="price-history-outcomes" aria-label="Chart outcome">{market?.outcomes.map((o,i)=><button key={`${o.outcome}-${i}`} className={index===i ? "active" : ""} aria-pressed={index===i} onClick={()=>setChoice({market:market.id,index:i})}>{o.outcome}</button>)}</div>
      <div className="price-history-ranges" aria-label="Chart time range">{RANGES.map(([id,label])=><button key={id} className={range===id ? "active" : ""} aria-pressed={range===id} onClick={()=>setRange(id)}>{label}</button>)}</div></div>
    <div className="price-history-value"><strong>{active ? pct(active.p) : "—"}</strong><div>{active ? <span>{new Date(active.t*1000).toLocaleString()}</span> : <span>{outcome?.outcome ?? "Outcome"} price</span>}
      {delta!=null&&<span className={delta>=0 ? "pos" : "neg"}>{delta>=0?"+":""}{delta.toFixed(1)} pp over available history</span>}</div></div>
    {currentError&&<p className="inline-error" role="status">{currentError}{data ? " Showing the last fetched history." : ""} <button className="btn btn-small" onClick={()=>setRetry(n=>n+1)}>Retry</button></p>}
    <div className="price-history-canvas" ref={plotRef}>{!outcome?.token_id ? <div className="price-history-empty">Price history is unavailable for this token format.</div> : !data ?
      <div className="price-history-empty" role="status">{currentError ? "History unavailable" : "Loading price history…"}</div> : !points.length ?
      <div className="price-history-empty">No historical prices available for this outcome in the selected range. Try a longer range.</div> :
      <svg viewBox={`0 0 ${plotWidth} ${HEIGHT}`} className="price-history-plot" role="img" tabIndex={0} aria-label={`${outcome.outcome} price history. ${points.length} samples. Use left and right arrow keys to inspect prices.`}
        onPointerMove={e=>inspect(e.clientX,e.currentTarget)} onPointerDown={e=>inspect(e.clientX,e.currentTarget)} onPointerLeave={()=>setHover(null)}
        onKeyDown={e=>{if(e.key==="ArrowRight"||e.key==="ArrowLeft"){e.preventDefault();const old=hover?.signature===signature ? hover.index : points.length-1;setHover({signature,index:Math.max(0,Math.min(points.length-1,old+(e.key==="ArrowRight"?1:-1)))});}else if(e.key==="Home"||e.key==="End"){e.preventDefault();setHover({signature,index:e.key==="Home"?0:points.length-1});}}}>
        <title>{outcome.outcome} probability history</title>
        {[0,.25,.5,.75,1].map(p=><g key={p}><line x1={LEFT} x2={plotWidth-RIGHT} y1={y(p)} y2={y(p)} className="price-history-grid"/><text x={LEFT-10} y={y(p)+4} textAnchor="end">{p*100}%</text></g>)}
        {(plotWidth<450 ? [0,1] : [0,.5,1]).map((fraction,i)=><text key={i} x={x(start+(end-start)*fraction)} y={HEIGHT-7} textAnchor={fraction===0?"start":fraction===1?"end":"middle"}>{date(start+(end-start)*fraction)}</text>)}
        <path d={path} fill="none" className="price-history-line"/>
        {active&&<g><line x1={x(active.t)} x2={x(active.t)} y1={TOP} y2={HEIGHT-BOTTOM} className="price-history-crosshair"/><circle cx={x(active.t)} cy={y(active.p)} r={4} className="price-history-point"/></g>}
      </svg>}</div>
    <p className="price-history-caption">Polymarket historical outcome prices · Times shown in your local timezone.{data ? ` ${data.resolution_minutes}-minute sampling · ${points.length} samples. Refreshes every 30 seconds.` : ""} Missing history is not synthesized.</p>
  </section>;
}
