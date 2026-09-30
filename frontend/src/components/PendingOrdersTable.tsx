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
import type { LivePendingOrder } from "../hooks/usePositionsSocket";
import "../pages/Dashboard.css";
import "./PositionsTable.css";

function formatCompactUsd(value: number | null | undefined): string {
  if (value === null || value === undefined) return "--";
  return `$${new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(value)}`;
}

function formatPct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined) return "--";
  return `${value >= 0 ? "+" : ""}${(value * 100).toFixed(digits)}%`;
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

const columnHelper = createColumnHelper<LivePendingOrder>();

const DEFAULT_HIDDEN_COLUMNS = [
  "icon",
  "slug",
  "one_hour_price_change",
  "one_month_price_change",
  "one_year_price_change",
  "game_start_time",
  "start_date",
  "condition_id",
];

interface PendingOrdersTableProps {
  orders: LivePendingOrder[];
  onEdit: (order: LivePendingOrder) => void;
  onCancel: (id: number) => void;
  cancellingId: number | null;
}

export default function PendingOrdersTable({ orders, onEdit, onCancel, cancellingId }: PendingOrdersTableProps) {
  const [sorting, setSorting] = useState<SortingState>([{ id: "created_at", desc: true }]);
  const [columnVisibility, setColumnVisibility] = useState<VisibilityState>(
    Object.fromEntries(DEFAULT_HIDDEN_COLUMNS.map((id) => [id, false]))
  );
  const [showColumnMenu, setShowColumnMenu] = useState(false);

  const columns = useMemo<ColumnDef<LivePendingOrder, any>[]>(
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
      columnHelper.accessor((row) => `${row.question} ${row.outcome ? `[${row.outcome}]` : ""}`, {
        id: "market",
        header: "Market",
        cell: (info) => <span className="market-cell">{info.getValue()}</span>,
      }),
      columnHelper.accessor("slug", {
        header: "Slug",
        cell: (info) => info.getValue() ?? "--",
      }),
      columnHelper.accessor("purpose", {
        header: "Purpose",
        cell: (info) => <span className={`badge ${info.getValue() === "exit" ? "stop" : "neutral"}`}>{info.getValue()}</span>,
      }),
      columnHelper.accessor("side", { header: "Side" }),
      columnHelper.accessor("price", {
        header: "Order Price",
        cell: (info) => info.getValue().toFixed(4),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("size", {
        header: "Size",
        cell: (info) => info.getValue().toFixed(4),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("current_price", {
        header: "Current",
        cell: (info) => (info.getValue() !== null && info.getValue() !== undefined ? info.getValue()!.toFixed(4) : "--"),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor((row) => (row.current_price != null ? row.current_price - row.price : null), {
        id: "distance",
        header: "To Fill",
        cell: (info) => {
          const value = info.getValue() as number | null;
          if (value === null) return "--";
          // A buy fills as price falls to (or below) the order price; a sell fills as it rises to (or above) it.
          const side = info.row.original.side;
          const remaining = side === "buy" ? value : -value;
          return <span className={remaining <= 0 ? "pos" : ""}>{remaining <= 0 ? "at market" : remaining.toFixed(4)}</span>;
        },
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
      columnHelper.accessor("condition_id", {
        header: "Condition ID",
        cell: (info) => info.getValue() ?? "--",
      }),
      columnHelper.accessor("created_at", {
        header: "Placed",
        cell: (info) => formatDateTime(info.getValue()),
      }),
      columnHelper.display({
        id: "actions",
        header: "",
        cell: (info) => (
          <div style={{ display: "flex", gap: "0.4rem" }}>
            <button className="btn btn-small" onClick={() => onEdit(info.row.original)}>
              Edit
            </button>
            <button
              className="btn btn-small"
              onClick={() => onCancel(info.row.original.id)}
              disabled={cancellingId === info.row.original.id}
            >
              {cancellingId === info.row.original.id ? "Cancelling…" : "Cancel"}
            </button>
          </div>
        ),
      }),
    ],
    [onEdit, onCancel, cancellingId]
  );

  const table = useReactTable({
    data: orders,
    columns,
    state: { sorting, columnVisibility },
    onSortingChange: setSorting,
    onColumnVisibilityChange: setColumnVisibility,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  return (
    <div>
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
