import { NativeSelect } from '@/components/ui/native-select.js';
import { Input } from '@/components/ui/input.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { useState } from 'react';
import { periodPath, request, useAction, useRead, type Workspace } from './api.js';
import { canEdit } from './menu.js';
import { BusinessAsk } from './BusinessAsk.js';

type Draft = {
  id:string; revision:number; status:'pending'|'confirmed'; amount:string; debit:string; credit:string; note:string;
  source_run_id:string; source_difference?:string; created_at:string; created_by?:string; edited_by?:string;
  confirmed_by?:string; confirmed_at?:string; policy_id?:string; aging_id?:string;
};

function selectionKey(w:Workspace) {
  return ['provision-journal',w.session.workspaceId,w.session.user.id,w.session.user.role,w.period!.id].join('/');
}

export function openJournal(w:Workspace, id:string) {
  sessionStorage.setItem(selectionKey(w),id);
  w.go('close/journal');
}

function Journal({draft,w,reload}:{draft:Draft;w:Workspace;reload:()=>void}) {
  const {pending,error,notice,perform}=useAction();
  const [dirty,setDirty]=useState(false);
  const confirmed=draft.status==='confirmed';
  const editable=!w.readOnly && !confirmed && canEdit(w.session.user.role);
  const review=(action:'edit'|'confirm',values:Record<string,unknown>={})=>void perform(async()=>{
    await request(periodPath(w.period!,'provision-journals/'+draft.id+'/'+action),w.session,
      {...values,revision:draft.revision});
    reload();
  },action==='edit'?'已保存草稿。':'经理已确认，未过账。');
  return <form className="wa-stack" onSubmit={e=>{
    e.preventDefault();
    if (dirty && editable) review('edit',Object.fromEntries(new FormData(e.currentTarget)));
  }}>
    <p role="status">{confirmed?'已确认 · 未过账':'待经理确认 · 未过账'}　修订 {draft.revision}
      {draft.edited_by && '　修改人 '+draft.edited_by}{draft.confirmed_by && '　确认人 '+draft.confirmed_by}</p>
    <p>来源测算 {draft.source_run_id}{draft.source_difference != null && '　原始差额 '+draft.source_difference+' 元'}</p>
    {draft.source_run_id && !dirty && w.basis?.status==='confirmed' &&
      <BusinessAsk w={w} topic="provision" disabled={pending} refs={[{kind:'run',runId:draft.source_run_id}]}
        question="请从这次准备测算核对账面数、经理确认的政策和估算差额，说明补提或转回的依据。仅引用来源测算，未附分录草稿，不确认或过账。">核对分录来源</BusinessAsk>}
    <div className="wa-form" onChange={()=>setDirty(true)}>
      {([['debit','借方科目'],['credit','贷方科目'],['amount','金额（元）'],['note','摘要']] as const).map(([key,label])=>
        <label key={key}>{label}<Input name={key} defaultValue={draft[key]} readOnly={!editable || pending}
          type={key==='amount'?'number':'text'} step={key==='amount'?'any':undefined} min={key==='amount'?0:undefined}
          maxLength={key==='note'?500:100} required={key!=='note'}/></label>)}
    </div>
    {editable && <div className="wa-actions">
      <BoardButton type="submit" variant="secondary" disabled={!dirty || pending}>保存修改</BoardButton>
      {w.session.user.role==='manager' && <BoardButton variant="primary" type="button" disabled={dirty || pending}
        onClick={()=>review('confirm')}>确认分录草稿</BoardButton>}
      {dirty && <span>修改后请先保存，再由经理确认。</span>}
    </div>}
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}　<Button type="button" variant="link" onClick={reload}>重新读取</Button></p>}
  </form>;
}

export function ProvisionJournals({w}:{w:Workspace}) {
  const [stamp,setStamp]=useState(0);
  const [selected,setSelected]=useState(()=>sessionStorage.getItem(selectionKey(w)));
  const path=periodPath(w.period!,'provision-journals');
  const {data,error}=useRead(canEdit(w.session.user.role)?path:undefined,()=>request<{drafts:Draft[]}>(path),stamp);
  if (!canEdit(w.session.user.role)) return null;
  const draft=data?.drafts.find(d=>d.id===selected) ?? data?.drafts[0];
  return <section className="wa-card wa-stack">
    <div className="wa-split"><h2>坏账准备分录草稿</h2>
      <Button variant="link" onClick={()=>w.go('fin/provision')}>查看坏账准备测算</Button></div>
    {error ? <p role="alert">{error}</p> : !data ? <p role="status">正在读取分录…</p> :
      !draft ? <p>本期尚未起草补提或转回分录。</p> : <>
        <label>选择草稿　<NativeSelect value={draft.id} onChange={e=>setSelected(e.target.value)}>
          {data.drafts.map(d=><option key={d.id} value={d.id}>{d.status==='confirmed'?'已确认':'待确认'} · {d.created_at} · {d.amount} 元 · {d.id.slice(0,8)}</option>)}
        </NativeSelect></label>
        <Journal key={draft.id+':'+draft.revision} draft={draft} w={w} reload={()=>setStamp(v=>v+1)}/>
      </>}
  </section>;
}
