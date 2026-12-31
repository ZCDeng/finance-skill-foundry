import { useEffect, useState } from 'react';
import { RiShieldCheckLine, RiCheckLine, RiErrorWarningLine, RiFileCopyLine, RiLoader4Line } from '@remixicon/react';
import { Button } from '../ui/button.js';
import './affectui.css';

const copyStates = {
  idle: {icon: RiFileCopyLine, message: ''},
  copying: {icon: RiLoader4Line, message: '正在复制'},
  copied: {icon: RiCheckLine, message: '已复制'},
  failed: {icon: RiErrorWarningLine, message: '复制失败，请手动复制'},
};

export function MessageActions({verifiedText}: {verifiedText: string}) {
  const [details, showDetails] = useState(false);
  const [state, setState] = useState<keyof typeof copyStates>('idle');
  useEffect(() => {
    if (state !== 'copied' && state !== 'failed') return;
    const timer = window.setTimeout(() => setState('idle'), state === 'copied' ? 1600 : 4000);
    return () => window.clearTimeout(timer);
  }, [state]);

  async function copy() {
    if (state === 'copying') return;
    setState('copying');
    try {
      await navigator.clipboard.writeText(verifiedText);
      setState('copied');
    } catch {
      setState('failed');
    }
  }

  const Icon = copyStates[state].icon;
  return <div className="fa-affect-actions" data-copy={state}>
    <Button variant="ghost" size="sm" aria-expanded={details} onClick={() => showDetails(!details)}>
      <RiShieldCheckLine size={15} aria-hidden/>原文已核验
    </Button>
    <Button type="button" variant="ghost" size="icon" aria-label="复制最终答复" title="复制最终答复"
      aria-disabled={state === 'copying'} aria-busy={state === 'copying'} onClick={copy}><Icon size={16} aria-hidden/></Button>
    <span role="status">{copyStates[state].message}</span>
    {details && <p>答复与本次对话保存的原文一致。财务数字和口径仍需查看来源与经理的复核记录。</p>}
  </div>;
}
