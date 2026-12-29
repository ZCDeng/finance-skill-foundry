import { useLayoutEffect, useState } from 'react';
import { object, string, type ConversationHistory, type DraftReference } from './conversation.js';

type Draft = {text: string; reference?: DraftReference};

function restore(key: string, history: ConversationHistory): Draft {
  let text = '';
  let reference = history.draftReference;
  try {
    const saved: unknown = JSON.parse(window.localStorage.getItem(key) ?? 'null');
    if (object(saved)) {
      text = string(saved.text);
      const ref = saved.reference;
      if (!reference && object(ref) && typeof ref.revision === 'number' && Number.isSafeInteger(ref.revision)
          && ref.revision > 0 && typeof ref.draftId === 'string' && /^[\w-]+$/.test(ref.draftId)) {
        reference = {draftId: ref.draftId, revision: ref.revision};
      }
    }
  } catch {
    // A corrupt or unavailable store must not prevent a new conversation.
  }
  const incoming = history.draft;
  if (incoming && text !== incoming && !text.endsWith('\n' + incoming)) text = text ? text + '\n' + incoming : incoming;
  return {text, reference};
}

/** Session is keyed by both ids. Local drafts contain only unsent text and its revision, never events or files. */
export function useConversationDraft(history: ConversationHistory) {
  const key = 'foundry:conversation:draft:v1:' + JSON.stringify([history.sessionId, history.taskId]);
  const [draft, setDraft] = useState(() => restore(key, history));
  const [storageError, setStorageError] = useState(false);
  const stored = draft.text || draft.reference ? JSON.stringify(draft) : null;
  useLayoutEffect(() => {
    try {
      if (stored === null) window.localStorage.removeItem(key);
      else window.localStorage.setItem(key, stored);
      setStorageError(false);
    } catch {
      setStorageError(true);
    }
  }, [key, stored]);

  function clearSent() {
    // Admission can resolve after switching tasks. Remove only the version
    // actually submitted, even if this composer has already unmounted.
    try {
      if (window.localStorage.getItem(key) === stored) window.localStorage.removeItem(key);
    } catch {
      setStorageError(true);
    }
    setDraft({text: ''});
  }

  return {...draft, storageError, clearSent,
    setText: (text: string) => setDraft(value => ({...value, text})),
    setReference: (reference?: DraftReference) => setDraft(value => ({...value, reference})),
  };
}
