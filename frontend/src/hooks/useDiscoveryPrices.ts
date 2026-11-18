import { useEffect, useState } from "react";
import { api, MARKET_WS_BASE, type DiscoveryMarket } from "../api/client";
import { markDiscoveryMarket, mergeDiscoveryQuotes, type DiscoveryQuote } from "./discoveryQuotes";

export function usePageVisible() {
  const [visible,setVisible]=useState(document.visibilityState!=="hidden");
  useEffect(()=>{const changed=()=>setVisible(document.visibilityState!=="hidden");document.addEventListener("visibilitychange",changed);return()=>document.removeEventListener("visibilitychange",changed);},[]);
  return visible;
}

export function useDiscoveryPrices(markets:DiscoveryMarket[],active:boolean) {
  const signature=JSON.stringify([...new Set(markets.flatMap(m=>m.outcomes.map(o=>o.token_id)).filter(id=>/^\d{1,100}$/.test(id)))].sort());
  const [state,setState]=useState<{signature:string;quotes:Record<string,DiscoveryQuote>}>({signature:"",quotes:{}});
  const [now,setNow]=useState(()=>Date.now());
  const [revision,setRevision]=useState(0);
  useEffect(()=>{
    if(!active)return;
    const ids:string[]=JSON.parse(signature);if(!ids.length)return;
    const allowed=new Set(ids);
    const quotes:Record<string,DiscoveryQuote>={};
    let cancelled=false;
    const controller=new AbortController();
    const sockets=new Set<WebSocket>();
    const reconnects=new Set<ReturnType<typeof setTimeout>>();
    let poll:ReturnType<typeof setTimeout>|undefined;
    const clock=setInterval(()=>setNow(Date.now()),1000);
    function apply(rows:DiscoveryQuote[],started?:number){
      if(cancelled)return;
      Object.assign(quotes,mergeDiscoveryQuotes(quotes,rows,allowed,started));
      setState({signature,quotes:{...quotes}});
      setNow(Date.now());
    }
    async function refresh(){
      const started=Date.now();
      const wanted=ids.filter(id=>!quotes[id]||quotes[id].source!=="websocket"||started-(quotes[id].received_at??0)>10000||started-Date.parse(quotes[id].fetched_at)>10000);
      try {
        const batches=[];for(let i=0;i<wanted.length;i+=200)batches.push(wanted.slice(i,i+200));
        await Promise.all(batches.map(async tokens=>{
          try{const result=await api.polymarketPrices(tokens,controller.signal);apply(result.prices,started);}catch{/* Retain quotes with explicit age; the next read retries. */}
        }));
      }finally{if(!cancelled)poll=setTimeout(refresh,5000);}
    }
    function connect(tokens:string[],delay=1000){
      if(cancelled)return;
      const socket=new WebSocket(`${MARKET_WS_BASE}/ws/discovery`);sockets.add(socket);
      socket.onopen=()=>{if(!cancelled)socket.send(JSON.stringify({token_ids:tokens}));};
      socket.onmessage=event=>{if(cancelled)return;try{const result=JSON.parse(event.data);if(result.type==="discovery_prices"&&Array.isArray(result.prices)){apply(result.prices);delay=1000;}}catch{/* Ignore malformed frames. */}};
      socket.onerror=()=>socket.close();
      socket.onclose=()=>{sockets.delete(socket);if(!cancelled){const timer=setTimeout(()=>{reconnects.delete(timer);connect(tokens,Math.min(delay*2,30000));},delay+Math.random()*300);reconnects.add(timer);}};
    }
    for(let i=0;i<ids.length;i+=200)connect(ids.slice(i,i+200));
    void refresh();
    return()=>{cancelled=true;controller.abort();clearInterval(clock);clearTimeout(poll);for(const timer of reconnects)clearTimeout(timer);for(const socket of sockets)socket.close();};
  },[signature,active,revision]);
  const quotes=state.signature===signature?state.quotes:{};
  const fresh=Object.values(quotes).filter(row=>now-Date.parse(row.fetched_at)<=20000&&row.price!==null);
  const streaming=fresh.some(row=>row.source==="websocket");
  return {mark:(market:DiscoveryMarket)=>markDiscoveryMarket(market,quotes,now),refresh:()=>setRevision(n=>n+1),
    status:!active?"Prices paused":fresh.length?`${streaming?"Streaming":"Refreshing"} prices · ${fresh.length} outcomes`:"Connecting prices…"};
}
