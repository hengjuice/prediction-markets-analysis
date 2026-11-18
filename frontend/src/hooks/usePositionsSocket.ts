import { useEffect, useRef, useState } from "react";

import { MARKET_WS_BASE } from "../api/client";
const WS_URL = `${MARKET_WS_BASE}/ws/positions`;
const RECONNECT_DELAY_MS = 3000;

export interface LivePosition {
  id: number;
  token_id: string;
  strategy: string;
  market: string;
  team: string;
  shares: number;
  trailing_stop?: number | null;
  trailing_high_water?: number | null;
  price_source?: string;
  price_updated_at?: string;
  price_basis?: string;
  entry_price: number;
  entry_price_source?: string;
  entry_fee_basis?: number | null;
  stop_loss_enabled?:boolean;
  take_profit_enabled?:boolean;
  stop_loss: number;
  take_profit: number;
  current_price: number | null;
  pnl: number | null;
  pnl_pct: number | null;
  status: string;
  opened_at: string | null;
  image?: string | null;
  icon?: string | null;
  slug?: string | null;
  volume?: number | null;
  liquidity?: number | null;
  volume_24hr?: number | null;
  best_bid?: number | null;
  best_ask?: number | null;
  spread?: number | null;
  one_hour_price_change?: number | null;
  one_day_price_change?: number | null;
  one_week_price_change?: number | null;
  one_month_price_change?: number | null;
  one_year_price_change?: number | null;
  start_date?: string | null;
  end_date?: string | null;
  game_start_time?: string | null;
}

export interface LiveAccount {
  balance: number | null;
  allowances_enabled: number | null;
  allowances_total: number | null;
  available: boolean;
}

export interface LivePendingOrder {
  id: number;
  token_id: string;
  condition_id?: string | null;
  side: "buy" | "sell";
  price: number;
  size: number;
  trailing_stop?: number | null;
  time_in_force?: "GTC" | "GTD";
  expiration?: number | null;
  updated_at?: string | null;
  filled_size?: number;
  confirmed_size?: number;
  average_fill_price?: number | null;
  confirmed_fees?: number | null;
  purpose: "open" | "exit" | "unmanaged";
  question: string;
  outcome: string;
  position_id: number | null;
  status: string;
  stop_loss_enabled?:boolean;
  take_profit_enabled?:boolean;
  stop_loss: number | null;
  take_profit: number | null;
  created_at: string | null;
  current_price: number | null;
  image?: string | null;
  icon?: string | null;
  slug?: string | null;
  volume?: number | null;
  liquidity?: number | null;
  volume_24hr?: number | null;
  best_bid?: number | null;
  best_ask?: number | null;
  spread?: number | null;
  one_hour_price_change?: number | null;
  one_day_price_change?: number | null;
  one_week_price_change?: number | null;
  one_month_price_change?: number | null;
  one_year_price_change?: number | null;
  start_date?: string | null;
  end_date?: string | null;
  game_start_time?: string | null;
}

interface Snapshot {
  updated_at: string;
  positions: LivePosition[];
  account: LiveAccount;
  pending_orders: LivePendingOrder[];
  order_sync_error?: string | null;
}

interface SocketState {
  snapshot: Snapshot | null;
  connected: boolean;
  acknowledgeOrder:(oldId:number,row:import("../api/client").PendingOrderRow)=>void;
  acknowledgeRisk:(id:number,patch:Partial<LivePosition>)=>void;
}

