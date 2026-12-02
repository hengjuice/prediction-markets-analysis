import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api, type MarketOutcome, type MarketSummary, type DiscoveryEvent, type DiscoveryMarket, type DiscoveryPage } from "../api/client";
import { useDialog } from "../hooks/useDialog";
import "./PolymarketBrowser.css";
import { useDiscoveryPrices, usePageVisible } from "../hooks/useDiscoveryPrices";
import FlashValue from "./FlashValue";
import MarketHistoryChart from "./MarketHistoryChart";

const usd = (n: number | null | undefined) => n == null ? "—" : `$${new Intl.NumberFormat("en-US", {notation:"compact", maximumFractionDigits:1}).format(n)}`;
const cents = (p: number | null) => p == null ? "—" : `${Number((p*100).toFixed(1))}¢`;
const probability = (p: number | null) => p == null ? "—" : `${Math.round(p*100)}%`;
type SelectOutcome = (market: MarketSummary, outcome: MarketOutcome) => void;

function OutcomeButtons({market,onSelect,onWatch}:{market:DiscoveryMarket;onSelect:SelectOutcome;onWatch:(market:DiscoveryMarket,outcome:MarketOutcome)=>void}) {
  return <div className="discovery-outcome-buttons">{market.outcomes.map((outcome,index) => <div className="discovery-outcome-action" key={`${outcome.outcome}-${index}`}>
    <button className={`discovery-price ${index===0 ? "affirmative" : "negative"}`} disabled={!market.tradable || outcome.price==null}
      title={market.trade_warning ?? `Open ${outcome.outcome} order ticket`}
      onClick={()=>onSelect(market,outcome)}>{outcome.outcome}<strong title={`${outcome.price_source??"estimate"} · ${outcome.price_basis??"browse estimate"}${outcome.price_updated_at?` · ${new Date(outcome.price_updated_at).toLocaleTimeString()}`:" · waiting for current quote"}`}><FlashValue value={outcome.price==null?null:outcome.price*100} digits={1}>{cents(outcome.price)}</FlashValue>{(!outcome.price_source||outcome.price_source==="estimate"||outcome.price_source==="stale")&&<small className="discovery-price-age">{outcome.price_source==="stale"?"Stale":"Estimate"}</small>}</strong></button>
    {outcome.token_id && <button className="discovery-watch" aria-label={`Watch ${market.label}: ${outcome.outcome}`} title="Add outcome to watchlist" onClick={()=>onWatch(market,outcome)}>☆</button>}
  </div>)}</div>;
}

function EventDetail({id,active,onClose,onSelect,onWatch}:{id:string;active:boolean;onClose:()=>void;onSelect:SelectOutcome;onWatch:(m:DiscoveryMarket,o:MarketOutcome)=>void}) {
  const ref=useDialog(onClose,false);
  const [event,setEvent]=useState<DiscoveryEvent|null>(null);
  const [error,setError]=useState<string|null>(null);
  const [filter,setFilter]=useState("");
  const [chartMarketId,setChartMarketId]=useState("");
  const [visible,setVisible]=useState(30);
  const filtered=event?.markets.filter(m=>`${m.label} ${m.question}`.toLowerCase().includes(filter.toLowerCase())) ?? [];
  const displayed=filtered.slice(0,visible);
  const live=useDiscoveryPrices(displayed,active);
  useEffect(()=>{
    if(!active)return;
    const controller=new AbortController();let timer:ReturnType<typeof setTimeout>;let running=false;
    async function load(){
      if(running||controller.signal.aborted)return;running=true;
      try{const next=await api.polymarketEvent(id,controller.signal);if(!controller.signal.aborted){setEvent(next);setError(null);}}
      catch{if(!controller.signal.aborted)setError("Event details could not refresh. Showing the last available details and retrying automatically.");}
      finally{running=false;if(!controller.signal.aborted)timer=setTimeout(load,15000);}
    }
    const focus=()=>{clearTimeout(timer);void load();};window.addEventListener("focus",focus);
    void load();return()=>{controller.abort();clearTimeout(timer);window.removeEventListener("focus",focus);};
  },[id,active]);
  return <div className="modal-backdrop"><div className="modal discovery-detail" role="dialog" aria-modal="true" aria-label="Polymarket event details" tabIndex={-1} ref={ref}>
    <div className="discovery-detail-heading"><span className="discovery-source">Polymarket · Event details</span><button className="btn btn-small" onClick={onClose}>Close</button></div>
    {error && <p className="inline-error">{error}</p>}{!event ? <p>Loading event…</p> : <>
      <p className="discovery-price-status" role="status">{live.status}</p>
      <h3>{event.title}</h3><p>{usd(event.volume)} volume · {usd(event.liquidity)} liquidity</p>
      <MarketHistoryChart markets={event.markets} marketId={chartMarketId} onMarketChange={setChartMarketId}/>
      {event.markets.length>8&&<label className="discovery-detail-search">Find a market in this event<input value={filter} onChange={e=>{setFilter(e.target.value);setVisible(30);}} placeholder="Search outcomes, players, lines…"/></label>}
      <div className="discovery-detail-markets">{displayed.map(live.mark).map(m=><section key={m.id}>
        <div className="discovery-detail-market-heading"><h4>{m.label}</h4><button className="discovery-chart-button" onClick={()=>{setChartMarketId(m.id);document.querySelector(".price-history")?.scrollIntoView({block:"nearest",behavior:"smooth"});}}>View chart</button><span>{probability(m.outcomes[0]?.price ?? null)}</span></div>
        <OutcomeButtons market={m} onSelect={onSelect} onWatch={onWatch}/>
        {m.trade_warning && <p className="muted">{m.trade_warning}</p>}
        {m.description && <details className="help-disclosure"><summary>Market rules</summary><p>{m.description}</p></details>}
      </section>)}</div>
      {filtered.length===0&&<p>No markets match this search.</p>}
      {filtered.length>visible&&<button className="btn" onClick={()=>setVisible(n=>n+30)}>Show more markets ({filtered.length-visible} remaining)</button>}
      {event.description && <details className="help-disclosure"><summary>About this event</summary><p>{event.description}</p></details>}
      {event.slug && <a className="discovery-external" href={`https://polymarket.com/event/${encodeURIComponent(event.slug)}`} target="_blank" rel="noreferrer">View on Polymarket ↗</a>}
    </>}
  </div></div>;
}

