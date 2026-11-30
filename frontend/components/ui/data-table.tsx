"use client";

// 通用数据表 —— TanStack Table v8（MIT，headless）。
//
// 为什么换掉手写 <table>：之前每张表都是「map + 手抄 thead」，排序、筛选、列宽
// 全部要重写一遍；而 Free Mode 一次会话就 30 行、回测结果可能上千行。
// TanStack Table 只算状态（sorting / filtering / rowModel），DOM 仍由我们渲染，
// 所以样式完全走本项目 CSS 变量，不引入第二套视觉语言。

import {
  flexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react";
import { useState } from "react";

import { cn } from "@/lib/utils";

export interface DataTableProps<TData> {
  columns: ColumnDef<TData, unknown>[];
  data: TData[];
  /** 传入即显示搜索框（走 TanStack 的 globalFilter）。 */
  searchPlaceholder?: string;
  emptyLabel?: string;
  initialSorting?: SortingState;
  /** 行数很多时固定表头高度，避免整页滚动。 */
  maxHeight?: number;
  rowKey?: (row: TData, index: number) => string;
}

export function DataTable<TData>({
  columns,
  data,
  searchPlaceholder,
  emptyLabel,
  initialSorting,
  maxHeight,
  rowKey,
}: DataTableProps<TData>) {
  const [sorting, setSorting] = useState<SortingState>(initialSorting ?? []);
  const [globalFilter, setGlobalFilter] = useState("");

  const table = useReactTable({
    data,
    columns,
    state: { sorting, globalFilter },
    onSortingChange: setSorting,
    onGlobalFilterChange: setGlobalFilter,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
  });

  const rows = table.getRowModel().rows;

  return (
    <div className="space-y-2">
      {searchPlaceholder ? (
        <div className="flex items-center justify-between gap-2">
          <input
            value={globalFilter}
            onChange={(event) => setGlobalFilter(event.target.value)}
            placeholder={searchPlaceholder}
            className="h-7 w-56 rounded border border-border bg-background px-2 text-xs outline-none focus:ring-1 focus:ring-ring"
          />
          <span className="font-mono text-[10px] text-muted-foreground">
            {rows.length} / {data.length}
          </span>
        </div>
      ) : null}

      <div
        className="overflow-auto rounded border"
        style={maxHeight ? { maxHeight } : undefined}
      >
        <table className="w-full border-collapse text-xs">
          <thead className="sticky top-0 bg-card">
            {table.getHeaderGroups().map((headerGroup) => (
              <tr key={headerGroup.id} className="border-b">
                {headerGroup.headers.map((header) => {
                  const canSort = header.column.getCanSort();
                  const sorted = header.column.getIsSorted();
                  return (
                    <th
                      key={header.id}
                      scope="col"
                      className="whitespace-nowrap px-2 py-1.5 text-left text-[10px] font-medium uppercase tracking-wider text-muted-foreground"
                    >
                      {header.isPlaceholder ? null : canSort ? (
                        <button
                          type="button"
                          onClick={header.column.getToggleSortingHandler()}
                          className="flex items-center gap-1 transition-colors hover:text-foreground"
                        >
                          {flexRender(header.column.columnDef.header, header.getContext())}
                          {sorted === "asc" ? (
                            <ArrowUp className="h-2.5 w-2.5" aria-hidden="true" />
                          ) : sorted === "desc" ? (
                            <ArrowDown className="h-2.5 w-2.5" aria-hidden="true" />
                          ) : (
                            <ChevronsUpDown className="h-2.5 w-2.5 opacity-40" aria-hidden="true" />
                          )}
                        </button>
                      ) : (
                        flexRender(header.column.columnDef.header, header.getContext())
                      )}
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td
                  colSpan={columns.length}
                  className="px-2 py-4 text-center font-mono text-[11px] text-muted-foreground"
                >
                  {emptyLabel ?? "NO DATA"}
                </td>
              </tr>
            ) : (
              rows.map((row, index) => (
                <tr
                  key={rowKey ? rowKey(row.original, index) : row.id}
                  className={cn("border-b last:border-0 align-top", "hover:bg-accent/40")}
                >
                  {row.getVisibleCells().map((cell) => (
                    <td key={cell.id} className="px-2 py-1.5">
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </td>
                  ))}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
