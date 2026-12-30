import { useState } from 'react';
import { request, useAction, type Session } from '../web/api.js';
import { Button } from '../components/ui/button.js';
import { Input } from '../components/ui/input.js';
import type { CertifiedFigure } from './ScopedFigures.js';

const names: Record<string, string> = {
  revenue: '营业收入', cost: '营业成本', gross_profit: '毛利', operating_profit: '营业利润',
  ar_end: '期末应收', ar_begin: '期初应收', period_expense: '期间费用', provision: '坏账准备', impairment: '减值损失',
};
export function metricName(metric: string) {
  return Object.hasOwn(names, metric) ? names[metric] : metric;
}

const normalize = (value: string) => value.toLowerCase().replace(/\s+/g, '');
export function lookup(rows: CertifiedFigure[], question: string) {
  const request = normalize(question).replace(/^请问/, '').replace(/[？?。]$/, '').replace(/(是多少|多少)$/, '');
  if (!request) return [];
  return rows.filter(row => {
    const org = normalize(row.organization);
    const metrics = [row.metric, metricName(row.metric)];
    return request === org || metrics.some(metric => {
      const key = normalize(metric);
      return request === key || request === org + key || request === org + '的' + key;
    });
  });
}

type Answer = { metric:string; organization:string; value:string; unit:string; evidence_label?:string;
  source_id?:string; source_ids?:string[] };
export function ScopedLookup({ rows, open, period, session }: {
  rows: CertifiedFigure[]; open: (id:string)=>void; period:{period:string;version:number}; session:Session;
}) {
  const [question, setQuestion] = useState('');
  const [history, setHistory] = useState<{ question:string; answers:Answer[] }[]>([]);
  const { perform, error, pending } = useAction();
  const first = rows[0];
  async function ask() {
    const text = question.trim();
    const last = history.at(-1)?.answers ?? [];
    const previous = last.every(row=>row.organization===last[0]?.organization) ? last[0]?.source_id : undefined;
    const data = await request<{answers:Answer[]}>('/api/scoped/ask', session,
      {...period, question:text, previous_source:previous});
    setHistory(turns => [...turns.filter(turn=>turn.answers.length).slice(-9), {question:text, answers:data.answers}]);
    setQuestion('');
  }
  return <section className="wa-card wa-stack" aria-label="查数助手">
    <h2>查数助手</h2>
    <p>按本期可见数据回答组织、指标、合计和收缴率问题。{first && '例如“'+first.organization+'的'+metricName(first.metric)+'是多少？”'}
      {rows.some(row=>row.kind==='basis') && '也可问“收入最高的是哪家？”，再追问“那成本呢？”'}</p>
    <form className="scoped-figures__filters" onSubmit={event => {
      event.preventDefault();
      if (question.trim()) void perform(ask);
    }}>
      <Input aria-label="查询可信数字" value={question} maxLength={150} disabled={pending}
        onChange={event => setQuestion(event.target.value)} />
      <Button type="submit" disabled={pending || !question.trim()}>查数</Button>
    </form>
    {error && <p role="alert">{error}</p>}
    <div className="wa-stack" role="status">
      {history.map((turn,i)=><div key={i}>
        {turn.answers.length > 0 && <strong>{turn.question}</strong>}
        {!turn.answers.length && <p>没有匹配的可见数字。请核对本期的组织和指标名称。</p>}
        {turn.answers.map((row,index) => <div key={index}>
          {row.organization} · {metricName(row.metric)}　<strong className="fnd-figure">{row.value} {row.unit}</strong>
          {'　'}{row.evidence_label}　{(row.source_ids ?? (row.source_id ? [row.source_id] : [])).map((id,n)=>
            <button key={id} className="wa-link" onClick={() => open(id)}>核对出处{row.source_ids && n+1}</button>)}
        </div>)}
      </div>)}
      {pending && '正在核对当前授权范围…'}
    </div>
  </section>;
}
