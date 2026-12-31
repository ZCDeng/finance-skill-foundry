import './affectui.css';

const rays = Array.from({length: 8}, (_, i) => i);

export function ThinkingLoader({label}: {label: '正在思考' | '正在处理' | '正在连接' | '正在读取对话'}) {
  return <span className="fa-affect-thinking" role="status" aria-label={label} aria-live="polite">
    <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16">
      {rays.map(i => <line key={i} x1="8" y1="1.75" x2="8" y2="4.75" transform={`rotate(${i * 45} 8 8)`}
        style={{animationDelay: `${(i - 8) * 100}ms`}}/>)}
    </svg>
    <span key={label}>{label}</span>
  </span>;
}
