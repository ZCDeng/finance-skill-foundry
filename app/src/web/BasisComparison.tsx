import { useState } from 'react';
import { Button } from '@/components/boardui/base/buttons/button.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { canEdit } from './menu.js';
import { periodPath, periodTitle, request, useRead, type Workspace } from './api.js';

type Value = {
  field: string;
  before: string | null;
  beforeUnit: string | null;
  after: string | null;
  afterUnit: string | null;
  delta: string | null;
};
type Comparison = {
  label: string;
  warnings: string[];
  evidence: { items: Value[]; before: {version:number}; after: {version:number;basisId:string} };
};

function number(value:string|null, unit:string|null) {
  return value == null ? '—' : value + ' ' + (unit ?? '');
}

export function BasisComparison({ w }: {w:Workspace}) {
  const { period, basis, periods, task, session } = w;
  const [selection, choose] = useState('');
  const allowed = period && !period.sample && !w.readOnly && canEdit(session.user.role)
    && task?.id === period.task_id && !session.user.organizations?.length;
  const previous = !allowed || !period ? [] : periods.windows.filter(row =>
    !row.sample && row.task_id === period.task_id && row.period === period.period && row.version < period.version);
  const selected = previous.find(row => row.id === selection);
  const url = period && selected && basis?.status === 'confirmed'
    ? periodPath(period, 'basis/compare/' + encodeURIComponent(selected.id)) : undefined;
  const {data,error} = useRead(url && url + '/' + basis?.id, () => request<Comparison>(url!));
  if (!previous.length || !period || basis?.status !== 'confirmed') return null;
  return <section className="wa-card wa-stack" aria-label="同月版本对照">
    <div className="wa-split"><h2>同月版本对照</h2>
      <label>对照版本　<NativeSelect value={selected?.id ?? ''} onChange={e=>choose(e.target.value)}>
        <option value="">选择历史版本</option>
        {previous.map(p=><option key={p.id} value={p.id}>{periodTitle(p)}</option>)}
      </NativeSelect></label>
    </div>
    {!url ? <p>只比较两版已确认的财务基数。旧版资料不会加入当前计算。</p>
      : error ? <p role="alert">{error}</p>
      : !data ? <p role="status">正在核对版本…</p>
      : data.evidence.after.basisId !== basis.id ? <p role="alert">基数已更新，请刷新页面后重选。</p>
      : <>
        <div className="wa-table"><table aria-label="基数差额">
          <thead><tr><th>项目</th><th>对照 v{data.evidence.before.version}</th>
            <th>当前 v{data.evidence.after.version}</th><th>当前减对照</th></tr></thead>
          <tbody>{data.evidence.items.map(row=><tr key={row.field}>
            <td>{row.field}</td><td>{number(row.before,row.beforeUnit)}</td>
            <td>{number(row.after,row.afterUnit)}</td><td>{number(row.delta,row.afterUnit)}</td>
          </tr>)}</tbody>
        </table></div>
        {data.warnings.map(value=><p key={value}>{value}</p>)}
        <div className="wa-actions">
          <Button size="small" variant="secondary" onClick={()=>void w.ask(
            '请按已选两版的生效基数核对变化。分开列示两版金额、方向、缺项和需重新核实的结论，不沿用旧版签名。',
            undefined, {context:{scene:'variance',refs:[{kind:'basis_comparison',beforePeriodId:selection}]}})}>
            核对版本差额
          </Button>
        </div>
      </>}
  </section>;
}
