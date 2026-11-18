import { useEffect, useMemo, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
  type VisibilityState,
} from "@tanstack/react-table";
import type { LivePosition } from "../hooks/usePositionsSocket";
import "../pages/Dashboard.css";
import "./PositionsTable.css";
import ProtectionFields from "./ProtectionFields";
import FlashValue from "./FlashValue";

function formatUsd(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined) return "--";
  return `${value >= 0 ? "" : "-"}$${Math.abs(value).toFixed(digits)}`;
}

function formatSigned(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined) return "--";
  return `${value >= 0 ? "+" : ""}${value.toFixed(digits)}`;
}

function formatPct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined) return "--";
  return `${value >= 0 ? "+" : ""}${(value * 100).toFixed(digits)}%`;
}

function formatCompactUsd(value: number | null | undefined): string {
  if (value === null || value === undefined) return "--";
  return `$${new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(value)}`;
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "--";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value).slice(0, 10);
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return "--";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "--";
  return d.toLocaleString();
}

function signClass(value: number | null | undefined): string {
  if (value === null || value === undefined) return "";
  return value >= 0 ? "pos" : "neg";
}

function statusBadgeClass(status: string): string {
  if (status === "Open") return "badge open";
  if (status === "Take-profit") return "badge target";
  if (status === "Stop-loss") return "badge stop";
  return "badge neutral";
}

