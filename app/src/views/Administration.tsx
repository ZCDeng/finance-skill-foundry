import { Checkbox } from '@/components/boardui/base/checkbox/checkbox.js';
import { Input } from '@/components/ui/input.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { useEffect, useState } from 'react';
import { webSession } from '../lib/webBridge.js';
import { roleName, type Role } from '../web/menu.js';
import { request, useAction, useRead, type Session } from '../web/api.js';

type Member = {id:string; role:Role; organizations:string[]};
type Settings = {approval:{version:number;require_second_review:boolean};
  retention:{version:number;trash_retention_days:number}; selection:{provider:string;model:string}|null; members:Member[]; storage:string; oidc:boolean; organization:string;
  models:{id:string;label:string;models:{modelId:string}[];hasKey:boolean}[]};
type Entry = {actor:string;role:Role;seq:number;user_id:string;action:string;at:string;target:string};

function MemberRow({member,session,refresh}:{member:Member;session:Session;refresh:()=>void}) {
  const [role,setRole] = useState(member.role);
  const [scope,setScope] = useState(member.organizations.join('、'));
  const {perform,error,pending,notice}=useAction();
  const edit = session.user.role==='admin' && session.user.id!==member.id;
  return <section className="wa-card wa-stack">
    <h3>{member.id}</h3>
    <div className="wa-form">
      <label>工作空间角色<NativeSelect disabled={!edit} value={role} onChange={e=>setRole(e.target.value as Role)}>
        {Object.entries(roleName).map(([key,name])=><option key={key} value={key}>{name}</option>)}
      </NativeSelect></label>
      <label>可见组织（留空可查看全部）<Input disabled={!edit} value={scope}
        onChange={e=>setScope(e.target.value)} placeholder="用顿号分隔组织编号"/></label>
    </div>
    {edit && <BoardButton variant="secondary" disabled={pending} onClick={()=>perform(async()=>{
      await request('/api/admin/members/'+encodeURIComponent(member.id),session,{
        role,organizations:scope.split(/[,，、]/).map(x=>x.trim()).filter(Boolean)});
      refresh();
    },'已保存，成员需重新登录')}>保存权限</BoardButton>}
    {(notice||error) && <p role={error?'alert':'status'}>{error||notice}</p>}
  </section>;
}

function Policy({page,config,session,refresh}:{page:string; config:Settings; session:Session; refresh:()=>void}) {
  const [review,setReview] = useState(config.approval.require_second_review);
  const [days,setDays] = useState(String(config.retention?.trash_retention_days ?? 0));
  useEffect(()=>setReview(config.approval.require_second_review),[config.approval]);
  useEffect(()=>setDays(String(config.retention?.trash_retention_days ?? 0)),[config.retention]);
  const {perform,pending,notice,error}=useAction();
  const save=(data:unknown)=>perform(async()=>{
    await request('/api/admin/'+page,session,data);
    refresh();
  },'已保存');
  const isAdmin = session.user.role==='admin';
  if (page!=='approval' && !isAdmin) return <p role="alert">需要组织管理员权限。</p>;
  return <section className="wa-card wa-stack">
    {page==='approval' && <>
      <h2>差异复核</h2>
      <p>财务基数、计提政策、看板认可和文稿签发须由财务经理完成。助手只能提交提案。</p>
      <Checkbox isSelected={review} onChange={setReview}>全工作空间接受差异后必须由另一位财务经理复核</Checkbox>
      <p>开启后，单个任务不能关闭复核。关闭后保留各任务原有设置，已等待复核的处置仍需复核。</p>
      <BoardButton variant="secondary" disabled={pending || review===config.approval.require_second_review}
        onClick={()=>save({require_second_review:review,expected_version:config.approval.version})}>保存审批策略</BoardButton>
    </>}
    {page==='models' && <>
      <h2>默认推理服务</h2>
      <p>仅可选择服务器已登记的模型。地址和密钥由部署管理员维护。</p>
      {!config.models.length && <p>尚未配置推理服务。</p>}
      {config.models.map(model=><div key={model.id} className="wa-stack">
        <h3>{model.label || model.id} · {model.hasKey?'密钥已配置':'无密钥'}</h3>
        {model.models.map(m=>{
          const selected=config.selection?.provider===model.id && config.selection.model===m.modelId;
          return <div className="wa-split" key={m.modelId}><span>{m.modelId}</span>
            <BoardButton variant="secondary" disabled={pending || selected}
              onClick={()=>save({provider:model.id,model:m.modelId,expected_selection:config.selection ?? null})}>
              {selected?'当前默认':'设为默认'}</BoardButton></div>;
        })}
      </div>)}
    </>}
    {page==='storage' && <>
      <h2>{config.organization} · 回收站保留期</h2>
      <p>记录存储方式为 {config.storage}。工作空间采用{config.oidc?'企业单点登录':'本地或成员凭证登录'}。</p>
      <label>至少保留天数<Input type="number" min="0" max="3650" step="1" value={days} onChange={e=>setDays(e.target.value)}/></label>
      <p>从移入回收站时起计算，0 天允许立即删除。到期后仍需财务经理手动永久删除。</p>
      <BoardButton variant="secondary" disabled={pending || !/^\d+$/.test(days) || Number(days)>3650 ||
        Number(days)===config.retention.trash_retention_days}
        onClick={()=>save({trash_retention_days:Number(days),expected_version:config.retention.version})}>保存保留期</BoardButton>
    </>}
    {(error || notice) && <p role={error?'alert':'status'}>{error || notice}</p>}
    {error && <BoardButton variant="secondary" onClick={refresh}>刷新策略</BoardButton>}
  </section>;
}

export default function Administration({page}:{page:string}) {
  const [rev,refresh]=useState(0);
  const settings=useRead('settings',async()=>({session:await webSession(),config:await request<Settings>('/api/admin')}),rev);
  const log=useRead(page==='audit'?'audit':undefined,()=>request<{rows:Entry[];chain:string}>('/api/admin/audit'),rev);
  if (settings.error || log.error) return <p role="alert">{settings.error || log.error}</p>;
  if (!settings.data) return <p role="status">正在读取权限…</p>;
  const {session,config}=settings.data;
  if (page==='audit') return <div className="wa-stack">
    <div className="wa-split"><p>{log.data ? log.data.chain?'记录校验通过':'尚无操作记录':'正在校验记录…'}</p>
      <BoardButton variant="secondary" onClick={()=>refresh(rev+1)}>刷新</BoardButton></div>
    <div className="wa-table"><table><thead><tr><th>时间</th><th>操作人</th><th>操作</th><th>对象</th></tr></thead>
      <tbody>{log.data?.rows.map(r=><tr key={r.seq}><td>{new Date(r.at).toLocaleString('zh-CN')}</td>
        <td>{r.user_id} · {roleName[r.role]}{r.actor==='assistant'?'（助手）':''}</td><td>{r.action}</td><td>{r.target}</td></tr>)}</tbody></table></div></div>;
  if (['approval','models','storage'].includes(page)) return <Policy key={page}
    page={page} config={config} session={session} refresh={()=>refresh(x=>x+1)}/>;
  if (session.user.role!=='admin') return <p role="alert">需要组织管理员权限。</p>;
  return <div className="wa-stack">{config.members.map(m=><MemberRow key={m.id} member={m} session={session} refresh={()=>refresh(rev+1)}/>)}</div>;
}
