import { useEffect, useRef, useState, type CSSProperties } from 'react';
import type { WebSession } from '../lib/webBridge.js';
import { BrandMark, CdIcon } from './CadenceIcons.js';
import {
  CMP_ROWS,
  CODE_TABS,
  FAQ_ITEMS,
  INTEGRATIONS,
  PRICING_TIERS,
  SECURITY_ITEMS,
  SITE,
  SPOT,
  WALL,
} from './landingData.js';
import { WorkspaceSignInForm } from './WorkspaceSignInForm.js';
import portraitLin from './images/portrait-lin.webp';
import portraitZhou from './images/portrait-zhou.webp';
import portraitShen from './images/portrait-shen.webp';
import storyTeam from './images/story-team.webp';

const PORTRAITS = {
  lin: portraitLin,
  zhou: portraitZhou,
  shen: portraitShen,
} as const;

type SocialTrustPricingProps = {
  reducedMotion: boolean;
  onNavigate(href: string): void;
  onOpenContact(): void;
  macLidRef: React.RefObject<HTMLDivElement | null>;
  expired: boolean;
  onSession(session: WebSession): void;
  session?: WebSession;
  onEnterWorkspace?(): void;
  renderLoginForm: boolean;
};

function CountStat({
  to,
  suffix = '',
  label,
  reducedMotion,
}: {
  to: number;
  suffix?: string;
  label: string;
  reducedMotion: boolean;
}) {
  const [val, setVal] = useState(to);
  const ref = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el || reducedMotion || typeof IntersectionObserver === 'undefined') return;
    const io = new IntersectionObserver(
      (entries) => {
        if (!entries[0]?.isIntersecting) return;
        io.disconnect();
        const t0 = performance.now();
        const dur = 1200;
        const tick = (t: number) => {
          const k = Math.max(0, Math.min(1, (t - t0) / dur));
          const ease = 1 - Math.pow(1 - k, 3);
          setVal(Math.round(to * ease));
          if (k < 1) requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
      },
      { threshold: 0.6 },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [to, reducedMotion]);

  return (
    <div>
      <b ref={ref}>
        {val.toLocaleString('zh-CN')}
        {suffix}
      </b>
      <span>{label}</span>
    </div>
  );
}

const KB_ROWS = [14, 14, 13, 12];
const KB_BOTTOM = [1, 1, 1, 6, 1, 1, 1];
const MAC_BARS = [28, 36, 33, 45, 41, 52, 49, 61, 58, 70, 74, 86, 92];

