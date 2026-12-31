import { useEffect, useRef, useState } from 'react';
import { RiCloseLine, RiFileSearchLine } from '@remixicon/react';
import { Button } from '@/components/boardui/base/buttons/button.js';
import { bridge } from '../../bridge.js';
import type { ContextReceipt, FinanceIntent, TurnContext } from '../../types/financeContext.js';
import { bindReceipt, hasIntent, previewTurn, refName, sceneInfo, type Scene } from './financeContext.js';
import type { ConversationHistory } from './conversation.js';

type Preview = {context?: TurnContext; receipt?: ContextReceipt; problem?: string};

// The same receipt covers edits to the question. Changing the selected data
// invalidates it immediately, even while an earlier preview is in flight.
export function useTurnPreview(history: ConversationHistory, context: TurnContext | undefined,
  setContext: (context: TurnContext) => void) {
  const api = bridge();
  const [preview, setPreview] = useState<Preview>(() => context?.fingerprint && history.draftReceipt?.fingerprint === context.fingerprint
    ? {context,receipt:history.draftReceipt} : {});
  const request = useRef<Promise<TurnContext | undefined> | undefined>(undefined);
  const {taskId,periodResultId} = history;
  const active = !!api?.agentContext && !!context && (hasIntent(context) || !!context.fingerprint);
  const current = preview.context === context;
  useEffect(() => {
    if (!active || current) return;
    let live = true;
    request.current = previewTurn(api,taskId,context).then(receipt => {
      if (!live) return;
      if ((receipt.periodResultId ?? undefined) !== (periodResultId ?? undefined)) {
        throw new Error('回执与当前版本不匹配，请重新选择。');
      }
      const bound = bindReceipt(context,receipt);
      setPreview({context:bound,receipt});
      setContext(bound);
      return bound;
    }).catch(error => {
      if (live) setPreview({context,problem:error instanceof Error ? error.message : '无法核对资料，请重试。'});
      return undefined;
    });
    return () => { live = false; request.current = undefined; };
  }, [api, taskId, periodResultId, context, active, current, setContext]);
  return {
    receipt:current ? preview.receipt : undefined,
    problem:current ? preview.problem : undefined,
    checking:active && !current,
    retry:() => setPreview({}),
    pending:() => request.current,
  };
}

export function TurnPreview({intent, receipt, problem, checking, disabled, shortcut, change, retry}: {
  intent: FinanceIntent; receipt?: ContextReceipt; problem?: string; checking: boolean; disabled: boolean;
  shortcut?: string; change:(intent:FinanceIntent) => void; retry:() => void;
}) {
  const {refs = [],shortcutId} = intent;
  const scene = receipt?.scene || intent.scene;
  const name = sceneInfo(scene)?.label;
  return <div className="fa-turn-context" aria-label="本轮资料" role="group">
    <div className="fa-turn-selection">
      {name && !shortcutId && intent.scene ? <Button className="border-0" variant="ghost" size="xs" disabled={disabled}
        aria-label="移除场景" onClick={() => change({...intent,scene:undefined})}>
        {name}<RiCloseLine size={14} aria-hidden/>
      </Button> : name && name !== shortcut && <span className="fa-turn-scene">{name}</span>}
      {shortcutId && <Button className="border-0" variant="ghost" size="xs" disabled={disabled} aria-label="移除快捷指令"
        onClick={() => change({...intent,shortcutId:undefined})}>
        {shortcut || '快捷指令'}<RiCloseLine size={14} aria-hidden/>
      </Button>}
      {refs.map((ref,i) => {
        const label = receipt?.labels[i] || refName(ref);
        return <Button key={i} size="xs" variant="secondary" disabled={disabled}
          title={label} aria-label={ref.kind === 'draft' ? '移除修订引用' : '移除引用 · ' + label}
          onClick={() => change({...intent,refs:refs.filter((_,index) => index !== i)})}>
          {label}<RiCloseLine size={14} aria-hidden/>
        </Button>;
      })}
    </div>
    {checking && <small role="status">正在核对资料…</small>}
    {problem && <div role="alert">{problem} <Button size="xs" variant="secondary" disabled={disabled}
      onClick={retry}>重新核对</Button></div>}
    {receipt?.warnings.map((warning,i) => <small key={i} className="fa-turn-warning">{warning}</small>)}
  </div>;
}

// Describe the checks before sending, without implying that any has already run.
const checks: Record<Scene, [string, string]> = {
  intake: ['核对期间、计量单位和表头。', '区分可以直接计算的指标和仍需补齐的资料。'],
  governance: ['按原位置和业务编号找回分派时的问题。', '对照最新检查，列出尚未修正或尚未覆盖的位置。'],
  variance: ['对齐实际数和预算数的范围、期间与单位。', '逐项核回差额，列出还缺依据的部分。'],
  contract: ['逐笔核对合同起费、应收、开票和到账。', '分开列出尚未起费、重复记录和未匹配项。'],
  collection: ['分开当期与清欠，核对账期已收和实际到账。', '追溯预收款的形成和释放，检查是否重复计入。'],
  aging: ['核对统计日和账龄分档，追踪同一笔欠款。', '区分实际回款、调账和账龄重置。'],
  cash: ['核对可用资金、收付款时点和刚性支出。', '按周定位首个资金缺口，并列明测算假设。'],
  report: ['核对所选修订和引用来源是否仍然有效。', '标出需要更新的数字和段落，供签发前复核。'],
  custom: ['核对所选资料、字段与问题的对应关系。', '列出计算范围、所需假设和还缺的输入。'],
};

function checksFor(intent: FinanceIntent, scene: string) {
  const item = intent.refs?.find(ref => ref.kind === 'collection_toolkit');
  if (item?.tool === 'gap') return ['按项目对齐账单和预算，分开当期与清欠。', '拆出应收规模和收缴率各自的影响，核回原账单。'];
  if (item?.tool === 'resources') return ['核对已确认的成本、回收率和可分配本金。', '按账龄档复核净回收，检查是否重复分配。'];
  if (intent.refs?.some(ref => ref.kind === 'basis_comparison')) {
    return ['对齐同月两版的财务基数和统计范围。', '核对变动金额，标出需要在新版复算的项目。'];
  }
  return checks[Object.hasOwn(checks,scene) ? scene as Scene : 'custom'];
}

export function SelectionOverview({receipt, intent, checking}: {
  receipt?:ContextReceipt; intent:FinanceIntent; checking:boolean;
}) {
  return <section className="fa-chat-empty fa-selection" aria-label="已选资料">
    <div className="fa-selection-body">
      <div className="fa-selection-eyebrow"><RiFileSearchLine size={17} aria-hidden/>
        {receipt ? '已选资料 · ' + receipt.labels.length + ' 项' : '本轮资料'}
      </div>
      {receipt ? <>
        <ul className="fa-selection-labels">{receipt.labels.map((label,i) => <li key={i}>{label}</li>)}</ul>
        <h3>核对要点</h3>
        <ol>{checksFor(intent,receipt.scene).map((step,i) => <li key={i}>{step}</li>)}</ol>
      </> : <p role="status">{checking ? '正在读取所选资料' : '请先核对下方引用，原问题已保留。'}</p>}
    </div>
  </section>;
}
