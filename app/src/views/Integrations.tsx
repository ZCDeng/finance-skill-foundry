import { Checkbox } from '@/components/boardui/base/checkbox/checkbox.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Input } from '@/components/ui/input.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import './integrations.css';
import { useState } from 'react';
import { request, useAction, useRead, type Session } from '../web/api.js';

type Token = {id:string; name:string; scope:'push'|'inbox'|'certified'; owner:string; revoked:boolean};
type Config = {
  admin:boolean; manager:boolean; workspace:string; events:Record<string,string>;
  subscription: {events?:string[];external?:boolean}; tokens:Token[];
  inbox:{id:string;text:string;link:string;created_at:string;status:string}[];
  channels:{recipient:string;kind:string;approved_by?:string;events:string[]}[];
  imports:{received_at:string;files:string[];actor:string;status:string;reason?:string;issues?:number}[];
  alerts:{id:string;metric:string;operator:string;threshold:string;organization:string}[];
};
type Figure = {kind:string;metric:string;organization:string;value:string;unit:string;
  confirmed_by:string;confirmed_at:string;evidence_label:string;source_id:string;link:string;
  source?:{run_id:string;column:string;row:number;locators:{sheet?:string;excel_range?:string;source_row?:number}[]}};
const root = '/api/integrations/';
const scopes = {push:'上传接口',inbox:'对象存储目录',certified:'可信数字只读接口'};
const delivery:Record<string,string> = {queued:'等待发送',inbox:'站内',sent:'已发送',failed:'外部推送失败'};

