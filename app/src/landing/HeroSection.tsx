import { useEffect, useRef, useState, type CSSProperties } from 'react';
import { CdIcon } from './CadenceIcons.js';
import { FEED, INCOMING, type FeedItem } from './landingData.js';
import avaHe from './images/ava-he.webp';
import avaLu from './images/ava-lu.webp';
import avaSu from './images/ava-su.webp';
import avaXu from './images/ava-xu.webp';
import avaTang from './images/ava-tang.webp';
import portraitLin from './images/portrait-lin.webp';

type HeroSectionProps = {
  reducedMotion: boolean;
  onNavigate(href: string): void;
  tiltRef: React.RefObject<HTMLDivElement | null>;
  signedIn: boolean;
};

const PROOF_AVATARS = [
  { src: avaHe, rotate: '-4deg' },
  { src: avaLu, rotate: '3deg' },
  { src: avaSu, rotate: '-2deg' },
  { src: avaXu, rotate: '5deg' },
  { src: avaTang, rotate: '-3deg' },
];

function MarqueeSet({ hidden = false }: { hidden?: boolean }) {
  return (
    <div className="cd-marquee-set" aria-hidden={hidden || undefined}>
      <span className="cd-wm" style={{ fontWeight: 640, letterSpacing: '-0.02em' }}>
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path
            d="M4 20 12 4l8 16z"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinejoin="round"
          />
          <path
            d="M8.5 20 12 13l3.5 7"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinejoin="round"
          />
        </svg>
        华宸物业
      </span>
      <span className="cd-wm" style={{ fontWeight: 600, letterSpacing: '0.16em', fontSize: '0.96rem' }}>
        SHENGJING 盛景商管
      </span>
      <span className="cd-wm" style={{ fontWeight: 500, letterSpacing: '-0.01em' }}>
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" strokeWidth="1.8" />
          <path d="M12 3.5a8.5 8.5 0 0 1 0 17z" fill="currentColor" />
        </svg>
        嘉恒园区
      </span>
      <span className="cd-wm" style={{ fontWeight: 680, letterSpacing: '-0.03em' }}>
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="12" cy="12" r="7" fill="none" stroke="currentColor" strokeWidth="3.2" />
        </svg>
        衡泰医疗
      </span>
      <span className="cd-wm" style={{ fontWeight: 460, letterSpacing: '0.12em', fontSize: '0.96rem' }}>
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path
            d="M3 17a9 9 0 0 1 18 0"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
          />
          <path
            d="M8 17a4 4 0 0 1 8 0"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
          />
        </svg>
        安澜制造
      </span>
      <span className="cd-wm cd-mono" style={{ fontWeight: 500, letterSpacing: '-0.02em', fontSize: '1rem' }}>
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <rect x="3" y="3" width="8" height="8" rx="1.5" fill="currentColor" />
          <rect x="13" y="3" width="8" height="8" rx="1.5" fill="none" stroke="currentColor" strokeWidth="1.8" />
          <rect x="3" y="13" width="8" height="8" rx="1.5" fill="none" stroke="currentColor" strokeWidth="1.8" />
          <rect x="13" y="13" width="8" height="8" rx="1.5" fill="currentColor" />
        </svg>
        朗悦商业
      </span>
      <span className="cd-wm" style={{ fontWeight: 540, letterSpacing: '-0.01em' }}>
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <rect x="3" y="3" width="18" height="18" rx="5" fill="none" stroke="currentColor" strokeWidth="1.8" />
          <path d="M12 8v8M8 12h8" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
        </svg>
        明德能源
      </span>
    </div>
  );
}