export function usePositionsSocket(): SocketState {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [connected, setConnected] = useState(false);

  const retired = useRef(new Set<number>());
  const riskPatches = useRef(new Map<number, {patch:Partial<LivePosition>;until:number}>());
  useEffect(() => {
    let socket: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let cancelled = false;
    const resolved = new Map<number, number>();
    const ticks = new Map<string, {best_bid:number;best_ask:number|null;spread:number|null;fetched_at:string}>();
    function priced(row:LivePosition):LivePosition {
      const tick=ticks.get(row.token_id);
      if(!tick||Date.now()-Date.parse(tick.fetched_at)>15000)return row;
      const pnl=(tick.best_bid-row.entry_price)*row.shares;
      return {...row,current_price:tick.best_bid,best_bid:tick.best_bid,best_ask:tick.best_ask,spread:tick.spread,
        pnl,pnl_pct:row.entry_price>0 ? tick.best_bid/row.entry_price-1 : null,
        price_source:"websocket",price_basis:"best_bid",price_updated_at:tick.fetched_at};
    }
    const timestamp = (value: string) => Date.parse(/(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`);

    function connect() {
      socket = new WebSocket(WS_URL);

      socket.onopen = () => {
        if (!cancelled) setConnected(true);
      };

      socket.onmessage = (event) => {
        if (cancelled) return;
        try {
          const data = JSON.parse(event.data);
          if(data.type === "position_prices" && Array.isArray(data.prices)) {
            for(const tick of data.prices){
              if(!Number.isFinite(tick.best_bid)||tick.best_bid<0||tick.best_bid>1||!Number.isFinite(Date.parse(tick.fetched_at))||Math.abs(Date.now()-Date.parse(tick.fetched_at))>15000)continue;
              const old=ticks.get(tick.token_id);
              if(!old||Date.parse(tick.fetched_at)>=Date.parse(old.fetched_at))ticks.set(tick.token_id,tick);
            }
            setSnapshot(previous=>previous?{...previous,positions:previous.positions.map(priced)}:previous);
          } else if (data.type === "positions_resolved" && Array.isArray(data.position_ids)) {
            const closedAt = timestamp(data.closed_at);
            for (const id of data.position_ids) resolved.set(id, closedAt);
            setSnapshot(previous => previous ? { ...previous, positions: previous.positions.filter(p => !resolved.has(p.id)) } : previous);
          } else if (data.type === "snapshot") {
            data.positions = data.positions.filter((p: LivePosition) => {
              const closedAt = resolved.get(p.id);
              if (closedAt === undefined) return true;
              if (p.opened_at && timestamp(p.opened_at) > closedAt) { resolved.delete(p.id); return true; }
              return false;
            });
            data.positions=data.positions.map((row:LivePosition)=>{
              const saved=riskPatches.current.get(row.id);
              if(saved&&saved.until>Date.now())row={...row,...saved.patch};
              else riskPatches.current.delete(row.id);
              return priced(row);
            });
            data.pending_orders=(data.pending_orders??[]).filter((row:LivePendingOrder)=>!retired.current.has(row.id));
            setSnapshot(data);
          }
        } catch {
          // ignore malformed frames
        }
      };

      socket.onclose = () => {
        if (cancelled) return;
        setConnected(false);
        reconnectTimer = setTimeout(connect, RECONNECT_DELAY_MS);
      };

      socket.onerror = () => {
        socket?.close();
      };
    }

    connect();

    return () => {
      cancelled = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      socket?.close();
    };
  }, []);

  function acknowledgeOrder(oldId:number,row:import("../api/client").PendingOrderRow) {
    if(oldId!==row.id||row.status!=="OPEN")retired.current.add(oldId);
    setSnapshot(previous=>{
      if(!previous)return previous;
      const old=previous.pending_orders.find(o=>o.id===oldId);
      const updated={...old,...row,current_price:row.current_price??old?.current_price??null,stop_loss:row.stop_loss??old?.stop_loss??null,take_profit:row.take_profit??old?.take_profit??null};
      return {...previous,pending_orders:[...previous.pending_orders.filter(o=>o.id!==oldId&&o.id!==row.id),...(row.status==="OPEN"?[updated]:[])]};
    });
  }
  function acknowledgeRisk(id:number,patch:Partial<LivePosition>) {
    // Protect a just-acknowledged edit from an already in-flight monitor cycle.
    riskPatches.current.set(id,{patch,until:Date.now()+10000});
    setSnapshot(previous=>previous?{...previous,positions:previous.positions.map(row=>row.id===id?{...row,...patch}:row)}:previous);
  }
  return { snapshot, connected, acknowledgeOrder, acknowledgeRisk };
}
