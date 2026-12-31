import { useId, type ReactNode } from 'react';
import './workspace.css';

// Adapted from affectUI's Layer Stack. Each suggestion selects a real layer.
function LayerStack({active}: {active: number}) {
  const id = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  return <svg aria-hidden="true" viewBox="0 0 260 146" width="208" height="116" className="fa-stack-art">
    <defs>
      <pattern id={id+'dots'} width="10" height="10" patternUnits="userSpaceOnUse">
        <circle cx="5" cy="5" r=".85" fill="currentColor"/>
      </pattern>
      <radialGradient id={id+'fade'}>
        <stop offset="35%" stopColor="white"/><stop offset="100%" stopColor="white" stopOpacity="0"/>
      </radialGradient>
      <mask id={id+'mask'}><rect width="260" height="146" fill={'url(#'+id+'fade)'}/></mask>
      <linearGradient id={id+'tile'} x2=".9" y2="1">
        <stop stopColor="var(--fa-sky)"/><stop offset="1" stopColor="var(--fnd-accent)"/>
      </linearGradient>
      <filter id={id+'blur'} x="-50%" y="-150%" width="200%" height="400%">
        <feGaussianBlur stdDeviation="6"/>
      </filter>
    </defs>
    <rect width="260" height="146" fill={'url(#'+id+'dots)'} mask={'url(#'+id+'mask)'} opacity=".32"/>
    {[2, 1, 0].map(i => <g key={i} className="fa-stack-layer" data-active={i === active} data-above={i < active}
      style={{transform: 'translate(130px, ' + (39 + i * 18 - (i < active ? 32 : i === active ? 22 : 0)) + 'px)'}}>
      <ellipse cy="58" rx="48" ry="13" opacity={i === active ? .32 : .12} filter={'url(#'+id+'blur)'}/>
      <g transform="matrix(1 .5 -1 .5 0 0)">
        <rect x="5" y="5" width="60" height="60" rx="9" className="fa-stack-side"/>
        <rect width="60" height="60" rx="9" className="fa-stack-face" fill={i === active ? 'url(#'+id+'tile)' : 'var(--fnd-surface)'}/>
        <g transform="translate(16 16)" stroke="currentColor" strokeWidth="2.5" fill="none" strokeLinecap="round" strokeLinejoin="round">
          {i === 0 ? <path d="M14 1C15.5 10 18 12.5 27 14 18 15.5 15.5 18 14 27 12.5 18 10 15.5 1 14 10 12.5 12.5 10 14 1Z" fill="currentColor"/>
            : i === 1 ? <path d="M5 23V14M14 23V4M23 23V9" strokeWidth="5"/>
              : <path d="M2 19 10 11 16 17 26 6M17 6H26V15"/>}
        </g>
      </g>
    </g>)}
  </svg>;
}

export function AssistantWelcome({title, description, children, active=0}: {
  title:string; description:string; children?:ReactNode; active?:number;
}) {
  return <div className="fa-chat-empty">
    <div className="fa-welcome-core">
      <LayerStack active={active}/>
      <h3>{title}</h3>
      <p>{description}</p>
      {children}
    </div>
  </div>;
}
