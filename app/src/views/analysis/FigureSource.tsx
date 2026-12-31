import { useContext, useEffect, useRef, useState } from 'react';
import { RiFileCopyLine, RiMessage3Line, RiSideBarLine } from '@remixicon/react';
import { Figure } from '../../components/Figure.js';
import { Drawer, DrawerBody, DrawerFooter, DrawerHeader } from '../../components/boardui/base/drawer/drawer.js';
import { Button } from '../../components/ui/button.js';
import { Popover, PopoverContent, PopoverTrigger } from '../../components/ui/popover.js';
import { DisclosureSummary } from '../../components/Disclosure.js';
import { askWith } from '../guide/ask.js';
import { canAskBusiness, RunAsk, useBusinessWorkspace } from '../../web/BusinessAsk.js';
import { askAboutFigure, sourceText, type FigureSourceInfo, type WorkbookReference } from './figureSourceInfo.js';
import { PinButton } from './PinButton.js';
import { useMarkTried, useTechnical } from '../../components/Preferences.js';
import type { CardDraft } from './dashboardModel.js';
import { OpenWorkbookSource } from '../Preview.js';
import { bridge } from '../../bridge.js';
import { Input } from '../../components/ui/input.js';
import './FigureSource.css';

/**
 * A figure a manager can open to see where it came from. A figure without a value (—) stays plain text: there is
 * nothing to trace. The card only reads; 问助手解释 fills the conversation and sends nothing.
 */
export function FigureSource({ text, info, hang = false, exact = false, pin, detailsOnly }: {
  text: string; info?: FigureSourceInfo; hang?: boolean; exact?: boolean; detailsOnly?: boolean;
  /** The card 钉到看板 puts on the task's board; without one the source card offers no pin. */
  pin?: CardDraft | null;
}) {
  const [visible, setVisible] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const opening = useRef<number | null>(null);
  useEffect(() => () => {
    if (opening.current !== null) cancelAnimationFrame(opening.current);
  }, []);
  const [copied, setCopied] = useState(false);
  const technical = useTechnical();
  const tried = useMarkTried();
  const w = useBusinessWorkspace();
  if (!info || text.trim() === '' || text === '—') return <Figure text={text} hang={hang} exact={exact} />;
  const copy = () => {
    void navigator.clipboard?.writeText(sourceText(info)).then(() => setCopied(true), () => setCopied(false));
  };
  function changeVisibility(open: boolean) {
    if (opening.current !== null) cancelAnimationFrame(opening.current);
    if (!open) {
      opening.current = null;
      setVisible(false);
      setCopied(false);
      return;
    }
    // React Aria dismisses on ancestor scroll. Let the browser deliver the
    // scroll that revealed this trigger before the popover starts listening.
    const focused = document.activeElement;
    opening.current = requestAnimationFrame(() => {
      opening.current = null;
      if (document.activeElement !== focused) return;
      setVisible(true);
      tried('source');
    });
  }
  const hasDeepLineage = info.files.length > 1 || info.sources.length > 2 || Boolean(info.method) || (info.references?.length ?? 0) > 1;
  const run = w?.state?.runs.find(item=>item.id===info.runId);
  const closeSource = () => { setDrawerOpen(false); setVisible(false); };
  const ask = !w ? <Button type="button" variant="outline" size="sm" onClick={() => { closeSource(); askWith(askAboutFigure(info)); }}><RiMessage3Line size={14} aria-hidden />问助手解释</Button>
    : run && !info.stale && canAskBusiness(w,run) && !info.comparison
      ? <RunAsk run={run} row={info.row} column={info.column} variant="outline" size="sm" onOpen={closeSource}>
          <RiMessage3Line size={14} aria-hidden />{info.row===undefined ? '核对本次运行' : info.column ? '问助手解释' : '核对这一行'}
        </RunAsk> : null;
  return <>
  <Popover open={visible} onOpenChange={changeVisibility}>
    <PopoverTrigger asChild>
      <button type="button" className="fnd-figure-source" data-stale={info.stale || undefined}
        aria-label={detailsOnly ? `${info.metric}${info.part} 查看来源` : `${info.metric}${info.part} ${info.value}${info.stale ? '（资料已更新，待重算）' : ''}，查看来源`}>
        {detailsOnly ? <small>查看来源</small> : <Figure text={text} hang={hang} exact={exact} />}
      </button>
    </PopoverTrigger>
    <PopoverContent className="fnd-source-card" aria-label={`${info.metric}${info.part}的来源`}>
      <header className="fnd-source-card__head">
        <p className="fnd-source-card__title">{info.metric} · {info.part}</p>
        <p className="fnd-source-card__value"><Figure text={info.value} exact={exact} /></p>
      </header>
      {info.stale && <p className="fnd-source-card__stale" role="note">资料已更新，这个数按旧版本算出，重新计算后才算数。</p>}
      {info.facts.length > 0 && <dl className="fnd-source-card__list">
        {info.facts.map(([label, text]) => <div key={label}><dt>{label}</dt><dd>{text}</dd></div>)}
      </dl>}
      {info.sources.length > 0 && <section aria-label="取数与口径">
        <h4 className="fnd-source-card__heading">取数与口径</h4>
        <dl className="fnd-source-card__list">
          {info.sources.map(([label, text], index) => <div key={`${label}:${index}`}><dt>{label}</dt><dd>{text}</dd></div>)}
        </dl>
      </section>}
      <SourceLinks references={info.references ?? []} close={() => setVisible(false)} />
      {info.files.length > 0 && <section aria-label="读取的资料">
        <h4 className="fnd-source-card__heading">读取的资料</h4>
        <ul className="fnd-source-card__files">
          {info.files.map((file, index) => <li key={`${file.name}:${index}`}>
            <span>{file.name}</span>
            {technical && file.digest ? <span className="fnd-source-card__digest" title="资料摘要前 12 位">{file.digest}</span> : null}
            {file.replaced ? <span className="fnd-source-card__replaced">已被新版本取代</span> : null}
          </li>)}
        </ul>
      </section>}
      <p className="fnd-source-card__computed">{info.computed}</p>
      {info.method && <details className="analysis-details fnd-source-card__method">
        <DisclosureSummary tone="quiet">{info.method.label}</DisclosureSummary>
        <pre>{info.method.text}</pre>
      </details>}
      <div className="fnd-source-card__actions">
        <Button type="button" variant="outline" size="sm" onClick={copy}><RiFileCopyLine size={14} aria-hidden />{copied ? '已复制' : '复制来源'}</Button>
        {ask}
        {hasDeepLineage ? <Button type="button" variant="ghost" size="sm" onClick={() => { setVisible(false); setDrawerOpen(true); }}><RiSideBarLine size={14} aria-hidden />完整追溯</Button> : null}
        <PinButton draft={pin} />
      </div>
      {ask && <p className="fnd-source-card__note">问助手只填进对话框，改好再发送。</p>}
    </PopoverContent>
  </Popover>
  <Drawer isOpen={drawerOpen} onOpenChange={setDrawerOpen} placement="end" size="md" aria-label={`${info.metric}${info.part}完整追溯`}>
    <DrawerHeader title={`${info.metric} · ${info.part}`} description={info.computed} />
    <DrawerBody className="fnd-source-drawer">
      <p className="fnd-source-card__value"><Figure text={info.value} exact={exact} /></p>
      {info.stale && <p className="fnd-source-card__stale" role="note">资料已更新，这个数按旧版本算出，重新计算后才算数。</p>}
      {info.facts.length > 0 && <section aria-label="指标说明">
        <h4 className="fnd-source-card__heading">指标说明</h4>
        <dl className="fnd-source-card__list">
          {info.facts.map(([label, itemText]) => <div key={label}><dt>{label}</dt><dd>{itemText}</dd></div>)}
        </dl>
      </section>}
      {info.sources.length > 0 && <section aria-label="取数与口径">
        <h4 className="fnd-source-card__heading">取数与口径</h4>
        <dl className="fnd-source-card__list">
          {info.sources.map(([label, itemText], index) => <div key={`${label}:${index}`}><dt>{label}</dt><dd>{itemText}</dd></div>)}
        </dl>
      </section>}
      <SourceLinks references={info.references ?? []} close={() => setDrawerOpen(false)} />
      {info.files.length > 0 && <section aria-label="读取的资料">
        <h4 className="fnd-source-card__heading">读取的资料</h4>
        <ul className="fnd-source-card__files">
          {info.files.map((file, index) => <li key={`${file.name}:${index}`}>
            <span>{file.name}</span>
            {file.digest ? <span className="fnd-source-card__digest" title="资料摘要前 12 位">{file.digest}</span> : null}
            {file.replaced ? <span className="fnd-source-card__replaced">已被新版本取代</span> : null}
          </li>)}
        </ul>
      </section>}
      {info.method && <section aria-label={info.method.label} className="fnd-source-card__method">
        <h4 className="fnd-source-card__heading">{info.method.label}</h4>
        <pre>{info.method.text}</pre>
      </section>}
    </DrawerBody>
    <DrawerFooter>
      <Button type="button" variant="outline" size="sm" onClick={copy}><RiFileCopyLine size={14} aria-hidden />{copied ? '已复制' : '复制来源'}</Button>
      {ask}
      <PinButton draft={pin} />
    </DrawerFooter>
  </Drawer>
  </>;
}