function RiskEditor({
  position,
  onSave,
}: {
  position: LivePosition;
  onSave: (stopLoss: number, takeProfit: number, trailingStop:number|null,stopEnabled:boolean,profitEnabled:boolean) => Promise<void>;
}) {
  const [stopEnabled,setStopEnabled]=useState(position.stop_loss_enabled??true);
  const [profitEnabled,setProfitEnabled]=useState(position.take_profit_enabled??true);
  const [stopLoss, setStopLoss] = useState(String(position.stop_loss*100));
  const [takeProfit, setTakeProfit] = useState(String(position.take_profit*100));
  const [trail,setTrail]=useState(position.trailing_stop==null?"":String(position.trailing_stop*100));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const dirty = stopEnabled!==(position.stop_loss_enabled??true)||profitEnabled!==(position.take_profit_enabled??true)||stopLoss !== String(position.stop_loss*100) || takeProfit !== String(position.take_profit*100) || trail!==(position.trailing_stop==null?"":String(position.trailing_stop*100));
  const valid=(!stopEnabled||Number.isFinite(Number(stopLoss))&&Number(stopLoss)>0&&Number(stopLoss)<100)&&(!profitEnabled||Number.isFinite(Number(takeProfit))&&Number(takeProfit)>0)&&(trail===""||Number(trail)>0&&Number(trail)<100);

  async function handleSave() {
    setSaving(true);
    setError(null);
    try {
      await onSave(stopEnabled?Number(stopLoss)/100:position.stop_loss, profitEnabled?Number(takeProfit)/100:position.take_profit,trail===""?null:Number(trail)/100,stopEnabled,profitEnabled);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div>
      <details className="risk-protection"><summary>SL {stopEnabled?`${Number(stopLoss).toFixed(1)}%`:"Off"} / TP {profitEnabled?`${Number(takeProfit).toFixed(1)}%`:"Off"}{trail!==""?` · Trail ${trail}%`:""}</summary>
        <ProtectionFields stopLoss={stopLoss} takeProfit={takeProfit} stopEnabled={stopEnabled} profitEnabled={profitEnabled} trail={trail} disabled={saving} onStopLoss={setStopLoss} onTakeProfit={setTakeProfit} onStopEnabled={setStopEnabled} onProfitEnabled={setProfitEnabled} onTrail={setTrail}/>
        {position.trailing_high_water!=null&&<p className="muted">Peak bid: {position.trailing_high_water.toFixed(4)} · Trail trigger: {(position.trailing_high_water*(1-(position.trailing_stop??0))).toFixed(4)}</p>}
        {dirty&&<button className="btn btn-small" onClick={handleSave} disabled={saving||!valid}>{saving?"Saving…":"Save protection"}</button>}
      </details>
      {error && <div className="inline-error">{error}</div>}
    </div>
  );
}

const columnHelper = createColumnHelper<LivePosition>();

const DEFAULT_HIDDEN_COLUMNS = [
  "strategy",
  "opened_at",
  "best_bid",
  "best_ask",
  "spread",
  "volume",
  "volume_24hr",
  "liquidity",
  "one_day_price_change",
  "one_week_price_change",
  "end_date",

  "icon",
  "slug",
  "one_hour_price_change",
  "one_month_price_change",
  "one_year_price_change",
  "game_start_time",
  "start_date",
];

interface PositionsTableProps {
  positions: LivePosition[];
  onAdjustRisk: (id: number, stopLoss: number, takeProfit: number, trailingStop:number|null,stopEnabled:boolean,profitEnabled:boolean) => Promise<void>;
  onExit: (position: LivePosition) => void;
}

function positionActions(table:{options:{meta?:unknown}}):Pick<PositionsTableProps,"onAdjustRisk"|"onExit"> & {now:number} {return table.options.meta as PositionsTableProps & {now:number};}

export default function PositionsTable({ positions, onAdjustRisk, onExit }: PositionsTableProps) {
  const [sorting, setSorting] = useState<SortingState>([{ id: "opened_at", desc: true }]);
  const [columnVisibility, setColumnVisibility] = useState<VisibilityState>(
    Object.fromEntries(DEFAULT_HIDDEN_COLUMNS.map((id) => [id, false]))
  );
  const [showColumnMenu, setShowColumnMenu] = useState(false);
  const [now,setNow]=useState(Date.now());
  useEffect(()=>{const timer=setInterval(()=>setNow(Date.now()),3000);return()=>clearInterval(timer);},[]);

  const columns = useMemo<ColumnDef<LivePosition, any>[]>(
    () => [
      columnHelper.accessor("image", {
        header: "",
        enableSorting: false,
        cell: (info) =>
          info.getValue() ? <img src={info.getValue()} alt="" className="market-icon" /> : null,
      }),
      columnHelper.accessor("icon", {
        header: "Icon",
        enableSorting: false,
        cell: (info) => (info.getValue() ? <img src={info.getValue()} alt="" className="market-icon" /> : null),
      }),
      columnHelper.accessor("market", {
        header: "Market",
        cell: (info) => <span className="market-cell">{info.getValue()}</span>,
      }),
      columnHelper.accessor("slug", {
        header: "Slug",
        cell: (info) => info.getValue() ?? "--",
      }),
      columnHelper.accessor("strategy", { header: "Strategy" }),
      columnHelper.accessor("opened_at", {
        header: "Opened",
        cell: (info) => formatDateTime(info.getValue()),
        sortUndefined: "last",
      }),
      columnHelper.accessor("shares", {
        header: "Shares",
        cell: (info) => info.getValue().toFixed(4),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("entry_price", {
        header: "Entry",
        cell: (info) => <span title={info.row.original.entry_price_source === "confirmed_fills" ? "Average cost from confirmed fills" : "Estimated entry; awaiting confirmed fill accounting"}>{info.getValue().toFixed(4)}{info.row.original.entry_price_source === "confirmed_fills" ? "" : " ~"}</span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("current_price", {
        header: "Mark",
        cell: (info) => <span title={info.row.original.price_source === "websocket" ? `${positionActions(info.table).now-Date.parse(info.row.original.price_updated_at??"")<15000?"Live":"Stale"} best bid · ${info.row.original.price_updated_at}` : "REST indicative price"}><FlashValue value={info.getValue()}>{info.getValue() !== null ? info.getValue()!.toFixed(4) : "--"}</FlashValue></span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("pnl", {
        header: "Gross PnL",
        cell: (info) => <span className={signClass(info.getValue())}><FlashValue value={info.getValue()}>{formatSigned(info.getValue())}</FlashValue></span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("pnl_pct", {
        header: "Gross PnL %",
        cell: (info) => <span className={signClass(info.getValue())}><FlashValue value={info.getValue()==null?null:info.getValue()!*100} digits={2}>{formatPct(info.getValue())}</FlashValue></span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("best_bid", {
        header: "Bid",
        cell: (info) => <FlashValue value={info.getValue()}>{info.getValue()!=null?info.getValue()!.toFixed(4):"--"}</FlashValue>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("best_ask", {
        header: "Ask",
        cell: (info) => <FlashValue value={info.getValue()}>{info.getValue()!=null?info.getValue()!.toFixed(4):"--"}</FlashValue>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("spread", {
        header: "Spread",
        cell: (info) => <FlashValue value={info.getValue()}>{info.getValue()!=null?info.getValue()!.toFixed(4):"--"}</FlashValue>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("volume", {
        header: "Volume",
        cell: (info) => formatCompactUsd(info.getValue()),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("volume_24hr", {
        header: "Vol 24h",
        cell: (info) => formatCompactUsd(info.getValue()),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("liquidity", {
        header: "Liquidity",
        cell: (info) => formatCompactUsd(info.getValue()),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("one_hour_price_change", {
        header: "1H",
        cell: (info) => <span className={signClass(info.getValue())}><FlashValue value={info.getValue()==null?null:info.getValue()!*100} digits={2}>{formatPct(info.getValue())}</FlashValue></span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("one_day_price_change", {
        header: "1D",
        cell: (info) => <span className={signClass(info.getValue())}><FlashValue value={info.getValue()==null?null:info.getValue()!*100} digits={2}>{formatPct(info.getValue())}</FlashValue></span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("one_week_price_change", {
        header: "1W",
        cell: (info) => <span className={signClass(info.getValue())}><FlashValue value={info.getValue()==null?null:info.getValue()!*100} digits={2}>{formatPct(info.getValue())}</FlashValue></span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("one_month_price_change", {
        header: "1M",
        cell: (info) => <span className={signClass(info.getValue())}><FlashValue value={info.getValue()==null?null:info.getValue()!*100} digits={2}>{formatPct(info.getValue())}</FlashValue></span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("one_year_price_change", {
        header: "1Y",
        cell: (info) => <span className={signClass(info.getValue())}><FlashValue value={info.getValue()==null?null:info.getValue()!*100} digits={2}>{formatPct(info.getValue())}</FlashValue></span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("start_date", {
        header: "Start",
        cell: (info) => formatDate(info.getValue()),
      }),
      columnHelper.accessor("end_date", {
        header: "End",
        cell: (info) => formatDate(info.getValue()),
      }),
      columnHelper.accessor("game_start_time", {
        header: "Game start",
        cell: (info) => formatDate(info.getValue()),
      }),
      columnHelper.display({
        id: "risk",
        header: "Stop / Target",
        cell: (info) => (
          <RiskEditor
            position={info.row.original}
            onSave={(stopLoss, takeProfit, trailingStop,stopEnabled,profitEnabled) => positionActions(info.table).onAdjustRisk(info.row.original.id, stopLoss, takeProfit,trailingStop,stopEnabled,profitEnabled)}
          />
        ),
      }),
      columnHelper.accessor("status", {
        header: "Status",
        cell: (info) => <span className={statusBadgeClass(info.getValue())}>{info.getValue()}</span>,
      }),
      columnHelper.display({
        id: "actions",
        header: "",
        cell: (info) => (
          <button className="btn btn-small" onClick={() => positionActions(info.table).onExit(info.row.original)}>
            Exit
          </button>
        ),
      }),
    ],
    []
  );

  const table = useReactTable({
    data: positions,
    meta:{onAdjustRisk,onExit,now},
    getRowId: row => String(row.id),
    columns,
    state: { sorting, columnVisibility },
    onSortingChange: setSorting,
    onColumnVisibilityChange: setColumnVisibility,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  const totalCostBasis = positions.reduce((sum, p) => sum + p.shares * p.entry_price, 0);
  const totalCurrentValue = positions.reduce(
    (sum, p) => sum + p.shares * (p.current_price ?? p.entry_price),
    0
  );
  const totalPnl = positions.reduce((sum, p) => sum + (p.pnl ?? 0), 0);
  const totalPnlPct = totalCostBasis > 0 ? totalPnl / totalCostBasis : null;

  return (
    <div>
      <div className="positions-summary">
        <div className="stat">
          <span className="stat-label">Total Value</span>
          <span className="stat-value">{formatUsd(totalCurrentValue, 2)}</span>
        </div>
        <div className="stat">
          <span className="stat-label">Gross PnL</span>
          <span className={`stat-value ${signClass(totalPnl)}`}>{formatSigned(totalPnl, 2)}</span>
        </div>
        <div className="stat">
          <span className="stat-label">Gross return</span>
          <span className={`stat-value ${signClass(totalPnlPct)}`}>{formatPct(totalPnlPct)}</span>
        </div>
      </div>
      <div className="table-toolbar">
        <span className="price-stream-note">{positions.some(p=>p.price_source==="websocket"&&p.price_updated_at&&now-Date.parse(p.price_updated_at)<15000) ? "● Streaming best bids" : "REST prices · waiting for stream"} · Gross PnL excludes fees</span>
        <button className="btn btn-small" onClick={() => setShowColumnMenu((v) => !v)}>
          Customize columns
        </button>
        {showColumnMenu && (
          <div className="column-menu">
            {table.getAllLeafColumns().map((column) => (
              <label key={column.id}>
                <input
                  type="checkbox"
                  checked={column.getIsVisible()}
                  onChange={column.getToggleVisibilityHandler()}
                />
                {typeof column.columnDef.header === "string" ? column.columnDef.header || column.id : column.id}
              </label>
            ))}
          </div>
        )}
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            {table.getHeaderGroups().map((headerGroup) => (
              <tr key={headerGroup.id}>
                {headerGroup.headers.map((header) => {
                  const align = (header.column.columnDef.meta as any)?.align;
                  return (
                    <th
                      key={header.id}
                      className={align === "right" ? "num" : undefined}
                      onClick={header.column.getToggleSortingHandler()}
                      style={{ cursor: header.column.getCanSort() ? "pointer" : undefined }}
                    >
                      {flexRender(header.column.columnDef.header, header.getContext())}
                      {{ asc: " ↑", desc: " ↓" }[header.column.getIsSorted() as string] ?? ""}
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>
          <tbody>
            {table.getRowModel().rows.map((row) => (
              <tr key={row.id}>
                {row.getVisibleCells().map((cell) => {
                  const align = (cell.column.columnDef.meta as any)?.align;
                  return (
                    <td key={cell.id} className={align === "right" ? "num" : undefined}>
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
