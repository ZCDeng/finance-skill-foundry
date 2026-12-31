import { useCallback, useLayoutEffect, useState } from 'react';
import type { TurnContext } from '../../types/financeContext.js';
import { object, string, type ConversationHistory, type DraftReference } from './conversation.js';
import { hasIntent } from './financeContext.js';

type Draft = {text: string; reference?: DraftReference; context?: TurnContext};

function readDraft(value: unknown, history: ConversationHistory): Draft | undefined {
  if (!object(value)) return;
  const draft: Draft = {text:string(value.text)};
  if (history.seat === 'viewer') return draft;
  const ref = value.reference;
  if (object(ref) && typeof ref.revision === 'number' && Number.isSafeInteger(ref.revision)
      && ref.revision > 0 && typeof ref.draftId === 'string' && /^[\w-]+$/.test(ref.draftId)) {
    draft.reference = {draftId: ref.draftId, revision: ref.revision};
  }
  const context = value.context;
  if (object(context)) {
    if (context.periodResultId && context.periodResultId !== history.periodResultId) return;
    if (context.refs != null && (!Array.isArray(context.refs) || !context.refs.every(object))) return;
    draft.context = context as TurnContext;
  }
  return draft;
}

function restore(key: string, history: ConversationHistory): Draft[] {
  let drafts: Draft[] = [];
  try {
    const saved: unknown = JSON.parse(window.localStorage.getItem(key) ?? 'null');
    drafts = (Array.isArray(saved) ? saved : [saved]).flatMap(item => readDraft(item, history) ?? []);
  } catch {
    // A corrupt or unavailable store must not prevent a new conversation.
  }
  const incoming = history.draft ?? '';
  const context = history.seat === 'viewer' ? undefined : history.draftContext;
  const current = drafts[0];
  // A new selection must never silently rebind another unsent question.
  if (!current || ((incoming || hasIntent(context)) && (context?.fingerprint || current.context?.fingerprint || hasIntent(context) || hasIntent(current.context))
      && (context?.fingerprint !== current.context?.fingerprint || incoming !== current.text))) {
    return [{text:incoming, reference:history.draftReference, context}, ...drafts];
  }
  if (incoming && current.text !== incoming && !current.text.endsWith('\n' + incoming)) {
    current.text = current.text ? current.text + '\n' + incoming : incoming;
  }
  if (history.draftReference) current.reference = history.draftReference;
  return drafts;
}

function notEmpty(draft: Draft) {
  return draft.text || draft.reference || hasIntent(draft.context);
}

/** Only unsent text and selection handles are persisted, never receipts, events or file contents. */
export function useConversationDraft(history: ConversationHistory) {
  const key = 'foundry:conversation:draft:v2:' + JSON.stringify([
    history.memberId, history.taskId, history.periodResultId, history.sessionId, history.seat,
  ]);
  const [drafts, setDrafts] = useState(() => restore(key, history));
  const [storageError, setStorageError] = useState(false);
  const stored = drafts.some(notEmpty) ? JSON.stringify(drafts.filter(notEmpty)) : null;
  useLayoutEffect(() => {
    try {
      if (stored === null) window.localStorage.removeItem(key);
      else window.localStorage.setItem(key, stored);
      setStorageError(false);
    } catch {
      setStorageError(true);
    }
  }, [key, stored]);

  const update = useCallback((patch: Partial<Draft>) => {
    setDrafts(([current, ...others]) => [{...current, ...patch}, ...others]);
  }, []);
  return {...drafts[0], storageError, count:drafts.length,
    clearSent: () => setDrafts(current => current.length > 1 ? current.slice(1) : [{text:''}]),
    nextDraft: () => setDrafts(([current, ...others]) => notEmpty(current) ? [...others,current] : others),
    setText: (text: string) => update({text}),
    setReference: (reference?: DraftReference) => update({reference}),
    setContext: useCallback((context?: TurnContext) => update({context}), [update]),
  };
}