export default function MarketBrowser({onSelectOutcome,active=true}:{onSelectOutcome:SelectOutcome;active?:boolean}) {
  const [draft,setDraft]=useState("");
  const [query,setQuery]=useState("");
  const [category,setCategory]=useState("");
  const [sort,setSort]=useState("trending");
  const [page,setPage]=useState(1);
  const [data,setData]=useState<DiscoveryPage|null>(null);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState<string|null>(null);
  const [notice,setNotice]=useState("");
  const [detail,setDetail]=useState<string|null>(null);
  const [retry,setRetry]=useState(0);
  const pageVisible=usePageVisible();
  const browseActive=active&&pageVisible&&!detail;
  const signature=`${query}|${category}|${sort}|${page}`;
  const [loadedSignature,setLoadedSignature]=useState("");
  useEffect(()=>{
    if(!browseActive)return;
    const controller=new AbortController();let timer:ReturnType<typeof setTimeout>;let running=false;
    async function load(initial=false){
      if(running||controller.signal.aborted)return;running=true;
      if(initial)setLoading(true);
      try{const next=await api.polymarketEvents({q:query,category,sort,page},controller.signal);if(!controller.signal.aborted){setData(next);setLoadedSignature(signature);setError(null);}}
      catch{if(!controller.signal.aborted)setError("Markets could not refresh. Showing the last available events and retrying automatically.");}
      finally{running=false;if(!controller.signal.aborted){setLoading(false);timer=setTimeout(()=>void load(),15000);}}
    }
    const focus=()=>{clearTimeout(timer);void load();};window.addEventListener("focus",focus);
    void load(true);return()=>{controller.abort();clearTimeout(timer);window.removeEventListener("focus",focus);};
  },[query,category,sort,page,retry,signature,browseActive]);
  const current=loadedSignature===signature ? data : null;
  const live=useDiscoveryPrices(current?.events.flatMap(e=>e.markets)??[],browseActive);
  const select:SelectOutcome=(market,outcome)=>{setDetail(null);onSelectOutcome(market,outcome);};
  async function watch(market:DiscoveryMarket,outcome:MarketOutcome){
    try{await api.toolSend("watches",{token_id:outcome.token_id,condition_id:outcome.condition_id,label:`${market.question} [${outcome.outcome}]`.slice(0,250)},"PUT");setNotice("Added to Watchlist. You can set alert thresholds there.");}
    catch{setNotice("Could not save this watch. Please retry.");}
  }
  const categories=data?.categories ?? [{slug:"politics",label:"Politics"},{slug:"sports",label:"Sports"},{slug:"crypto",label:"Crypto"},{slug:"finance",label:"Finance"},{slug:"economics",label:"Economics"},{slug:"tech",label:"Tech"},{slug:"pop-culture",label:"Culture"},{slug:"world",label:"World"},{slug:"science",label:"Science"}];
  return <div className="discovery-browser">
    <div className="discovery-intro"><div><span className="discovery-source"><span/>Direct from Polymarket</span><h2>What’s happening in the world?</h2><p>Explore events. Compare the odds. Choose an outcome.</p></div>
      <form className="discovery-search" onSubmit={e=>{e.preventDefault();setPage(1);setQuery(draft.trim());}}>
        <label className="sr-only" htmlFor="discovery-search">Search Polymarket</label><input id="discovery-search" value={draft} onChange={e=>setDraft(e.target.value)} placeholder="Search events, teams, people…"/>
        <button className="btn btn-primary" type="submit">Search</button>
      </form>
    </div>
    <nav className="discovery-categories" aria-label="Polymarket categories">{[{slug:"",label:"All markets"},...categories].map(c=><button key={c.slug} className={category===c.slug ? "active" : ""} aria-pressed={category===c.slug} onClick={()=>{setCategory(c.slug);setPage(1);}}>{c.label}</button>)}</nav>
    <div className="discovery-toolbar"><div className="discovery-sort" aria-label="Sort events">{[["trending","Trending"],["newest","New"],["ending","Ending soon"],["volume","Top volume"]].map(([id,label])=><button key={id} disabled={!!query} className={!query&&sort===id ? "active" : ""} onClick={()=>{setSort(id);setPage(1);}}>{label}</button>)}</div>
      <span className="muted">{query ? `Results for “${query}” · Relevance` : "Active events"} · Page {page}</span>
    </div>
    <div className="discovery-price-status"><span role="status">{live.status}</span><button className="btn btn-small" disabled={loading} onClick={()=>{setRetry(n=>n+1);live.refresh();}}>Refresh now</button></div>
    {query&&<button className="discovery-clear" onClick={()=>{setDraft("");setQuery("");setPage(1);}}>Clear search ×</button>}
    {notice&&<p className="discovery-notice" role="status">{notice}</p>}
    {error&&<div className="banner error" role="alert">{error}<button className="btn btn-small" onClick={()=>setRetry(n=>n+1)}>Retry</button></div>}
    {loading&&!current ? <div className="discovery-grid" aria-label="Loading events">{[1,2,3,4,5,6].map(n=><div className="discovery-skeleton skeleton" key={n}/>)}</div> : !current ? null : current.events.length===0 ?
      <div className="discovery-empty"><h3>No active events on this page</h3><p>Try another category or search. Unavailable or closed markets are omitted.</p></div> :
      <div className="discovery-grid">{current.events.map(event=>{
        const single=event.market_count===1;
        const markets=event.markets.map(live.mark);
        return <article className="discovery-event" key={event.id}>
          <header>{event.image ? <img src={event.image} alt="" loading="lazy"/> : <span className="discovery-image-placeholder" aria-hidden="true">◈</span>}
            <button className="discovery-title" onClick={()=>setDetail(event.id)}>{event.title}</button>{event.live&&<span className="discovery-live">LIVE</span>}</header>
          {single ? <div className="discovery-single"><div className="discovery-probability"><strong><FlashValue value={markets[0].outcomes[0]?.price==null?null:markets[0].outcomes[0].price*100} digits={0}>{probability(markets[0].outcomes[0]?.price??null)}</FlashValue></strong><span>{markets[0].outcomes[0]?.outcome ?? "Outcome"} chance</span></div>
            <OutcomeButtons market={markets[0]} onSelect={select} onWatch={watch}/>{markets[0].trade_warning&&<p className="muted discovery-unavailable">{markets[0].trade_warning}</p>}</div> :
            <div className="discovery-multi">{markets.slice(0,3).map(m=><div className="discovery-runner" key={m.id}><div><span>{m.label}</span><strong>{probability(m.outcomes.find(o=>o.outcome.toLowerCase()==="yes")?.price??m.outcomes[0]?.price??null)}</strong></div><OutcomeButtons market={m} onSelect={select} onWatch={watch}/></div>)}</div>}
          {event.market_count>3&&<button className="discovery-more" onClick={()=>setDetail(event.id)}>View all {event.market_count} markets →</button>}
          <footer><span>{usd(event.volume)} Vol.</span><span>{usd(event.volume_24hr)} today</span><button onClick={()=>setDetail(event.id)} aria-label={`View details: ${event.title}`}>Details ↗</button></footer>
        </article>;
      })}</div>}
    <div className="discovery-pagination"><button className="btn" disabled={page===1||loading} onClick={()=>setPage(n=>n-1)}>← Previous</button><span>Page {page}</span><button className="btn" disabled={!current?.has_more||loading} onClick={()=>setPage(n=>n+1)}>Next →</button></div>
    <p className="discovery-footnote">Event list refreshes every 15 seconds while visible{current ? ` · Checked ${new Date(current.fetched_at).toLocaleTimeString()}` : ""}. Prices stream from Polymarket CLOB with a five-second polling fallback. Marks use the bid/ask midpoint, or the last trade for spreads above 10¢. Estimates and stale prices are labelled; displayed marks are not guaranteed execution prices.</p>
    {detail&&createPortal(<EventDetail key={detail} active={active&&pageVisible} id={detail} onClose={()=>setDetail(null)} onSelect={select} onWatch={watch}/>,document.body)}
  </div>;
}
