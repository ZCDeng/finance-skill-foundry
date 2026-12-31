import { Input } from '@/components/ui/input.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { createUniver, LocaleType, LifecycleStages, type ICellData, type IRange, type IWorkbookData } from '@univerjs/presets';
import { UniverSheetsCorePreset } from '@univerjs/preset-sheets-core';
import zhCN from '@univerjs/preset-sheets-core/locales/zh-CN';
import '@univerjs/preset-sheets-core/lib/index.css';
import type { PreviewSpec, WorkbookPage } from '../bridge.js';
import { request, message } from '../web/api.js';

type Cell = WorkbookPage['cells'][number];
type Point = {row:number;column:number};
type Result = Point & {address:string};
type Tile = {workbook:IWorkbookData;inspect:Record<string,Cell>;bounds:WorkbookPage['bounds'];focus:WorkbookPage['focus_bounds']};
type Sum = {sum:string;count:number};
const tiles = (from:number,to:number,step:number) => Array.from({length:Math.floor(to/step)-Math.floor(from/step)+1},(_,i)=>(Math.floor(from/step)+i)*step+1);

function address(row:number,column:number) {
  let name='';
  for (let i=column; i>0; i=Math.floor((i-1)/26)) name=String.fromCharCode(65+(i-1)%26)+name;
  return name+row;
}

