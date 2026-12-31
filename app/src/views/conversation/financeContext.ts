import catalogue from '../../../../foundry/resources/tool_contracts/scenes.json';
import type { ModelPurpose } from '../../types/agent.js';
import type { Bridge } from '../../bridge.js';
import type { ContextReceipt, FinanceIntent, FinanceRef, TurnContext } from '../../types/financeContext.js';

export type Scene = keyof typeof catalogue.scenes;

export function sceneInfo(scene?: string) {
  return scene && Object.hasOwn(catalogue.scenes,scene) ? catalogue.scenes[scene as Scene] : undefined;
}

export function turnPurpose(context?: FinanceIntent, scene?: string): ModelPurpose | undefined {
  if (!context || !hasIntent(context)) return;
  const report = scene === 'report' || context.scene === 'report' || context.refs?.some(ref => ref.kind === 'draft')
    || (context.shortcutId && catalogue.scenes.report.shortcuts.includes(context.shortcutId));
  return report ? 'draft' : 'analysis';
}

const refNames: Record<FinanceRef['kind'], string> = {
  basis_comparison: '版本对照', fact: '财务数字', run: '计算结果', dataset: '数据快照', issue: '数据问题', governance: '问题组',
  collection_toolkit: '收缴测算', collection: '收费明细', aging: '账龄分析', draft: '文稿', attachment: '附件',
};

export function refName(ref: FinanceRef) {
  if (ref.kind === 'draft' && ref.revision) return '基于修订 ' + ref.revision;
  return ref.label || refNames[ref.kind] || '引用';
}

export function hasIntent(context?: FinanceIntent) {
  return !!(context?.refs?.length || context?.scene || context?.shortcutId);
}

export function scopedIntent(intent: FinanceIntent, periodResultId?: string): TurnContext {
  // Only an explicit user selection may replace the server's previous fingerprint.
  return {
    ...(periodResultId && {periodResultId}),
    ...(intent.scene && {scene:intent.scene}),
    ...(intent.shortcutId && {shortcutId:intent.shortcutId}),
    ...(intent.refs?.length && {refs:intent.refs}),
  };
}

export function bindReceipt(context: TurnContext, receipt: ContextReceipt): TurnContext {
  return {...context, fingerprint:receipt.fingerprint,
    ...(receipt.contextRevision != null && {expectedContextRevision:receipt.contextRevision})};
}

export async function previewTurn(api: Bridge, task: string, context: TurnContext): Promise<ContextReceipt> {
  if (!api.agentContext) throw new Error('无法核对所选资料，请重新连接。');
  const result = await api.agentContext(task, context);
  if (!result.ok) throw new Error(result.message);
  const receipt = result.value;
  if (!receipt?.fingerprint || !receipt.scene || !Array.isArray(receipt.labels) || !Array.isArray(receipt.warnings)) {
    throw new Error('未收到完整的资料回执，请重试。');
  }
  if ((context.periodResultId && receipt.periodResultId !== context.periodResultId)
      || (context.fingerprint && context.fingerprint !== receipt.fingerprint)) {
    throw new Error('资料版本已变化，请移除失效引用并重新选择。');
  }
  return receipt;
}
