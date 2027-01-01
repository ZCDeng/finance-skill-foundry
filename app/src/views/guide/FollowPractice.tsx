import { DisclosureSummary } from '../../components/Disclosure.js';
import { useState } from 'react';
import { NativeSelect } from '../../components/ui/native-select.js';
import { Button } from '../../components/ui/button.js';
import { unwrap, useAction, type Workspace } from '../../web/api.js';
import { pages, type PageId } from '../../web/menu.js';
import { readCopy, writeCopy } from '../analysis/workingCopy.js';
import { GUIDE_ARTICLES } from './articles.js';
import { askText } from './ask.js';

const route: { page: PageId; instruction: string }[] = [
  { page: 'home', instruction: '先打开参考结果，看一遍本期进度。另建 8 月练习任务后，可以在专题中独立操作。' },
  { page: 'close/health', instruction: '找到「公式体检样本」，展开每类提示，核对异常单元格和引用。' },
  { page: 'data/structure', instruction: '逐份打开套表、预算与合同台账、明细长表，核对表头和汇总行。' },
  { page: 'fin/scope', instruction: '核对期间、组织、单位与币种。已有口径的示例无需重复保存。' },
  { page: 'close/controls', instruction: '先核对控制总数，再看四处差异和处置理由。切到「挡住月结」可单独查看待外部确认的两项。' },
  { page: 'ops/health', instruction: '读本年账单与综合收缴率，比较二者到生死线的距离，再核对风险雷达。' },
  { page: 'ops/collection', instruction: '核对三张明细表及统计截止日。按房产性质、项目分组，点「往下拆」追溯到单笔账单。' },
  { page: 'ops/caliber', instruction: '先查看默认口径。让助手提议将预收和清欠计入综合收缴率，再核对试算结果。经理确认后才会切换口径。' },
  { page: 'fin/variance', instruction: '在预实差异中核对缺失项。继续查看量价分解和 13 周现金，检查异常行。' },
  { page: 'reports/drafts', instruction: '打开文稿和发布前检查。外部经理汇报稿可在导入并保存后到「外部报告复核」核对。' },
  { page: 'reports', instruction: '核对认可卡和情景卡，进入汇报模式翻页，退出后导出一页纸。' },
  { page: 'close/roll', instruction: '选择 8 月月结套表，新月份填 2026-09。将总账银行存款期末余额「02·GL科目余额表!I7」映射到「02·GL科目余额表!E7」，预览后生成并导出副本。另建 9 月练习任务可检查表结构沿用情况。' },
];

export function FollowPractice({ w }: { w: Workspace }) {
  const key = 'faf.practice.' + w.session.workspaceId;
  const [lesson, setLesson] = useState(() => {
    const saved = readCopy<number>(key);
    return typeof saved === 'number' && route[saved] ? saved : 0;
  });
  const { pending, error, perform } = useAction();
  const articles = route.map((_, i) => GUIDE_ARTICLES.find(row => row.id === 'follow-' + (i + 1))!);
  const article = articles[lesson];
  const destination = route[lesson];
  const page = pages.find(row => row.id === destination.page)!;
  const manager = w.session.user.role === 'manager' && !w.mobile;
  const reference = w.periods.windows.find(row => row.sample && row.period === '2026-08');
  const expected = article.body.find(block => block.kind === 'expect');
  const prompt = article.body.find(block => block.kind === 'ask');
  const choose = (i: number) => { setLesson(i); writeCopy(key, i); };
  const exercise = (next: boolean) => perform(async () => {
    const create = next ? w.api.taskSampleNext : w.api.taskSample;
    if (!create) throw new Error('示例任务暂不可用。');
    const task = unwrap(await create());
    w.refresh();
    w.go('topics/:id/data', { topic: task.id });
  });
  const open = () => perform(async () => {
    if (!reference) {
      if (!manager || !w.api.taskSampleReference) throw new Error('请联系财务经理生成示例。');
      unwrap(await w.api.taskSampleReference());
      w.refresh();
    }
    w.go(destination.page, { period: '2026-08', version: '0' });
  });

  return <section className="wa-card wa-stack" aria-label="华宸物业 8 月练习">
    <h2>华宸物业 8 月 · 跟着做</h2>
    <div className="wa-actions">
      <NativeSelect aria-label="练习课程" value={lesson} onChange={event => choose(Number(event.target.value))}>
        {articles.map((row, i) => <option key={row.id} value={i}>{row.title}</option>)}
      </NativeSelect>
      <Button type="button" size="sm" variant="outline" disabled={!lesson || pending} onClick={() => choose(lesson - 1)}>上一课</Button>
      <Button type="button" size="sm" variant="outline" disabled={lesson === route.length - 1 || pending} onClick={() => choose(lesson + 1)}>下一课</Button>
    </div>
    <p>{destination.instruction}</p>
    {!reference && !manager && <p>请财务经理先打开华宸物业 8 月示例，再选择课程。</p>}
    {lesson > 0 && expected && <details className="analysis-details" open key={article.id}>
      <DisclosureSummary>对照数字和检查结果</DisclosureSummary>
      <ul>{expected.items.map(item => <li key={item}>{item}</li>)}</ul>
    </details>}
    <div className="wa-actions">
      <Button type="button" disabled={pending || !page.roles.includes(w.session.user.role) || (!reference && !manager)}
        onClick={() => void open()}>{pending ? '正在准备示例…' : '打开示例 · ' + page.title}</Button>
      {manager && (lesson === 0 || lesson === 11) && <Button type="button" disabled={pending} variant="outline"
        onClick={() => void exercise(lesson === 11)}>{lesson === 0 ? '建 8 月练习任务' : '建 9 月练习任务'}</Button>}
      {prompt && reference && w.task?.id === reference.task_id && !w.readOnly &&
        <Button type="button" variant="outline" onClick={() => void w.ask(askText(prompt.ask))}>{prompt.label}</Button>}
    </div>
    {error && <p role="alert">{error}</p>}
  </section>;
}
