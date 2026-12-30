import { describe, expect, it } from 'vitest';
import { documentToMarkdown, renderReportHtml } from '../src/lib/reports/format.js';
import { createReportDocument } from '../src/lib/reports/format.js';
import { reportVisualEvidence } from '../src/lib/reports/visual-evidence.js';

const chart = {
  version: 1, kind: 'bar', title: '经营贡献比较', takeaway: '保留原始值与缺失项', unit: '万元',
  chart_id: 'a'.repeat(32), run_id: 'b'.repeat(32), snapshot_hash: 'c'.repeat(64), source_label: '核定计算',
  category: '项目', value_columns: ['金额'], series: {
    columns: [{ name: '项目', type: 'VARCHAR' }, { name: '金额', type: 'DECIMAL' }],
    rows: [{ 项目: '住宅', 金额: '123.4500' }, { 项目: '商业', 金额: '-25.0120' }, { 项目: '待核对', 金额: null }],
  },
};
const flow = {
  version: 1, kind: 'flow', title: '预算复核流程', takeaway: '复核通过后形成文稿', source_label: '作者分析',
  steps: [{ label: '核对范围', detail: '检查组织与期间', connector: '口径一致' }, { label: '形成判断', detail: '说明差异驱动', connector: '' }],
};
const document = createReportDocument([{ type: 'reportVisual', attrs: { visual: chart } }, { type: 'reportVisual', attrs: { visual: flow } }]);

describe('report visual export integration', () => {
  it('renders controlled SVG and exact source data in offline HTML', () => {
    const html = renderReportHtml(document, '经营分析');
    expect(html.match(/<svg\b/g)).toHaveLength(2);
    expect(html).toContain('report-visual-data');
    for (const value of ['123.4500', '-25.0120', '待核对', '万元', '核定计算', '口径一致']) expect(html).toContain(value);
    expect(html).toContain('break-inside:avoid');
    expect(html).not.toMatch(/<script\b|<foreignObject\b|<iframe\b/);
    expect(html).toContain(chart.snapshot_hash);
    const article = html.match(/<article[^>]*>([\s\S]*?)<\/article>/)?.[1];
    expect(article).toBeDefined();
    expect(article).not.toContain(chart.chart_id);
  });

  it('keeps the chart, run and content digest together in the receipt', () => {
    const evidence = reportVisualEvidence(document);
    expect(evidence).toHaveLength(1);
    for (const key of [chart.chart_id, chart.run_id, chart.snapshot_hash]) expect(evidence[0]).toContain(key);
  });

  it('retains values, unit, source and relationships in the Markdown fallback', () => {
    const md = documentToMarkdown(document);
    for (const value of ['123.4500', '-25.0120', '万元', '核定计算', '口径一致', '作者分析']) expect(md).toContain(value);
  });


});