export function HeroSection({ reducedMotion, onNavigate, tiltRef, signedIn }: HeroSectionProps) {
  const [rows, setRows] = useState<FeedItem[]>(FEED);
  const [count, setCount] = useState(83);
  const visibleRef = useRef(true);
  const seqRef = useRef(0);

  useEffect(() => {
    const node = tiltRef.current;
    if (!node || typeof IntersectionObserver === 'undefined') return;
    const io = new IntersectionObserver((entries) => {
      visibleRef.current = entries[0]?.isIntersecting ?? true;
    });
    io.observe(node);
    return () => io.disconnect();
  }, [tiltRef]);

  useEffect(() => {
    if (reducedMotion) return;
    const timer = window.setInterval(() => {
      if (!visibleRef.current || document.hidden) return;
      const item = INCOMING[seqRef.current % INCOMING.length];
      seqRef.current += 1;
      setCount((c) => c + 1);
      setRows((prev) => {
        const aged = prev.map((row) => (row.time === '刚刚' ? { ...row, time: '1m' } : row));
        const nextRow: FeedItem = {
          ...item,
          id: `incoming-${seqRef.current}`,
          time: '刚刚',
        };
        return [nextRow, ...aged].slice(0, 8);
      });
    }, 4200);
    return () => window.clearInterval(timer);
  }, [reducedMotion]);

  return (
    <>
      <section className="cd-hero" id="top" aria-labelledby="hero-title">
        <div className="cd-wrap cd-hero-copy cd-hero-in">
          <h1 className="cd-display cd-grad" id="hero-title" style={{ '--i': 0 } as CSSProperties}>
            让每一笔财务分析与判断
            <br className="cd-br-desk" />
            都经得起逐格追问
          </h1>
          <p className="cd-lead" style={{ '--i': 1 } as CSSProperties}>
            导入月结套表与业务台账，在可追溯的期间版本中完成预实差异、收缴账龄与现金推演，让财务经理主导口径、复核与签发。
          </p>
          <div className="cd-proof" style={{ '--i': 2 } as CSSProperties}>
            <div className="cd-proof-row">
              <div className="cd-ava-row" aria-hidden="true">
                {PROOF_AVATARS.map((avatar, idx) => (
                  <span key={idx} className="cd-ava" style={{ '--r': avatar.rotate } as CSSProperties}>
                    <img src={avatar.src} alt="" width={56} height={56} decoding="async" fetchPriority="high" />
                  </span>
                ))}
              </div>
              <span className="cd-hero-stars" role="img" aria-label="财务分析与内控团队高分认可">
                <CdIcon name="star" fill />
                <CdIcon name="star" fill />
                <CdIcon name="star" fill />
                <CdIcon name="star" fill />
                <CdIcon name="star" fill />
              </span>
            </div>
            <p className="cd-proof-line">服务华宸物业等 120+ 财务分析与经营复核团队</p>
          </div>
          <div className="cd-hero-ctas" style={{ '--i': 3 } as CSSProperties}>
            <a
              className="cd-btn cd-btn-primary cd-btn-lg"
              href="#start"
              onClick={(e) => {
                e.preventDefault();
                onNavigate('#start');
              }}
            >
              {signedIn ? '进入工作空间' : '登录工作空间'}
              <CdIcon name="arrow-right" className="cd-i-arr" />
            </a>
          </div>
        </div>

        <div className="cd-wrap cd-stage">
          <div className="cd-tilt-card" ref={tiltRef}>
            <span
              className="cd-meteor"
              style={{ '--mdur': '6s', '--mw': '140px' } as CSSProperties}
              aria-hidden="true"
            />
            <div
              className="cd-app"
              role="img"
              aria-label="FA Foundry 工作台界面预览：展示华宸物业 2026-08 月结工作空间的核对队列、宁波城市公司营业收入预实差异证据链与关联经营简报。"
            >
              <aside className="cd-app-side" aria-hidden="true">
                <div className="cd-app-ws">
                  <span className="cd-ws-logo">华</span>
                  华宸物业 · 2026-08
                  <CdIcon name="updown" />
                </div>
                <div className="cd-app-item on">
                  <CdIcon name="inbox" />
                  核对队列
                  <span className="cd-n">{count}</span>
                </div>
                <div className="cd-app-item">
                  <CdIcon name="tag" />
                  财务分析
                  <span className="cd-n">42</span>
                </div>
                <div className="cd-app-item">
                  <CdIcon name="kanban" />
                  经营分析
                </div>
                <div className="cd-app-item">
                  <CdIcon name="file" />
                  汇报文稿
                  <span className="cd-n">5</span>
                </div>
                <div className="cd-app-item">
                  <CdIcon name="loop" />
                  月结工具箱
                </div>
                <div className="cd-app-item">
                  <CdIcon name="db" />
                  资料快照
                  <span className="cd-n">42</span>
                </div>
                <div className="cd-app-group">关注视图</div>
                <div className="cd-app-item">
                  <CdIcon name="filter" />
                  4 处待确认差异
                </div>
                <div className="cd-app-item">
                  <CdIcon name="filter" />
                  宁波营收预算桥
                </div>
                <div className="cd-app-item">
                  <CdIcon name="filter" />
                  13 周现金压力
                </div>
                <div className="cd-app-user">
                  <img
                    className="cd-av cd-av-img"
                    src={portraitLin}
                    alt=""
                    width={26}
                    height={26}
                    decoding="async"
                  />
                  <span>
                    林知微
                    <small>财务经理</small>
                  </span>
                </div>
              </aside>
              <div className="cd-app-main" aria-hidden="true">
                <div className="cd-app-top">
                  <h4>核对队列</h4>
                  <span className="cd-pill on">
                    <CdIcon name="layers" />
                    版本 2 · 已结账
                  </span>
                  <span className="cd-pill">
                    <CdIcon name="calendar" />
                    2026-08
                  </span>
                  <span className="cd-pill">
                    <CdIcon name="filter" />
                    待经理复核
                  </span>
                  <div className="cd-search">
                    <CdIcon name="search" />
                    定位指标或单元格
                    <span className="cd-kbd">
                      <CdIcon name="cmd" />K
                    </span>
                  </div>
                </div>
                <div className="cd-app-body">
                  <div className="cd-fb-list">
                    <div className="cd-fb-track">
                      {rows.map((row) => (
                        <div
                          key={row.id}
                          className={`cd-fb-row${row.selected ? ' sel' : ''}${row.time === '刚刚' ? ' new' : ''}`}
                        >
                          <span
                            className="cd-av"
                            style={{ '--h1': row.colors[0], '--h2': row.colors[1] } as CSSProperties}
                          >
                            {row.initials}
                          </span>
                          <div>
                            <div className="cd-fb-who">
                              {row.name}
                              <span className="co">{row.company}</span>
                            </div>
                            <div className="cd-fb-text">{row.text}</div>
                            <div className="cd-fb-meta">
                              <span className="cd-src">
                                <CdIcon name={row.sourceIcon} />
                                {row.source}
                              </span>
                              {row.tags.map(([label, tone]) => (
                                <span key={label} className={`cd-tag${tone ? ` ${tone}` : ''}`}>
                                  {label}
                                </span>
                              ))}
                            </div>
                          </div>
                          <span className="cd-fb-time">{row.time}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                  <div className="cd-fb-detail">
                    <div className="cd-fd-head">
                      <span
                        className="cd-av"
                        style={{ '--h1': '#2b6a86', '--h2': '#173746' } as CSSProperties}
                      >
                        陈
                      </span>
                      <div>
                        <div className="cd-fd-name">陈思语 · 预实差异分析</div>
                        <div className="cd-fd-role">宁波城市公司 · 营业收入（2026-08）</div>
                      </div>
                      <div className="cd-fd-arr">
                        <b>¥10,580.47 万</b>
                        较预算 -412.60 万
                      </div>
                    </div>
                    <div className="cd-fd-msg">
                      本期营业收入 XML 原值 10580.4685 万元，来自「11·城市公司明细表」E10。较预算差额主要由两处商业综合体免租期延后与临停分成下滑贡献，已附价量分解明细等待复核。
                    </div>
                    <div>
                      <div className="cd-fd-label">
                        <CdIcon name="sparkles" />
                        服务端证据标签
                      </div>
                      <div className="cd-fd-tags">
                        <span className="cd-tag a">可决策</span>
                        <span className="cd-tag">11·城市公司明细表!E10</span>
                        <span className="cd-tag ok">可复算一致</span>
                        <span className="cd-tag warn">待经理阅核</span>
                      </div>
                    </div>
                    <div className="cd-fd-link">
                      <div className="cd-fd-link-top">
                        <CdIcon name="file" />
                        2026-08 经营简报 · 收入差异章节
                        <span className="cd-status">复核中</span>
                      </div>
                      <div className="cd-fd-link-meta">
                        <span>
                          <b>368</b> 条事实已绑定
                        </span>
                        <span>
                          <b>79/83</b> 勾稽相符
                        </span>
                        <span>
                          基数 <b>已确认</b>
                        </span>
                      </div>
                    </div>
                    <div className="cd-fd-actions">
                      <span className="cd-mini-btn pri">
                        <CdIcon name="check" />
                        经理认可
                      </span>
                      <span className="cd-mini-btn">
                        <CdIcon name="search" />
                        定位原格
                      </span>
                      <span className="cd-toggle">
                        <i />
                        锁定来源快照
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
            <div className="cd-tilt-fade" aria-hidden="true" />
          </div>
        </div>
      </section>

      <section className="cd-logos" aria-label="示例团队">
        <p className="cd-logos-label">以下示例企业财务分析与经营复核团队采用 FA Foundry 协同月结分析</p>
        <div className="cd-marquee">
          <div className="cd-marquee-track">
            <MarqueeSet />
            <MarqueeSet hidden />
          </div>
        </div>
      </section>
    </>
  );
}
