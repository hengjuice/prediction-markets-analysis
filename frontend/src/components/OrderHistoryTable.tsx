import { useMemo, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
} from "@tanstack/react-table";
import type { OrderRow } from "../api/client";
import "../pages/Dashboard.css";
import "./PositionsTable.css";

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

function closeTypeBadgeClass(row: OrderRow): string {
  if (row.close_type === "Stop-loss") return "badge stop";
  if (row.close_type === "Take-profit") return "badge target";
  if (row.result === "WON") return "badge won";
  if (row.result === "LOST") return "badge lost";
  return "badge neutral";
}

const columnHelper = createColumnHelper<OrderRow>();

interface OrderHistoryTableProps {
  orders: OrderRow[];
}

export default function OrderHistoryTable({ orders }: OrderHistoryTableProps) {
  const [sorting, setSorting] = useState<SortingState>([{ id: "closed_at", desc: true }]);

  const columns = useMemo<ColumnDef<OrderRow, any>[]>(
    () => [
      columnHelper.accessor("market", {
        header: "Market",
        cell: (info) => <span className="market-cell">{info.getValue()}</span>,
      }),
      columnHelper.accessor("outcome", { header: "Outcome" }),
      columnHelper.accessor("shares", {
        header: "Shares",
        cell: (info) => info.getValue().toFixed(4),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("entry", {
        header: "Entry",
        cell: (info) => info.getValue().toFixed(4),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("exit", {
        header: "Exit",
        cell: (info) => (info.getValue() !== null ? info.getValue()!.toFixed(4) : "--"),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("close_type", {
        header: "Close Type",
        cell: (info) => <span className={closeTypeBadgeClass(info.row.original)}>{info.getValue()}</span>,
      }),
      columnHelper.accessor("gross_pnl", {
        header: "Gross PnL",
        cell: (info) => info.getValue() == null ? "--" : info.getValue()!.toFixed(4),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("fees", {
        header: "Trading fees",
        cell: (info) => info.getValue() == null ? "Unavailable" : info.getValue()!.toFixed(4),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.display({
        id: "basis", header: "Accounting",
        cell: (info) => <span title="Mixed buy/sell timestamps may make the sequence within a second uncertain">{!info.row.original.basis_complete ? "Incomplete basis" : info.row.original.time_order_ambiguous ? "Time order uncertain" : "Confirmed fills"}{info.row.original.settlement_value !== null ? " + settlement entitlement" : ""}</span>,
      }),
      columnHelper.accessor("pnl", {
        header: "Net PnL",
        cell: (info) => (
          <span className={signClass(info.getValue())}>
            {info.getValue() !== null ? `${info.getValue()! >= 0 ? "+" : ""}${info.getValue()!.toFixed(4)}` : "--"}
          </span>
        ),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("pnl_pct", {
        header: "PnL %",
        cell: (info) => (
          <span className={signClass(info.getValue())}>
            {info.getValue() !== null ? `${info.getValue()! >= 0 ? "+" : ""}${(info.getValue()! * 100).toFixed(2)}%` : "--"}
          </span>
        ),
        meta: { align: "right", numeric: true },
      }),
      columnHelper.accessor("closed_at", {
        header: "Closed",
        cell: (info) => formatDateTime(info.getValue()),
        sortUndefined: "last",
      }),
    ],
    []
  );

  const table = useReactTable({
    data: orders,
    initialState: { pagination: { pageSize: 12 } },
    autoResetPageIndex: false,
    getPaginationRowModel: getPaginationRowModel(),
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  return (
    <div><div className="table-wrap">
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
    </div><div className="table-pagination"><span>{table.getState().pagination.pageIndex * 12 + 1}–{Math.min((table.getState().pagination.pageIndex + 1) * 12, orders.length)} of {orders.length} positions</span>
      <div><button className="btn btn-small" disabled={!table.getCanPreviousPage()} onClick={() => table.previousPage()}>Previous</button>
      <button className="btn btn-small" disabled={!table.getCanNextPage()} onClick={() => table.nextPage()}>Next</button></div>
    </div></div>
  );
}