export default function Integrations() {
  const params = new URLSearchParams(window.location.search);
  const [revision,refresh] = useState(0);
  const [period,setPeriod] = useState(params.get('period') || '');
  const [version,setVersion] = useState(params.get('version') || '1');
  const [source,setSource] = useState(params.get('certified_source') || '');
  const [secret,setSecret] = useState('');
  const [query,setQuery] = useState(source ? new URLSearchParams({period,version,source_id:source}).toString() : '');
  const auth = useRead('session',()=>request<Session>('/api/session'));
  const state = useRead(auth.data?.workspaceId,()=>request<Config>(root+'me'),revision);
  const figures = useRead(auth.data && query || undefined,()=>request<{figures:Figure[]}>(root+'figures?'+query),revision);
  const {notice,pending,error,perform} = useAction();
  const config = state.data;
  const session = auth.data;
  if (!config || !session) return <p role="status">{state.error || auth.error || '正在读取订阅与通道…'}</p>;
  function post(path:string, data:unknown) {
    return perform(async()=>{
      const saved = await request<{token?:string}>(root+path,session,data);
      if (path === 'tokens') setSecret(saved.token || '');
      refresh(n=>n+1);
    },path==='scan'?'已扫描，请核对导入记录。':'已保存。');
  }
  const signed = figures.data?.figures.filter(r=>r.kind==='card') || [];
  const viewer = session.user.role==='viewer';
  return <div className="wa-stack wa-integrations">
    {(error || figures.error) && <p role="alert">{error || figures.error}</p>}
    {notice && <p role="status">{notice}</p>}
    <section className="wa-card wa-stack">
      <h2>可信数字与出处</h2>
      <form className="wa-form" onSubmit={e=>{e.preventDefault();setSource('');setQuery(new URLSearchParams({period,version}).toString());refresh(n=>n+1)}}>
        <label>期间<Input type="month" value={period} onChange={e=>setPeriod(e.target.value)} required/></label>
        <label>版本<Input type="number" min={1} value={version} onChange={e=>setVersion(e.target.value)} required/></label>
        <BoardButton type="submit" variant="secondary">查看已确认数字</BoardButton>
      </form>
      {figures.data && !figures.data.figures.length && <p>这一版本还没有可见的已确认数字。</p>}
      {figures.data && figures.data.figures.length>0 && <div style={{maxHeight:380,overflow:'auto'}}>
        <table className="wa-table"><thead><tr><th>指标</th><th>组织</th><th>数值</th><th>证据</th><th>签发人</th><th>时间</th></tr></thead>
        <tbody>{figures.data.figures.map(f=><tr key={f.source_id}>
          <td><a href={f.link}>{f.metric}</a></td><td>{f.organization || '合计'}</td>
          <td>{f.value} {f.unit}</td><td>{f.evidence_label}</td><td>{f.confirmed_by}</td><td>{f.confirmed_at}</td>
        </tr>)}</tbody></table></div>}
      {source && figures.data?.figures.map(({source:s,source_id})=><div key={source_id}>
        <p>出处编号　{source_id}</p>
        {s && <><p>运行　{s.run_id}　结果第 {s.row+1} 行　{s.column}</p>
          <p>来源　{s.locators.map(l=>l.excel_range || [l.sheet,l.source_row].filter(Boolean).join(' ')).join('、') || '该结果未附单元格定位'}</p></>}
      </div>)}
      {config.manager && signed.length>0 && <form className="wa-form" onSubmit={e=>{
        e.preventDefault();const q=new URLSearchParams(query);
        void post('alerts',{period:q.get('period'),version:Number(q.get('version')),...Object.fromEntries(new FormData(e.currentTarget))});
      }}>
        <label>已认可的指标<NativeSelect name="source_id">{signed.map(r=><option key={r.source_id} value={r.source_id}>{r.organization} {r.metric}（{r.unit}）</option>)}</NativeSelect></label>
        <label>条件<NativeSelect name="operator"><option value="lt">低于</option><option value="gt">高于</option></NativeSelect></label>
        <label>预警线<Input name="threshold" required type="number" step="any"/></label>
        <BoardButton type="submit" variant="secondary" disabled={pending}>添加预警</BoardButton>
      </form>}
      {config.alerts.map(r=><p key={r.id}>{r.organization} {r.metric} {r.operator==='lt'?'低于':'高于'} {r.threshold} 时提醒</p>)}
    </section>
    <section className="wa-card wa-stack"><h2>我的订阅</h2>
      <form className="wa-stack wa-subscriptions" onSubmit={e=>{
        e.preventDefault();const form=new FormData(e.currentTarget);
        void post('subscriptions',{events:form.getAll('event'),external:form.has('external')});
      }}>
        {Object.entries(config.events).filter(([key])=>!viewer || ['alert','report_published','dashboard_accepted'].includes(key))
          .map(([key,name])=><Checkbox key={key} name="event" value={key} defaultSelected={config.subscription.events?.includes(key)}>{name}</Checkbox>)}
        <Checkbox name="external" defaultSelected={config.subscription.external}>同时推送至管理员配置的外部渠道</Checkbox>
        <div><BoardButton disabled={pending} type="submit" variant="primary">保存订阅</BoardButton></div>
      </form>
      <h3>站内通知</h3>
      {!config.inbox.length && <p>暂无通知。</p>}
      {config.inbox.map(m=><p key={m.id}><a href={m.link}>{m.text}</a>　{m.created_at} · {delivery[m.status]}</p>)}
    </section>
    {config.admin && <section className="wa-card wa-stack"><h2>服务令牌与导入通道</h2>
      <form className="wa-form" onSubmit={e=>{
        e.preventDefault(); const f=new FormData(e.currentTarget);
        void post('tokens',{...Object.fromEntries(f),organizations:String(f.get('organizations')).split(/[,，]/).map(x=>x.trim()).filter(Boolean)});
      }}>
        <label>通道名称<Input name="name" required/></label><label>用途<NativeSelect name="scope">
          {Object.entries(scopes).map(([k,v])=><option key={k} value={k}>{v}</option>)}</NativeSelect></label>
        <label>负责人账号<Input name="owner" defaultValue={session.user.id} required/></label>
        <label>只读令牌的组织范围<Input name="organizations" placeholder="组织 ID 用逗号分隔，留空为全部"/></label>
        <BoardButton disabled={pending} type="submit" variant="primary">创建通道</BoardButton>
      </form>
      {secret && <div role="status"><p>令牌仅显示一次，请复制到安全位置。</p><code>{secret}</code>
        <BoardButton variant="secondary" onClick={()=>setSecret('')}>已保存，隐藏令牌</BoardButton></div>}
      {config.tokens.map(t=><div key={t.id}><strong>{t.name}</strong>　{scopes[t.scope]} · {t.owner}
        {t.revoked ? ' · 已撤销' : <div className="wa-actions">
          <code>{t.scope==='inbox'?'integrations/incoming/'+t.id:root+config.workspace+'/'+t.scope}</code>
          {t.scope==='inbox' && <BoardButton variant="secondary" disabled={pending} onClick={()=>void post('scan',{id:t.id})}>扫描目录</BoardButton>}
          <Button variant="link" disabled={pending} onClick={()=>void post('revoke',{id:t.id})}>撤销通道</Button>
        </div>}</div>)}
      <h3>配置外部推送</h3><p>接收人需先开启外部订阅，财务经理确认内容和频率后生效。</p>
      <form className="wa-form" onSubmit={e=>{e.preventDefault();const form=e.currentTarget;
        void post('channels',Object.fromEntries(new FormData(form))).then(()=>form.reset());}}>
        <label>接收人账号<Input name="recipient" required/></label>
        <label>渠道<NativeSelect name="kind"><option value="email">邮件</option><option value="wecom">企业微信</option>
          <option value="dingtalk">钉钉</option><option value="feishu">飞书</option></NativeSelect></label>
        <label>邮箱或机器人地址<Input name="address" type="password" autoComplete="off" required/></label>
        <BoardButton type="submit" variant="secondary" disabled={pending}>保存渠道</BoardButton>
      </form>
    </section>}
    {config.channels.length>0 && <section className="wa-card wa-stack"><h2>推送审核</h2>
      {config.channels.map(c=><div key={c.recipient}>{c.recipient} · {c.kind} · 每次事件推送一次 · {c.events.map(k=>config.events[k]).join('、')}
        {c.approved_by ? ' · 已确认' : config.manager && <BoardButton disabled={pending} variant="secondary" onClick={()=>void post('approve',{id:c.recipient})}>确认推送</BoardButton>}
      </div>)}
    </section>}
    {config.imports.length>0 && <section className="wa-card wa-stack"><h2>最近导入</h2>
      {config.imports.map((r,i)=><p key={i}>{r.received_at} · {r.actor} · {r.files.join('、')} · {r.reason || '已导入，'+r.issues+' 个问题'}</p>)}
    </section>}
  </div>;
}