function SourceLinks({ references, close }: { references: WorkbookReference[]; close(): void }) {
  const show = useContext(OpenWorkbookSource);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const open = bridge()?.previewOpen;
  if (!show || !open || !references.length) return null;
  async function visit(ref: WorkbookReference) {
    const { task, sha256, ...target } = ref;
    setBusy(true);
    setProblem('');
    try {
      const answer = await open!(task, sha256, '.xlsx', target);
      if (answer.ok) {
        close();
        show!(answer.value);
      } else setProblem(answer.message);
    } catch {
      setProblem('无法打开这份工作簿。');
    } finally {
      setBusy(false);
    }
  }
  return <section aria-label="原表定位">
    <h4 className="fnd-source-card__heading">原表定位</h4>
    {references.map((ref) =>
      <Button key={`${ref.sha256}:${ref.sheet}!${ref.focus_range}`} type="button" variant="ghost" size="sm"
        disabled={busy} onClick={() => void visit(ref)}>{ref.sheet}!{ref.focus_range}</Button>)}
    {new Set(references.map((ref) => ref.sha256)).size === 1 &&
      <form className="flex items-center gap-2" onSubmit={(event) => {
        event.preventDefault();
        const text = String(new FormData(event.currentTarget).get('address') ?? '').trim();
        const split = text.lastIndexOf('!');
        const sheet = split > 0 ? text.slice(0, split).replace(/^'(.*)'$/, '$1').replaceAll("''", "'") : references[0].sheet;
        void visit({ ...references[0], sheet, focus_range: text.slice(split + 1) });
      }}>
        <Input name="address" aria-label="原表位置" placeholder="工作表!单元格或范围" maxLength={64} required />
        <Button type="submit" size="sm" variant="outline" disabled={busy}>定位</Button>
      </form>}
    {problem && <p role="alert">{problem}</p>}
  </section>;
}
