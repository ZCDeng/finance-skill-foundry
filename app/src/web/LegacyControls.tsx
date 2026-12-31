import { Textarea } from '@/components/ui/textarea.js';
import { Input } from '@/components/ui/input.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { useState } from 'react';
import { request, useAction, type Workspace } from './api.js';

type Result = {id:string;state:string;text?:string};
type WindowRef = {window_id:string;state:string};

export function LegacyControls({w,task,windows,changed}:{w:Workspace;task:string;windows:WindowRef[];changed:()=>void}) {
  const [id,setId]=useState('');
  const [input,setInput]=useState<File[]>([]);
  const [table,setTable]=useState('gl');
  const [question,setQuestion]=useState('');
  const [text,setText]=useState('');
  const {pending,error,notice,perform}=useAction();
  const selected = windows.find(item=>item.window_id===id) ?? windows.at(-1);
  const root = '/api/tasks/'+task+'/windows';
  const manager = w.session.user.role === 'manager';
  const ready = selected && ['Locked','Briefed','FollowUp'].includes(selected.state);
  async function act(command:string) {
    const windowId = selected?.window_id;
    await perform(async()=>{
      const data:Record<string,unknown> = {};
      const tables=table.split(/[,，、]/).map(v=>v.trim()).filter(Boolean);
      if (command==='import'||command==='re-import') {
        const files:Record<string,string>={};
        for (const file of input) {
          const key=file.name.replace(/\.[^.]+$/,'');
          if (Object.hasOwn(files,key)) throw new Error('同一张表只能选择一份文件');
          const form=new FormData();
          form.append('file',file);
          files[key]=(await request<{path:string}>('/api/files',w.session,form)).path;
        }
        data.files=files;
      }
      if (command==='record-questions') data.questions=[{id:'q-'+crypto.randomUUID(),text:question,required_table_ids:tables}];
      if (command==='query-locked') Object.assign(data,{text:question,tables});
      const result=await request<Result>(command==='create'?root:root+'/'+windowId+'/'+command,w.session,data);
      setId(result.id); setText(result.text ?? '');changed();
    }, '已更新期间窗口');
  }
  return <section className="wa-stack">
    <div className="wa-actions">
      <BoardButton variant="secondary" disabled={pending} onClick={()=>act('create')}>新建期间窗口</BoardButton>
      {selected && <NativeSelect aria-label="选择期间窗口" value={selected.window_id}
        onChange={e=>{setId(e.target.value);setText('');}}>
        {windows.map((row,i)=><option key={row.window_id} value={row.window_id}>窗口 {i+1} · {row.state}</option>)}
      </NativeSelect>}
    </div>
    {selected && <>
      <p>文件名对应表名。科目、组织和映射表分别命名为 coa、units 和 map，业务表可用 gl 和 ar。</p>
      <div className="wa-actions">
        <input type="file" aria-label="期间表格" multiple accept=".xlsx,.csv" onChange={e=>setInput(Array.from(e.target.files??[]))}/>
        <BoardButton variant="secondary" disabled={pending||!input.length} onClick={()=>act(ready?'re-import':'import')}>{ready?'另开窗口重新导入':'导入表格'}</BoardButton>
        <BoardButton variant="secondary" disabled={!manager||pending||selected.state!=='Imported'} onClick={()=>act('lock')}>锁定口径</BoardButton>
      </div>
      {ready && <>
        <div className="wa-form">
          <label>使用的表名<Input value={table} onChange={e=>setTable(e.target.value)}/></label>
          <label>本期问题<Input value={question} onChange={e=>setQuestion(e.target.value)}/></label>
        </div>
        <div className="wa-actions">
          <BoardButton variant="secondary" disabled={pending||!question} onClick={()=>act('record-questions')}>登记问题</BoardButton>
          <BoardButton variant="primary" disabled={pending||!manager} onClick={()=>act('emit-brief')}>生成结论稿</BoardButton>
          <BoardButton variant="secondary" disabled={pending||!question} onClick={()=>act('query-locked')}>追问并重算</BoardButton>
          <BoardButton variant="secondary" disabled={pending} onClick={()=>act('workpaper')}>读取底稿</BoardButton>
        </div>
      </>}
    </>}
    {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    {text && <Textarea readOnly rows={12} value={text} aria-label="期间结果"/>}
  </section>;
}
