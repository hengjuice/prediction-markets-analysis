import type { DiscoveryMarket } from "../api/client";

export interface DiscoveryQuote {
  token_id:string;price:number|null;best_bid:number|null;best_ask:number|null;
  price_basis:string;source:"websocket"|"rest";fetched_at:string;received_at?:number;
}
export function mergeDiscoveryQuotes(previous:Record<string,DiscoveryQuote>,rows:DiscoveryQuote[],tokens:Set<string>,restStarted?:number,now=Date.now()) {
  const next:Record<string,DiscoveryQuote>=Object.fromEntries(Object.entries(previous).filter(([id])=>tokens.has(id)));
  for(const row of rows){
    if(!row||!tokens.has(row.token_id)||!(row.source==="websocket"||row.source==="rest"))continue;
    const stamp=Date.parse(row.fetched_at);
    if(!Number.isFinite(stamp)||Math.abs(now-stamp)>30000||row.price!==null&&(typeof row.price!=="number"||!Number.isFinite(row.price)||row.price<0||row.price>1))continue;
    if(row.price===null&&row.price_basis==="awaiting_last_trade")continue;
    const old=next[row.token_id];
    if(old&&Date.parse(old.fetched_at)>stamp)continue;
    if(restStarted!==undefined&&old?.source==="websocket"&&now-Date.parse(old.fetched_at)<10000&&((old.received_at??0)>=restStarted||now-(old.received_at??0)<10000))continue;
    next[row.token_id]={...row,received_at:now};
  }
  return next;
}
export function markDiscoveryMarket(market:DiscoveryMarket,quotes:Record<string,DiscoveryQuote>,now=Date.now()):DiscoveryMarket {
  return {...market,outcomes:market.outcomes.map(outcome=>{
    const quote=quotes[outcome.token_id];
    if(!quote)return {...outcome,price_source:"estimate"};
    const stale=now-Date.parse(quote.fetched_at)>20000;
    return {...outcome,price:quote.price,price_source:stale?"stale":quote.price===null?"unavailable":quote.source,
      price_updated_at:quote.fetched_at,price_basis:quote.price_basis};
  })};
}
