import { useMemo, useState } from "react";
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
  onSave: (stopLoss: number, takeProfit: number) => Promise<void>;
}) {
  const [stopLoss, setStopLoss] = useState(String(position.stop_loss));
  const [takeProfit, setTakeProfit] = useState(String(position.take_profit));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const dirty = stopLoss !== String(position.stop_loss) || takeProfit !== String(position.take_profit);

  async function handleSave() {
    setSaving(true);
    setError(null);
    try {
      await onSave(Number(stopLoss), Number(takeProfit));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div>
      <div className="risk-editor">
        <input type="number" step="0.01" value={stopLoss} onChange={(e) => setStopLoss(e.target.value)} title="Stop-loss (fraction)" />
        <span className="sep">/</span>
        <input type="number" step="0.01" value={takeProfit} onChange={(e) => setTakeProfit(e.target.value)} title="Take-profit (fraction)" />
        {dirty && (
          <button className="btn btn-small" onClick={handleSave} disabled={saving}>
            {saving ? "…" : "Save"}
          </button>
        )}
      </div>
      {error && <div className="inline-error">{error}</div>}
    </div>
  );
}

const columnHelper = createColumnHelper<LivePosition>();

const DEFAULT_HIDDEN_COLUMNS = [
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
  onAdjustRisk: (id: number, stopLoss: number, takeProfit: number) => Promise<void>;
  onExit: (position: LivePosition) => void;
}

export default function PositionsTable({ positions, onAdjustRisk, onExit }: PositionsTableProps) {
  const [sorting, setSorting] = useState<SortingState>([{ id: "opened_at", desc: true }]);
  const [columnVisibility, setColumnVisibility] = useState<VisibilityState>(
    Object.fromEntries(DEFAULT_HIDDEN_COLUMNS.map((id) => [id, false]))
  );
  const [showColumnMenu, setShowColumnMenu] = useState(false);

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
        cell: (info) => info.getValue().toFixed(4),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("current_price", {
        header: "Current",
        cell: (info) => (info.getValue() !== null ? info.getValue()!.toFixed(4) : "--"),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("pnl", {
        header: "PnL",
        cell: (info) => <span className={signClass(info.getValue())}>{formatSigned(info.getValue())}</span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("pnl_pct", {
        header: "PnL %",
        cell: (info) => <span className={signClass(info.getValue())}>{formatPct(info.getValue())}</span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("best_bid", {
        header: "Bid",
        cell: (info) => (info.getValue() != null ? info.getValue()!.toFixed(4) : "--"),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("best_ask", {
        header: "Ask",
        cell: (info) => (info.getValue() != null ? info.getValue()!.toFixed(4) : "--"),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("spread", {
        header: "Spread",
        cell: (info) => (info.getValue() != null ? info.getValue()!.toFixed(4) : "--"),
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
        cell: (info) => <span className={signClass(info.getValue())}>{formatPct(info.getValue())}</span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("one_day_price_change", {
        header: "1D",
        cell: (info) => <span className={signClass(info.getValue())}>{formatPct(info.getValue())}</span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("one_week_price_change", {
        header: "1W",
        cell: (info) => <span className={signClass(info.getValue())}>{formatPct(info.getValue())}</span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("one_month_price_change", {
        header: "1M",
        cell: (info) => <span className={signClass(info.getValue())}>{formatPct(info.getValue())}</span>,
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("one_year_price_change", {
        header: "1Y",
        cell: (info) => <span className={signClass(info.getValue())}>{formatPct(info.getValue())}</span>,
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
            onSave={(stopLoss, takeProfit) => onAdjustRisk(info.row.original.id, stopLoss, takeProfit)}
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
          <button className="btn btn-small" onClick={() => onExit(info.row.original)}>
            Exit
          </button>
        ),
      }),
    ],
    [onAdjustRisk, onExit]
  );

  const table = useReactTable({
    data: positions,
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
          <span className="stat-label">Total PnL</span>
          <span className={`stat-value ${signClass(totalPnl)}`}>{formatSigned(totalPnl, 2)}</span>
        </div>
        <div className="stat">
          <span className="stat-label">Total PnL %</span>
          <span className={`stat-value ${signClass(totalPnlPct)}`}>{formatPct(totalPnlPct)}</span>
        </div>
      </div>
      <div className="table-toolbar">
        <button className="btn btn-small" onClick={() => setShowColumnMenu((v) => !v)}>
          Columns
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