export default function UniverWorkbook({preview,fallback}:{preview:PreviewSpec;fallback:ReactNode}) {
  const [sheet,select]=useState(preview.page.sheet);
  const [frozen,freeze]=useState<boolean>();
  const [failed,fail]=useState('');
  const [warning,warn]=useState('');
  const [ready,setReady]=useState(false);
  const [matches,setMatches]=useState<Result[]>([]);
  const [sum,setSum]=useState<Sum>();
  const [cell,inspect]=useState<Cell>();
  const [selected,mark]=useState('');
  const [query,setQuery]=useState('');
  const canvas=useRef<HTMLDivElement>(null);
  const jump=useRef<(p:Point)=>void>(()=>{});
  const root='/api/tasks/'+encodeURIComponent(preview.task)+'/workbooks/'+encodeURIComponent(preview.sha256);
  const params='?sheet='+encodeURIComponent(sheet);
  const focus=sheet===preview.page.sheet ? preview.page.focus_bounds : null;
  const original = {row:focus?.min_row??1,column:focus?.min_col??1};
  const searchTicket=useRef(0);
  useEffect(()=>{
    if (failed) return;
    let disposed=false;
    const subscriptions: {dispose():void}[]=[];
    const host=canvas.current!;
    const requests=new Map<string,Promise<Tile>>();
    let current=0;
    let scrolling=0;
    let sumTimer=0;
    const inspectors=new Map<string,Cell>();
    const initial=focus ? '&focus='+address(focus.min_row,focus.min_col)+':'+address(focus.max_row,focus.max_col) : '';
    function load(row:number,column:number,extra='') {
      const url=root+params+'&row='+row+'&column='+column+extra;
      let read=requests.get(url);
      if (!read) {
        read=request<Tile>(url).catch(e=>{requests.delete(url);throw e;});
        requests.set(url,read);
      }
      return read;
    }
    async function mount() {
      const first=await load(1,1,initial);
      if (disposed) return;
      const {univer,univerAPI}=createUniver({locale:LocaleType.ZH_CN,locales:{[LocaleType.ZH_CN]:zhCN},
        presets:[UniverSheetsCorePreset({container:host,header:false,toolbar:false,formulaBar:false,contextMenu:false,footer:false,
          disableAutoFocus:true,sheets:{enableFillHandle:false}})]});
      subscriptions.push(univer);
      const source=first.workbook.sheets.source!;
      if (frozen!==undefined) {
        const count=frozen?1:0;
        source.freeze={xSplit:count,ySplit:count,startRow:count||-1,startColumn:count||-1};
      }
      const rendered = new Promise<void>(resolve=>{
        subscriptions.push(univerAPI.addEvent(univerAPI.Event.LifeCycleChanged, ({stage})=>{
          if (stage >= LifecycleStages.Rendered) resolve();
        }));
      });
      const workbook=univerAPI.createWorkbook(first.workbook);
      const permission=workbook.getWorkbookPermission();
      await permission.setMode('viewer');
      await rendered;
      if (disposed) return;
      if (permission.canEdit()) throw new Error('未能启用只读权限。');
      const grid=workbook.getActiveSheet();
      const matrix=grid.getSheet().getCellMatrix();
      const hydrated=new Set<string>();
      function apply(tile:Tile) {
        if(disposed)return;
        const data=tile.workbook.sheets.source!.cellData!;
        for(const [row,cols] of Object.entries(data)) {
          for(const [col,value] of Object.entries(cols)) matrix.setValue(Number(row),Number(col),value as ICellData);
        }
        for (const [name,record] of Object.entries(tile.inspect)) inspectors.set(name,record);
        grid.refreshCanvas();
      }
      for (const [name,record] of Object.entries(first.inspect)) inspectors.set(name,record);
      async function hydrate(row:number,col:number) {
        const id=row+':'+col;
        if (hydrated.has(id)) return;
        const tile=await load(row,col);
        if (!hydrated.has(id)) { apply(tile); hydrated.add(id); }
      }
      async function viewport() {
        const range=grid.getVisibleRange();
        if (!range || disposed) return;
        const height=source.rowCount!, width=source.columnCount!;
        const rows=tiles(Math.max(0,range.startRow),Math.min(height-1,range.endRow),64);
        const cols=tiles(Math.max(0,range.startColumn),Math.min(width-1,range.endColumn),32);
        await Promise.all(rows.flatMap(r=>cols.map(c=>hydrate(r,c))));
      }
      async function selectedRange(range:IRange) {
        const ticket=++current;
        const {startRow,endRow,startColumn,endColumn}=range;
        const top=startRow+1,bottom=endRow+1,left=startColumn+1,right=endColumn+1;
        const name=address(top,left);
        mark(name);setSum(undefined);inspect(inspectors.get(name));
        window.clearTimeout(sumTimer);
        if (bottom>top || right>left) sumTimer=window.setTimeout(()=>{
          void request<Sum>(root+'/sum'+params+'&'+new URLSearchParams({top:String(top),bottom:String(bottom),left:String(left),right:String(right)}))
            .then(value=>{if(!disposed && ticket===current)setSum(value);})
            .catch(e=>{if(!disposed && ticket===current)warn(message(e));});
        },150);
        if(!inspectors.has(name)){
          await hydrate(Math.floor(startRow/64)*64+1,Math.floor(startColumn/32)*32+1);
          if(!disposed && ticket===current) inspect(inspectors.get(name));
        }
      }
      jump.current=({row,column})=>{
        const originalRange=focus && focus.min_row===row && focus.min_col===column;
        const selection=grid.getRange(row-1,column-1,originalRange?focus.max_row-row+1:1,originalRange?focus.max_col-column+1:1);
        grid.setActiveRange(selection);
        grid.scrollToCell(Math.max(row-4,0),Math.max(column-3,0));
        void selectedRange(selection.getRange()).catch(e=>warn(message(e)));
      };
      subscriptions.push(workbook.onSelectionChange(ranges=>{
        if(ranges.length)void selectedRange(ranges[0]).catch(error=>warn(message(error)));
      }));
      subscriptions.push(univerAPI.addEvent(univerAPI.Event.Scroll,()=>{
        cancelAnimationFrame(scrolling);
        scrolling=requestAnimationFrame(()=>void viewport().catch(error=>warn(message(error))));
      }));
      setReady(true);
      scrolling=requestAnimationFrame(()=>{if(!disposed){jump.current(original);void viewport().catch(error=>warn(message(error)));}});
    }
    setReady(false);setMatches([]);inspect(undefined);setSum(undefined);warn('');
    void mount().catch(error=>{if(!disposed)fail(message(error));});
    return ()=>{
      disposed=true;searchTicket.current++;cancelAnimationFrame(scrolling);window.clearTimeout(sumTimer);
      for (const item of subscriptions.reverse()) item.dispose();
      jump.current=()=>{};
    };
  },[root,params,focus,frozen,failed]);
  if(failed)return <><p className="wa-notice">连续预览不可用，已切换到分页检查。{failed}</p>{fallback}</>;
  return <section className="workbook-preview" role="region" aria-label="工作簿只读预览" aria-busy={!ready}>
    <form className="wa-actions wa-book-tools" onSubmit={e=>{
      e.preventDefault();
      const ticket=++searchTicket.current;
      void request<{matches:Result[]}>(root+'/search'+params+'&text='+encodeURIComponent(query.trim()))
        .then(({matches})=>{if(ticket!==searchTicket.current)return;setMatches(matches);warn(matches.length?'':'未找到匹配单元格');
          if(matches.length)jump.current(matches[0]);}).catch(error=>warn(message(error)));
    }}>
      <NativeSelect aria-label="工作表" value={sheet} onChange={e=>select(e.target.value)}>
        {preview.page.sheets.map(s=><option key={s}>{s}</option>)}</NativeSelect>
      <Input aria-label="表内搜索" placeholder="搜索当前工作表" maxLength={200} required value={query} onChange={e=>setQuery(e.target.value)}/>
      <BoardButton type="submit" variant="secondary" disabled={!ready || !query.trim()}>搜索</BoardButton>
      {matches.length>0 && <NativeSelect aria-label="搜索结果" onChange={e=>jump.current(matches[Number(e.target.value)])}>
        {matches.map((m,i)=><option key={m.address} value={i}>{m.address}</option>)}</NativeSelect>}
      <BoardButton type="button" variant="secondary" disabled={!ready} onClick={()=>freeze(!frozen)}>{frozen?'取消冻结':'冻结首行首列'}</BoardButton>
      {preview.excel_range && <Button type="button" variant="link" onClick={()=>sheet===preview.page.sheet?jump.current(original):select(preview.page.sheet)}>回到来源</Button>}
    </form>
    <div className="workbook-inspector" role="group" aria-label="单元格检查栏">
      <strong>{selected}</strong>
      <dl>
        <div><dt>显示值</dt><dd>{cell?.display || '空白'}</dd></div>
        <div><dt>公式</dt><dd>{cell?.formula ?? '—'}</dd></div>
        <div><dt>归档缓存</dt><dd>{cell?.cached_value ?? (cell?.formula ? '未缓存' : '—')}</dd></div>
        <div><dt>XML 原值</dt><dd>{cell?.exact ?? '—'}</dd></div>
      </dl>
    </div>
    {warning && <p role="status">{warning}</p>}
    <div className="wa-univer" ref={canvas} inert={!ready}/>
    <footer><span>只读 · 使用归档缓存</span>{sum && <span aria-live="polite">框选 {sum.count} 个数值　合计 {sum.sum}</span>}</footer>
  </section>;
}
