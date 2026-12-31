import { Button } from '@/components/ui/button.js';
import { useState } from 'react';
import { when } from '../bridge.js';
import { request, useRead } from './api.js';

type Channel = {
  id:string; name:string; scope:'push'|'inbox'; owner:string; revoked:boolean;
  latest: null | { received_at:string; actor:string; period:string; files:string[]; issues?:number;
    status:string; version?:number; reason?:string; duplicate?:boolean };
};

export function ChannelActivity({workspace}: {workspace:string}) {
  const [revision,refresh]=useState(0);
  const state=useRead(workspace,()=>request<{channels:Channel[]}>('/api/integrations/imports/latest'),revision);
  return <section className="wa-card wa-stack" aria-label="导入通道">
    <div className="wa-split"><h2>导入通道</h2>
      <Button type="button" variant="link" onClick={()=>refresh(n=>n+1)}>刷新通道记录</Button></div>
    {state.error ? <p role="alert">{state.error}</p> : !state.data ? <p role="status">正在读取导入记录…</p> :
      !state.data.channels.length ? <p>尚未配置导入通道。管理员可以在管理中的集成页配置接口或约定目录。</p> :
      <div className="wa-table"><table><thead><tr><th>通道</th><th>负责人</th><th>最近接收</th>
        <th>期间</th><th>文件</th><th>结果</th><th>导入身份</th></tr></thead>
        <tbody>{state.data.channels.map(({id,name,owner,scope,revoked,latest:r})=><tr key={id}>
          <th>{name} · {scope==='push'?'接口':'目录'}{revoked?'（已撤销）':''}</th><td>{owner}</td>
          <td>{r?when(r.received_at):'尚未接收'}</td><td>{r?.period ?? '—'}</td>
          <td>{r?.files.join('、') || '—'}</td>
          <td>{!r?'—':r.status==='blocked'?r.reason || '未导入':r.duplicate?'重复件，沿用原版':'已导入'}
            {r?.version ? ' · v'+r.version : ''}{r?.issues ? ' · '+r.issues+' 项问题':''}</td>
          <td>{r?.actor ?? '—'}</td></tr>)}</tbody></table></div>}
  </section>;
}
