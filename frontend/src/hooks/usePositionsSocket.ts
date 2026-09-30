import { useEffect, useState } from "react";

const WS_URL = "ws://127.0.0.1:8000/ws/positions";
const RECONNECT_DELAY_MS = 3000;

export interface LivePosition {
  id: number;
  token_id: string;
  strategy: string;
  market: string;
  team: string;
  shares: number;
  entry_price: number;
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
  purpose: "open" | "exit";
  question: string;
  outcome: string;
  position_id: number | null;
  status: string;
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
}

interface SocketState {
  snapshot: Snapshot | null;
  connected: boolean;
}

export function usePositionsSocket(): SocketState {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    let socket: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let cancelled = false;

    function connect() {
      socket = new WebSocket(WS_URL);

      socket.onopen = () => {
        if (!cancelled) setConnected(true);
      };

      socket.onmessage = (event) => {
        if (cancelled) return;
        try {
          const data = JSON.parse(event.data);
          if (data.type === "snapshot") {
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

  return { snapshot, connected };
}