export function SocialTrustPricing({
  reducedMotion,
  onNavigate,
  onOpenContact,
  macLidRef,
  expired,
  onSession,
  session,
  onEnterWorkspace,
  renderLoginForm,
}: SocialTrustPricingProps) {
  const [spotIdx, setSpotIdx] = useState(0);
  const [spotPaused, setSpotPaused] = useState(false);
  const [spotHover, setSpotHover] = useState(false);
  const [spotVisible, setSpotVisible] = useState(false);
  const spotElRef = useRef<HTMLDivElement | null>(null);
  const pillRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const [codeIdx, setCodeIdx] = useState(0);
  const codeTabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const [billMode, setBillMode] = useState<'monthly' | 'yearly'>('monthly');
  const [compareOpen, setCompareOpen] = useState(false);
  const [openFaq, setOpenFaq] = useState<number | null>(null);
  const [planHint, setPlanHint] = useState<string | null>(null);

  useEffect(() => {
    const el = spotElRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') {
      setSpotVisible(true);
      return;
    }
    const io = new IntersectionObserver(
      (entries) => setSpotVisible(entries[0]?.isIntersecting ?? false),
      { threshold: 0.3 },
    );
    io.observe(el);
    return () => io.disconnect();
  }, []);

  const currentSpot = SPOT[spotIdx];
  const isSpotPaused = spotPaused || spotHover || !spotVisible || reducedMotion;

  return (
    <>
      {/* Customers Spotlight + Story Card */}
      <section
        className={`cd-section cd-voices${isSpotPaused ? ' paused' : ''}`}
        id="customers"
        aria-labelledby="customers-title"
      >
        <div className="cd-wrap">
          <div className="cd-sec-head center" style={{ marginBottom: 0 }}>
            <div className="cd-chip3d-wrap cd-rv">
              <div className="cd-chip3d">
                <div className="cd-chip3d-face">
                  <CdIcon name="users" />
                </div>
              </div>
            </div>
            <h2 className="cd-h2 cd-grad cd-rv" id="customers-title" style={{ '--i': 1 } as CSSProperties}>
              让财务复核回到专业判断本身
            </h2>
            <p className="cd-lead cd-rv" style={{ '--i': 2 } as CSSProperties}>
              集团财务经理、分析团队与内控负责人使用 FA Foundry 统一月结口径与可追溯交付（以下为示例角色证言）。
            </p>
          </div>
        </div>

        <div style={{ position: 'relative' }}>
          <div className="cd-wall" aria-hidden="true">
            {WALL.map((item) => (
              <figure className="cd-wq" key={item.name}>
                <p>{item.quote}</p>
                <footer>
                  <span
                    className="cd-av"
                    style={{ '--h1': item.colors[0], '--h2': item.colors[1] } as CSSProperties}
                  >
                    {item.initials}
                  </span>
                  <span>
                    <b>{item.name}</b>
                    {item.role}
                  </span>
                </footer>
              </figure>
            ))}
          </div>

          <div
            className="cd-wrap cd-spot"
            ref={spotElRef}
            aria-roledescription="carousel"
            aria-label="团队证言"
            onMouseEnter={() => setSpotHover(true)}
            onMouseLeave={() => setSpotHover(false)}
            onFocus={() => setSpotHover(true)}
            onBlur={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setSpotHover(false);
            }}
          >
            <div className="cd-halo">
              <img
                src={PORTRAITS[currentSpot.imageKey]}
                alt={currentSpot.name}
                width={96}
                height={96}
                loading="lazy"
                decoding="async"
              />
            </div>
            <div className="cd-stars" aria-label="五星好评">
              <CdIcon name="star" fill />
              <CdIcon name="star" fill />
              <CdIcon name="star" fill />
              <CdIcon name="star" fill />
              <CdIcon name="star" fill />
            </div>
            <blockquote aria-live="polite">
              <p className="cd-spot-quote" key={currentSpot.name}>
                {currentSpot.quote}
              </p>
              <footer className="cd-spot-cite">
                <b>{currentSpot.name}</b>，{currentSpot.role}
              </footer>
            </blockquote>
            <div className="cd-spot-pills">
              <div role="tablist" aria-label="选择团队证言" style={{ display: 'contents' }}>
                {SPOT.map((item, i) => (
                  <button
                    key={item.name}
                    ref={(el) => {
                      pillRefs.current[i] = el;
                    }}
                    type="button"
                    className="cd-t-pill"
                    role="tab"
                    aria-selected={spotIdx === i}
                    tabIndex={spotIdx === i ? 0 : -1}
                    onClick={() => setSpotIdx(i)}
                    onKeyDown={(e) => {
                      const dir = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
                      if (!dir) return;
                      e.preventDefault();
                      const next = (i + dir + SPOT.length) % SPOT.length;
                      setSpotIdx(next);
                      pillRefs.current[next]?.focus();
                    }}
                  >
                    <img
                      src={PORTRAITS[item.imageKey]}
                      alt=""
                      width={38}
                      height={38}
                      loading="lazy"
                      decoding="async"
                    />
                    <span>
                      <b>{item.name}</b>
                      <small>{item.company}</small>
                    </span>
                    <span
                      className="prog"
                      key={spotIdx === i ? `prog-${spotIdx}` : `idle-${i}`}
                      onAnimationEnd={() => {
                        if (!reducedMotion && !spotPaused && spotIdx === i) {
                          setSpotIdx((prev) => (prev + 1) % SPOT.length);
                        }
                      }}
                    />
                  </button>
                ))}
              </div>
              {!reducedMotion && (
                <button
                  type="button"
                  className="cd-spot-ctrl"
                  aria-label={spotPaused ? '恢复自动轮播' : '暂停自动轮播'}
                  onClick={() => setSpotPaused((p) => !p)}
                >
                  <CdIcon name={spotPaused ? 'play' : 'pause'} fill />
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Customer Story Card */}
        <div className="cd-wrap">
          <article className="cd-card cd-story-card cd-rv">
            <figure>
              <img
                src={storyTeam}
                alt="华宸物业示例财务团队在暮色会议室内核对月结台账与预实差异表"
                width={1800}
                height={1200}
                loading="lazy"
                decoding="async"
              />
            </figure>
            <div className="cd-sc-body">
              <span className="cd-label">基准示例实践</span>
              <h3 className="cd-h3">华宸物业合成账套：83 条勾稽控制与 368 条文稿事实全链路可追溯</h3>
              <div className="cd-sc-stats">
                <CountStat to={83} suffix=" 条" label="月结勾稽控制自动核对，79 条相符、4 条进整改" reducedMotion={reducedMotion} />
                <CountStat to={368} suffix=" 条" label="经营简报事实绑定精确快照与原格坐标" reducedMotion={reducedMotion} />
                <CountStat to={49816} label="收费明细行完成账龄覆盖与回款健康测算" reducedMotion={reducedMotion} />
              </div>
              <a
                className="cd-link"
                href={`#/${SITE.storySlug}`}
                onClick={(e) => {
                  e.preventDefault();
                  onNavigate(`#/${SITE.storySlug}`);
                }}
              >
                阅读华宸物业实践拆解
                <CdIcon name="arrow-right" />
              </a>
            </div>
          </article>
        </div>
      </section>

      {/* Capabilities, Interfaces & Security */}
      <section className="cd-section" id="security" aria-labelledby="security-title" style={{ paddingTop: 0 }}>
        <div className="cd-wrap">
          <div className="cd-sec-head">
            <h2 className="cd-h2 cd-grad cd-rv" id="security-title">
              贴合现有文件流，经得起权限与安全审视
            </h2>
            <p className="cd-lead cd-rv" style={{ '--i': 1 } as CSSProperties}>
              无需改造核心 ERP，直接承接财务导出的月结表与台账，以行级隔离、快照哈希和四类状态分离守住治理底线。
            </p>
          </div>
          <div className="cd-trust">
            <div className="cd-card cd-rv">
              <div className="cd-t-head">
                <h3>接口与核心能力</h3>
                <a
                  className="cd-link cd-small"
                  href="#/changelog"
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate('#/changelog');
                  }}
                >
                  查看近期发布
                  <CdIcon name="arrow-right" />
                </a>
              </div>
              <ul className="cd-ints">
                {INTEGRATIONS.map((item) => (
                  <li className="cd-int" key={item.title}>
                    <span className="ic">
                      <CdIcon name={item.icon} />
                    </span>
                    <div>
                      <b>{item.title}</b>
                      <small>{item.desc}</small>
                    </div>
                  </li>
                ))}
              </ul>
              <div className="cd-code">
                <div className="cd-code-top">
                  <span className="cd-label">可信数字与证据结构示例</span>
                  <div role="tablist" aria-label="数据结构示例" style={{ display: 'flex', gap: 2 }}>
                    {CODE_TABS.map((tab, i) => (
                      <button
                        key={tab.label}
                        ref={(el) => {
                          codeTabRefs.current[i] = el;
                        }}
                        type="button"
                        className="cd-code-tab"
                        role="tab"
                        aria-selected={codeIdx === i}
                        tabIndex={codeIdx === i ? 0 : -1}
                        onClick={() => setCodeIdx(i)}
                        onKeyDown={(e) => {
                          if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
                            e.preventDefault();
                            const next = 1 - i;
                            setCodeIdx(next);
                            codeTabRefs.current[next]?.focus();
                          }
                        }}
                      >
                        {tab.label}
                      </button>
                    ))}
                  </div>
                </div>
                <pre tabIndex={0} aria-label="可信数字与证据结构 JSON 示例">
                  {CODE_TABS[codeIdx].lines.map((line, idx) => {
                    const match = line.match(/^(\s*)("[^"]+")(: )(.*)$/);
                    if (!match) return <span key={idx}>{line + '\n'}</span>;
                    return (
                      <span key={idx}>
                        {match[1]}
                        <span className="k">{match[2]}</span>
                        {match[3]}
                        <span className="s">{match[4]}</span>
                        {'\n'}
                      </span>
                    );
                  })}
                </pre>
              </div>
            </div>

            <div className="cd-card cd-rv" style={{ '--i': 1 } as CSSProperties}>
              <div className="cd-t-head">
                <h3>安全与治理边界</h3>
                <a
                  className="cd-link cd-small"
                  href="#/legal/security"
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate('#/legal/security');
                  }}
                >
                  安全架构说明
                  <CdIcon name="arrow-right" />
                </a>
              </div>
              <ul className="cd-sec-list">
                {SECURITY_ITEMS.map((item) => (
                  <li key={item.title}>
                    <span className="ic">
                      <CdIcon name={item.icon} />
                    </span>
                    <div>
                      <b>{item.title}</b>
                      <span>{item.desc}</span>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      </section>

      {/* Deployment & Pricing */}
      <section
        className="cd-section"
        id="pricing"
        aria-labelledby="pricing-title"
        style={{ paddingTop: 'clamp(40px, 5vw, 72px)' }}
      >
        <div className="cd-wrap">
          <div className="cd-sec-head center" style={{ marginBottom: 0 }}>
            <div className="cd-chip3d-wrap cd-rv">
              <div className="cd-chip3d">
                <div className="cd-chip3d-face">
                  <CdIcon name="receipt" />
                </div>
              </div>
            </div>
            <h2 className="cd-h2 cd-grad cd-rv" id="pricing-title" style={{ '--i': 1 } as CSSProperties}>
              从单机试用平滑扩展到集团团队协作
            </h2>
            <p className="cd-lead cd-rv" style={{ '--i': 2 } as CSSProperties}>
              本地单节点零成本启动示例账套；多人协作可按团队或企业私有化方案自托管部署。
            </p>
            <div
              className="cd-billing cd-rv"
              style={{ '--i': 3, marginTop: '0.8rem' } as CSSProperties}
              role="radiogroup"
              aria-label="计费周期"
              data-bill={billMode}
            >
              <span className="cd-billing-thumb" aria-hidden="true" />
              <button
                type="button"
                role="radio"
                aria-checked={billMode === 'monthly'}
                tabIndex={billMode === 'monthly' ? 0 : -1}
                onClick={() => setBillMode('monthly')}
                onKeyDown={(e) => {
                  if (['ArrowRight', 'ArrowLeft', 'ArrowUp', 'ArrowDown'].includes(e.key)) {
                    e.preventDefault();
                    setBillMode('yearly');
                  }
                }}
              >
                按月
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={billMode === 'yearly'}
                tabIndex={billMode === 'yearly' ? 0 : -1}
                onClick={() => setBillMode('yearly')}
                onKeyDown={(e) => {
                  if (['ArrowRight', 'ArrowLeft', 'ArrowUp', 'ArrowDown'].includes(e.key)) {
                    e.preventDefault();
                    setBillMode('monthly');
                  }
                }}
              >
                按年
                <span className="save">省 2 个月</span>
              </button>
            </div>
          </div>

          <div className="cd-tiers" data-count="3">
            {PRICING_TIERS.map((tier, idx) => (
              <article
                key={tier.id}
                className={`cd-tier cd-rv${tier.featured ? ' feat' : ''}`}
                style={{ '--i': idx } as CSSProperties}
              >
                {tier.featured && (
                  <span
                    className="cd-meteor"
                    style={{ '--mdur': '5.5s', '--mw': '90px', '--mdel': '1.5s' } as CSSProperties}
                    aria-hidden="true"
                  />
                )}
                <div className="cd-tier-top">
                  <h3>{tier.name}</h3>
                  {tier.badge && <span className="cd-badge">{tier.badge}</span>}
                </div>
                <div className="cd-price">
                  <span className="cd-price-num" key={`${tier.id}-${billMode}`}>
                    {billMode === 'monthly' ? tier.monthly : tier.yearly}
                  </span>
                  {(billMode === 'monthly' ? tier.perMonthly : tier.perYearly) && (
                    <span className="cd-price-per">
                      {billMode === 'monthly' ? tier.perMonthly : tier.perYearly}
                    </span>
                  )}
                </div>
                <p className="cd-bill-note">{billMode === 'monthly' ? tier.noteMonthly : tier.noteYearly}</p>
                <p className="desc">{tier.desc}</p>
                {tier.action === 'contact' ? (
                  <button type="button" className="cd-btn cd-btn-muted" onClick={onOpenContact}>
                    {tier.cta}
                  </button>
                ) : (
                  <a
                    className={`cd-btn ${tier.featured ? 'cd-btn-primary' : 'cd-btn-muted'}`}
                    href="#start"
                    onClick={(e) => {
                      e.preventDefault();
                      setPlanHint(`已选「${tier.name}」，请使用下方工作空间账号登录或联系管理员开通。`);
                      onNavigate('#start');
                    }}
                  >
                    {tier.cta}
                  </a>
                )}
                <ul>
                  {tier.features.map((feat) => (
                    <li key={feat}>
                      <CdIcon name="check" />
                      {feat}
                    </li>
                  ))}
                </ul>
              </article>
            ))}
          </div>

          <div className="cd-price-foot">
            <span>团队版与企业版报价为占位参考方案，均支持自托管容器部署，数据留存客户本地或私有环境。</span>
            <button
              type="button"
              className="cd-compare-btn"
              aria-expanded={compareOpen}
              aria-controls="cd-compare"
              onClick={() => setCompareOpen((o) => !o)}
            >
              对比全部功能
              <CdIcon name="chev-down" />
            </button>
          </div>

          <div className={`cd-collapse${compareOpen ? ' open' : ''}`} id="cd-compare">
            <div>
              <div className="cd-cmp-wrap">
                <table className="cd-cmp">
                  <caption className="cd-sr-only">各部署方案功能对比</caption>
                  <thead>
                    <tr>
                      <th scope="col">能力项</th>
                      <th scope="col">单机试用版</th>
                      <th scope="col">团队协作版</th>
                      <th scope="col">企业私有化</th>
                    </tr>
                  </thead>
                  <tbody>
                    {CMP_ROWS.map((row, idx) =>
                      row.length === 1 ? (
                        <tr className="grp" key={idx}>
                          <th colSpan={4} scope="colgroup">
                            {row[0]}
                          </th>
                        </tr>
                      ) : (
                        <tr key={idx}>
                          <th scope="row">{row[0]}</th>
                          {row.slice(1).map((cell, cIdx) => (
                            <td key={cIdx}>
                              {cell === 1 ? (
                                <>
                                  <CdIcon name="check" />
                                  <span className="cd-sr-only">支持</span>
                                </>
                              ) : cell === 0 ? (
                                <>
                                  <span className="no" aria-hidden="true" />
                                  <span className="cd-sr-only">不支持</span>
                                </>
                              ) : (
                                cell
                              )}
                            </td>
                          ))}
                        </tr>
                      ),
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* FAQ */}
      <section
        className="cd-section"
        id="faq"
        aria-labelledby="faq-title"
        style={{ paddingTop: 'clamp(40px, 5vw, 72px)' }}
      >
        <div className="cd-wrap cd-faq">
          <div className="cd-faq-aside">
            <h2 className="cd-h2 cd-grad cd-rv" id="faq-title">
              常见问题
            </h2>
            <p className="cd-body cd-rv" style={{ '--i': 1 } as CSSProperties}>
              需要核对私有化部署拓扑、模型合规或账套适配？直接联系产品与工程团队。
            </p>
            <button
              type="button"
              className="cd-btn cd-btn-ghost cd-rv"
              style={{ '--i': 2 } as CSSProperties}
              onClick={onOpenContact}
            >
              预约方案沟通
            </button>
          </div>
          <div className="cd-acc cd-rv" style={{ '--i': 1 } as CSSProperties}>
            {FAQ_ITEMS.map((item, idx) => {
              const isOpen = openFaq === idx;
              return (
                <div className="cd-acc-item" key={item.q}>
                  <h3>
                    <button
                      type="button"
                      className="cd-acc-q"
                      id={`cd-fq-${idx}`}
                      aria-expanded={isOpen}
                      aria-controls={`cd-fa-${idx}`}
                      onClick={() => setOpenFaq((cur) => (cur === idx ? null : idx))}
                    >
                      {item.q}
                      <span className="pm">
                        <CdIcon name="plus" />
                      </span>
                    </button>
                  </h3>
                  <div
                    className={`cd-collapse cd-acc-a${isOpen ? ' open' : ''}`}
                    id={`cd-fa-${idx}`}
                    role="region"
                    aria-labelledby={`cd-fq-${idx}`}
                  >
                    <div>
                      <p>{item.a}</p>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* CTA + Live Workspace Login + Scroll-Opening CSS MacBook */}
      <section className="cd-cta" id="start" aria-labelledby="start-title">
        <div className="cd-wrap cd-cta-grid">
          <div>
            <h2 className="cd-h2 cd-grad cd-rv" id="start-title">
              登录工作空间，
              <br className="cd-br-desk" />
              开启本期财务分析
            </h2>
            <p className="cd-lead cd-rv" style={{ '--i': 1 } as CSSProperties}>
              使用工作空间个人账号、企业 OIDC 单点登录或管理员签发的成员凭证，立即进入华宸物业示例或本期月结任务。
            </p>
            <div className="cd-cta-meta cd-rv" style={{ '--i': 2 } as CSSProperties}>
              <a
                className="cd-link"
                href="#/signin"
                onClick={(e) => {
                  e.preventDefault();
                  onNavigate('#/signin');
                }}
              >
                打开独立登录页
                <CdIcon name="arrow-right" />
              </a>
              <button type="button" className="cd-btn cd-btn-ghost cd-btn-sm" onClick={onOpenContact}>
                预约方案沟通
              </button>
            </div>
          </div>

          <div className="cd-login-box cd-rv" style={{ '--i': 2 } as CSSProperties}>
            <div className="cd-login-head">
              <h3>工作空间登录</h3>
              <span className="cd-label">Workspace Auth</span>
            </div>
            {renderLoginForm && (
              <WorkspaceSignInForm
                expired={expired}
                onSession={onSession}
                session={session}
                onEnterWorkspace={onEnterWorkspace}
                planHint={planHint}
              />
            )}
          </div>
        </div>

        <div className="cd-wrap">
          <div className="cd-mac" aria-hidden="true">
            <div className="cd-mac-lid" ref={macLidRef}>
              <div className="cd-mac-screen">
                <div className="cd-mac-digest">
                  <div className="cd-md-top">
                    <BrandMark />
                    华宸物业 · 2026-08 期间核对总览
                    <span className="cd-status" style={{ marginLeft: 'auto' }}>
                      版本 2
                    </span>
                  </div>
                  <div className="cd-md-kpis">
                    <div>
                      勾稽控制相符
                      <b>79 / 83</b>
                    </div>
                    <div>
                      文稿绑定事实
                      <b>368 条</b>
                    </div>
                    <div>
                      已认可看板卡
                      <b>5 张</b>
                    </div>
                  </div>
                  <div className="cd-md-bars">
                    {MAC_BARS.map((height, i) => (
                      <i key={i} style={{ height: `${height}%` }} />
                    ))}
                  </div>
                </div>
              </div>
            </div>
            <div className="cd-mac-base" />
            <div className="cd-mac-deck">
              <div className="cd-kb">
                {KB_ROWS.map((count, rIdx) => (
                  <div className="cd-kb-row" key={rIdx}>
                    {Array.from({ length: count }).map((_, kIdx) => (
                      <span className="cd-key" key={kIdx} />
                    ))}
                  </div>
                ))}
                <div className="cd-kb-row">
                  {KB_BOTTOM.map((w, idx) => (
                    <span className={`cd-key${w > 1 ? ' w6' : ''}`} key={idx} />
                  ))}
                </div>
              </div>
            </div>
            <div className="cd-mac-fade" />
          </div>
        </div>
      </section>
    </>
  );
}
