import { useMemo, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
  type RowSelectionState,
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
  "current_price",
  "distance",
  "best_bid",
  "best_ask",
  "spread",
  "volume",
  "volume_24hr",
  "liquidity",
  "one_day_price_change",
  "one_week_price_change",
  "end_date",
  "created_at",
  "confirmed_size",
  "average_fill_price",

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
  onTrack: (order: LivePendingOrder) => void;
  onCancel: (id: number) => void;
  cancellingId: number | null;
  onCancelSelected: (orders: LivePendingOrder[]) => void;
  onCancelMarket: () => void;
  canCancel: boolean;
  bulkBusy: boolean;
}

type TableActions = Pick<PendingOrdersTableProps,"onEdit"|"onTrack"|"onCancel"|"cancellingId"|"canCancel"|"bulkBusy">;
function controls(table:{options:{meta?:unknown}}):TableActions {return table.options.meta as TableActions;}

export default function PendingOrdersTable({ orders, onEdit, onTrack, onCancel, cancellingId, onCancelSelected, onCancelMarket, canCancel, bulkBusy }: PendingOrdersTableProps) {
  const [sorting, setSorting] = useState<SortingState>([{ id: "created_at", desc: true }]);
  const [columnVisibility, setColumnVisibility] = useState<VisibilityState>(
    Object.fromEntries(DEFAULT_HIDDEN_COLUMNS.map((id) => [id, false]))
  );
  const [showColumnMenu, setShowColumnMenu] = useState(false);
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});

  const columns = useMemo<ColumnDef<LivePendingOrder, any>[]>(
    () => [
      columnHelper.display({
        id: "select", enableHiding: false,
        header: ({ table }) => <input type="checkbox" aria-label="Select all open orders"
          checked={table.getIsAllRowsSelected()} onChange={table.getToggleAllRowsSelectedHandler()} disabled={controls(table).bulkBusy} />,
        cell: ({ row, table }) => <input type="checkbox" aria-label={`Select order ${row.original.id}`}
          checked={row.getIsSelected()} onChange={row.getToggleSelectedHandler()} disabled={controls(table).bulkBusy} />,
      }),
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
      columnHelper.accessor("time_in_force", {header:"Duration",cell:info=><span title={info.row.original.expiration?new Date(info.row.original.expiration*1000).toLocaleString():"Until cancelled"}>{info.getValue()??"GTC"}{info.row.original.expiration?` · ${new Date(info.row.original.expiration*1000).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"})}`:""}</span>}),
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
      columnHelper.accessor("confirmed_size", {
        header: "Confirmed shares",
        cell: (info) => (info.getValue() ?? 0).toFixed(6),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("average_fill_price", {
        header: "Avg. fill",
        cell: (info) => info.getValue() == null ? "--" : info.getValue()!.toFixed(4),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("filled_size", {
        header: "Filled",
        cell: (info) => (info.getValue() ?? 0).toFixed(4),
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
            {info.row.original.purpose === "unmanaged" && info.row.original.side === "buy" && !(info.row.original.filled_size ?? 0) && (
              <button className="btn btn-small" onClick={() => controls(info.table).onTrack(info.row.original)}>Track</button>
            )}
            <button className="btn btn-small" onClick={() => controls(info.table).onEdit(info.row.original)}>
              Edit
            </button>
            <button
              className="btn btn-small"
              onClick={() => controls(info.table).onCancel(info.row.original.id)}
              disabled={controls(info.table).bulkBusy || !controls(info.table).canCancel || controls(info.table).cancellingId === info.row.original.id}
            >
              {controls(info.table).cancellingId === info.row.original.id ? "Cancelling…" : "Cancel"}
            </button>
          </div>
        ),
      }),
    ],
    []
  );

  const table = useReactTable({
    data: orders,
    meta:{onEdit,onTrack,onCancel,cancellingId,canCancel,bulkBusy},
    columns,
    state: { sorting, columnVisibility, rowSelection },
    getRowId: (row) => String(row.id),
    onRowSelectionChange: setRowSelection,
    enableRowSelection: true,
    onSortingChange: setSorting,
    onColumnVisibilityChange: setColumnVisibility,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  return (
    <div>
      <div className="table-toolbar bulk-order-toolbar">
        <button className="btn btn-small" disabled={!canCancel || bulkBusy || table.getSelectedRowModel().rows.length === 0 || table.getSelectedRowModel().rows.length > 100}
          onClick={() => onCancelSelected(table.getSelectedRowModel().rows.map((row) => row.original))}>
          Cancel selected ({table.getSelectedRowModel().rows.length})
        </button>
        <button className="btn btn-small" disabled={!canCancel || bulkBusy || !orders.some((order) => order.condition_id)} onClick={onCancelMarket}>Cancel by market</button>
        {table.getSelectedRowModel().rows.length > 100 && <span className="inline-error">Select up to 100 orders per batch.</span>}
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
