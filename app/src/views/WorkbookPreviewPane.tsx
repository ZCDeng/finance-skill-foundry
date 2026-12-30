import { lazy, Suspense, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { bridge, isWebBridge, type PreviewSpec, type WorkbookPage } from '../bridge.js';
import { Button } from '../components/ui/button.js';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../components/ui/tabs.js';
import './WorkbookPreviewPane.css';

type Cell = WorkbookPage['cells'][number];
type WindowRequest = { sheet: string; start_row?: number; start_col?: number; focus_range?: string };

/** Clip spans at page edges so a merge never moves subsequent cells into the wrong column. */
function rowsOf(page: WorkbookPage) {
  const { bounds, focus_bounds: focus } = page;
  const covered = new Set<string>();
  const spans = new Map<string, { rows: number; cols: number }>();
  for (const span of page.merged_spans) {
    const top = Math.max(span.min_row, bounds.min_row);
    const left = Math.max(span.min_col, bounds.min_col);
    const bottom = Math.min(span.min_row + span.row_span - 1, bounds.max_row);
    const right = Math.min(span.min_col + span.col_span - 1, bounds.max_col);
    spans.set(`${top}:${left}`, { rows: bottom - top + 1, cols: right - left + 1 });
    for (let r = top; r <= bottom; r++) {
      for (let c = left; c <= right; c++) if (r !== top || c !== left) covered.add(`${r}:${c}`);
    }
  }
  const rows = new Map<number, { cell: Cell; rows: number; cols: number; highlighted: boolean }[]>();
  for (const cell of page.cells) {
    if (!rows.has(cell.row)) rows.set(cell.row, []);
    const key = `${cell.row}:${cell.column}`;
    if (covered.has(key)) continue;
    const { rows: height, cols } = spans.get(key) ?? { rows: 1, cols: 1 };
    const highlighted = !!focus && cell.row <= focus.max_row && cell.row + height > focus.min_row
      && cell.column <= focus.max_col && cell.column + cols > focus.min_col;
    rows.get(cell.row)!.push({ cell, rows: height, cols, highlighted });
  }
  return Array.from(rows);
}

const UniverWorkbook = lazy(() => import('./UniverWorkbook.js'));

export function WorkbookPreviewPane({ preview }: { preview: PreviewSpec }) {
  const fallback = <ArchivePreview preview={preview}/>;
  return isWebBridge() ? <Suspense fallback={fallback}>
    <UniverWorkbook key={preview.task + preview.sha256 + preview.page.sheet + preview.excel_range} preview={preview} fallback={fallback}/>
  </Suspense> : fallback;
}

function ArchivePreview({preview}: {preview:PreviewSpec}) {
  const [page, setPage] = useState(preview.page);
  const [picked, setPicked] = useState<Cell | null>(null);
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  const request = useRef(0);
  const grid = useRef<HTMLDivElement>(null);
  const focusBox = useRef<HTMLDivElement>(null);
  const rows = useMemo(() => rowsOf(page), [page]);
  const columns = page.cells.slice(0, page.bounds.max_col - page.bounds.min_col + 1);
  const selected = picked ?? rows.flatMap(([, row]) => row).find((entry) => entry.highlighted)?.cell ?? page.cells[0];
  const { bounds, sheet_bounds: total } = page;

  useLayoutEffect(() => {
    const frame = grid.current;
    const table = frame?.querySelector('table');
    if (!frame || !table) return;
    frame.closest('[role="region"]')?.querySelector('[role="tab"][aria-selected="true"]')
      ?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
    frame.scrollLeft = 0;
    frame.scrollTop = 0;
    const area = page.focus_bounds;
    const outline = focusBox.current;
    if (!area || !outline) return;
    // The cited rectangle can end within a merged cell. Measure the column
    // headers and actual rows, independent of the visible cells' spans.
    const measure = (center: boolean) => {
      const head = table.tHead!.rows[0].cells;
      const rows = table.tBodies[0].rows;
      const first = head[area.min_col - bounds.min_col + 1];
      const last = head[area.max_col - bounds.min_col + 1];
      const from = rows[area.min_row - bounds.min_row];
      const to = rows[area.max_row - bounds.min_row];
      const left = first.offsetLeft;
      const top = from.offsetTop;
      const width = last.offsetLeft + last.offsetWidth - left;
      const height = to.offsetTop + to.offsetHeight - top;
      Object.assign(outline.style, { left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px` });
      if (center) {
        frame.scrollLeft = left + (width - frame.clientWidth - head[0].offsetWidth) / 2;
        frame.scrollTop = top + (height - frame.clientHeight - first.offsetHeight) / 2;
      }
    };
    measure(true);
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => measure(false));
    observer?.observe(table);
    return () => observer?.disconnect();
  }, [page, bounds]);

  async function load(next: WindowRequest) {
    const id = ++request.current;
    setProblem('');
    if (next.sheet === preview.page.sheet && !next.start_col && !next.start_row) {
      setPicked(null);
      setBusy(false);
      setPage({ ...preview.page });
      return;
    }
    setBusy(true);
    try {
      const answer = await bridge()?.previewPage?.(preview.task, preview.sha256, next);
      if (id !== request.current) return;
      if (!answer?.ok) {
        setProblem(answer?.message ?? '无法读取这张工作表。');
        return;
      }
      setPicked(null);
      setPage(answer.value);
    } catch {
      if (id === request.current) setProblem('暂时无法读取这张工作表，请重试。');
    } finally {
      if (id === request.current) setBusy(false);
    }
  }

  const step = (row: number, col: number) => void load({
    sheet: page.sheet,
    start_row: Math.max(1, row < 0 ? bounds.min_row - page.page_rows : row > 0 ? bounds.max_row + 1 : bounds.min_row),
    start_col: Math.max(1, col < 0 ? bounds.min_col - page.page_columns : col > 0 ? bounds.max_col + 1 : bounds.min_col),
  });
  return (
    <section className="workbook-preview" role="region" aria-label="工作簿只读预览" aria-busy={busy}>
      <Tabs value={page.sheet} onValueChange={(sheet) => void load({ sheet })}>
        <div className="workbook-tabs">
          <TabsList aria-label="工作表" className="gap-x-4 gap-y-0">
            {page.sheets.map((sheet) => <TabsTrigger key={sheet} value={sheet}>{sheet}</TabsTrigger>)}
          </TabsList>
        </div>
        <div className="workbook-inspector" role="group" aria-label="单元格检查栏">
          <strong>{selected.address}</strong>
          <dl>
            <div><dt>显示值</dt><dd>{selected.display || '空白'}</dd></div>
            <div><dt>公式</dt><dd>{selected.formula ?? '—'}</dd></div>
            <div><dt>归档缓存</dt><dd>{selected.cached_value ?? (selected.formula ? '未缓存' : '—')}</dd></div>
            <div><dt>XML 原值</dt><dd>{selected.exact ?? '—'}</dd></div>
          </dl>
        </div>
        {problem && <p role="alert">{problem}</p>}
        <TabsContent value={page.sheet} aria-label={page.sheet}>
          <div className="workbook-grid" ref={grid} tabIndex={0}>
            <table aria-label={page.sheet}>
              <colgroup><col />{columns.map((cell) => <col key={cell.column} />)}</colgroup>
              <thead><tr><th aria-label="行号" />{columns.map((cell) =>
                <th key={cell.column} scope="col">{cell.column_letter}</th>)}</tr></thead>
              <tbody>{rows.map(([number, row]) => <tr key={number}>
                <th scope="row">{number}</th>
                {row.map(({ cell, rows: height, cols, highlighted }) =>
                  <td key={cell.address} data-cell={cell.address} data-highlighted={highlighted || undefined}
                    data-selected={cell === selected || undefined} data-kind={cell.kind}
                    rowSpan={height} colSpan={cols}>
                    <button type="button" title={cell.display} aria-label={`${cell.address} ${cell.display}`}
                      onClick={() => setPicked(cell)}>{cell.display}</button>
                  </td>)}
              </tr>)}</tbody>
            </table>
            {page.focus_bounds && <div className="workbook-focus" aria-hidden ref={focusBox} />}
          </div>
        </TabsContent>
      </Tabs>
      <footer>
        <span aria-live="polite">{busy ? '读取中…' : `${page.range} · 共 ${total.max_row} 行 × ${total.max_col} 列`}</span>
        {preview.excel_range && <Button size="sm" variant="ghost" onClick={() => void load({ sheet: preview.page.sheet })}>回到 {preview.excel_range}</Button>}
        <Button size="sm" variant="outline" disabled={busy || bounds.min_col === 1} onClick={() => step(0, -1)}>前列</Button>
        <Button size="sm" variant="outline" disabled={busy || bounds.max_col >= total.max_col} onClick={() => step(0, 1)}>后列</Button>
        <Button size="sm" variant="outline" disabled={busy || bounds.min_row === 1} onClick={() => step(-1, 0)}>上一页</Button>
        <Button size="sm" variant="outline" disabled={busy || bounds.max_row >= total.max_row} onClick={() => step(1, 0)}>下一页</Button>
      </footer>
    </section>
  );
}
