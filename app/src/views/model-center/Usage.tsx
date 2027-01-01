import { useState } from 'react';
import { RiRefreshLine } from '@remixicon/react';
import { Button } from '@/components/boardui/base/buttons/button.js';
import { Input } from '@/components/ui/input.js';
import { request, useRead } from '@/web/api.js';
import { basePath, money, number, type Catalogue, type Choice } from './catalogue.js';
import { Failure, Loading } from './Controls.js';
import { useModelTarget } from './guidance.js';

type Stats = {
  calls: number; failures: number; inputTokens: number; outputTokens: number;
  cost: number; unpriced: number; avgLatencyMs: number;
};
type MonthlyUsage = {
  month: string; totals: Stats; rows: (Stats & Choice)[];
  recent: (Choice & {
    at: string; purpose: string; ok: boolean; error: string | null; latencyMs: number;
    inputTokens: number | null; outputTokens: number | null; cost: number | null;
  })[];
};

const timeZone = 'Asia/Shanghai';
const dateTime = new Intl.DateTimeFormat('zh-CN', {
  timeZone, month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
});
const purposes: Record<string, string> = {
  default: '默认', analysis: '财务分析', draft: '文稿生成', test: '调用测试', child: '子任务', admin: '管理助手',
};
const failures: Record<string, string> = {
  auth: '认证失败', network: '网络异常', timeout: '请求超时', rate_limit: '请求限流', request: '请求错误',
  service: '服务异常', blocked: '内容受限', cancelled: '已取消', unknown: '未知错误',
};

function currentMonth() {
  return new Intl.DateTimeFormat('sv-SE', { timeZone, year: 'numeric', month: '2-digit' }).format(new Date());
}

function estimated(stats: Stats) {
  return stats.calls > 0 && stats.unpriced === stats.calls ? '未计价' : money(stats.cost);
}

function UsageSummary({ totals, config, month, target }: Pick<MonthlyUsage, 'totals' | 'month'> & { config: Catalogue; target?: string }) {
  const limits = month === currentMonth() ? config.policy : {};
  return <section className="wa-card wa-stack" aria-label="月度汇总" data-guide-target={target}>
    <dl className="mc-metrics">
      <div>
        <dt>调用次数</dt><dd>{number(totals.calls)}</dd>
        <dd className={totals.failures ? 'mc-negative' : undefined}>失败 {number(totals.failures)} 次</dd>
      </div>
      <div>
        <dt>Token 总量</dt><dd>{number(totals.inputTokens + totals.outputTokens)}</dd>
        <dd>输入 {number(totals.inputTokens)} · 输出 {number(totals.outputTokens)}</dd>
        {limits.monthlyTokenLimit && <dd>上限 {number(limits.monthlyTokenLimit)}</dd>}
      </div>
      <div>
        <dt>估算费用</dt><dd>{estimated(totals)}</dd>
        <dd>未计价 {number(totals.unpriced)} 次</dd>
        {limits.monthlyCostLimit && <dd>上限 {money(limits.monthlyCostLimit)}</dd>}
      </div>
      <div>
        <dt>平均延迟</dt><dd>{totals.calls ? number(totals.avgLatencyMs) + ' ms' : '—'}</dd>
        <dd>按调用次数平均</dd>
      </div>
    </dl>
    <p className="mc-note">费用按调用时的输入、输出单价估算。缺少单价或 Token 用量的调用不计入费用，实际金额以服务商账单为准。</p>
  </section>;
}

function Details({ data, config }: { data: MonthlyUsage; config: Catalogue }) {
  const providers = new Map(config.providers.map(provider => [provider.id, provider.label]));
  const name = (row: Choice) => <div className="mc-model-cell">
    <span>{row.model}</span><span className="mc-note">{providers.get(row.provider) || row.provider}</span>
  </div>;
  return <>
    <h2>按模型汇总</h2>
    <div className="wa-table mc-table mc-totals">
      <table aria-label="按模型汇总">
        <thead><tr><th>模型 / 服务商</th><th>调用</th><th>失败</th><th>输入 Token</th><th>输出 Token</th>
          <th>平均延迟</th><th>未计价</th><th>估算费用</th></tr></thead>
        <tbody>{data.rows.map(row => <tr key={JSON.stringify([row.provider, row.model])}>
          <th scope="row">{name(row)}</th>
          <td>{number(row.calls)}</td><td>{number(row.failures)}</td>
          <td>{number(row.inputTokens)}</td><td>{number(row.outputTokens)}</td>
          <td>{number(row.avgLatencyMs)} ms</td><td>{number(row.unpriced)}</td><td>{estimated(row)}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <h2>近期调用</h2>
    <div className="wa-table mc-table">
      <table aria-label="近期调用">
        <thead><tr><th>北京时间</th><th>模型 / 服务商</th><th>用途</th><th>结果</th>
          <th>输入 Token</th><th>输出 Token</th><th>延迟</th><th>估算费用</th></tr></thead>
        <tbody>{data.recent.map((row, index) => <tr key={row.at + '-' + index}>
          <td><time dateTime={row.at}>{dateTime.format(new Date(row.at))}</time></td>
          <td>{name(row)}</td><td>{purposes[row.purpose] ?? row.purpose}</td>
          <td className={row.ok ? undefined : 'mc-negative'}>{row.ok ? '成功' :
            (row.error && (failures[row.error] ?? row.error)) || '失败'}</td>
          <td>{row.inputTokens == null ? '—' : number(row.inputTokens)}</td>
          <td>{row.outputTokens == null ? '—' : number(row.outputTokens)}</td>
          <td>{number(row.latencyMs)} ms</td><td>{row.cost == null ? '未计价' : money(row.cost)}</td>
        </tr>)}</tbody>
      </table>
    </div>
  </>;
}

export function Usage({ config }: { config: Catalogue }) {
  const [month, setMonth] = useState(currentMonth);
  const [revision, setRevision] = useState(0);
  const refresh = () => setRevision(current => current + 1);
  const { data, error } = useRead(month ? month + '-' + revision : undefined,
    () => request<MonthlyUsage>(basePath + '/usage?month=' + encodeURIComponent(month)));
  const target = useModelTarget('usage', config, error ? '无法读取本月使用情况，请刷新后重试。'
    : month !== currentMonth() || (data && data.month !== month) ? '统计月份与本月不符，请切回本月后重新检查。' : undefined);
  return <>
    <div className="mc-split">
      <label className="mc-picker">统计月份<Input type="month" value={month}
        onChange={event => setMonth(event.target.value)} /></label>
      <Button variant="secondary" leadingIcon={RiRefreshLine} onClick={refresh} disabled={!month}>刷新</Button>
    </div>
    {!month ? <p className="mc-note">请选择统计月份。</p> : error ? <Failure error={error} refresh={refresh} /> :
      !data ? <Loading>正在读取使用情况…</Loading> : <>
        <UsageSummary totals={data.totals} config={config} month={data.month} target={target} />
        {data.totals.calls ? <Details data={data} config={config} /> :
          <p className="wa-empty">所选月份暂无调用记录。</p>}
      </>}
  </>;
}
