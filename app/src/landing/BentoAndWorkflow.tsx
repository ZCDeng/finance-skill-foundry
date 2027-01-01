import { useEffect, useRef, useState, type CSSProperties } from 'react';
import { CdIcon, BrandMark } from './CadenceIcons.js';
import { WORKFLOW_STEPS } from './landingData.js';

type BentoAndWorkflowProps = {
  railRef: React.RefObject<HTMLElement | null>;
  stepsBoxRef: React.RefObject<HTMLDivElement | null>;
};

export function BentoAndWorkflow({ railRef, stepsBoxRef }: BentoAndWorkflowProps) {
  const [activeStep, setActiveStep] = useState(0);
  const [revSwapped, setRevSwapped] = useState(false);
  const bentoRef = useRef<HTMLDivElement | null>(null);
  const stepElsRef = useRef<Array<HTMLElement | null>>([]);
  const tabElsRef = useRef<Array<HTMLButtonElement | null>>([]);

  /* Bento vignettes animate only while visible on screen */
  useEffect(() => {
    const root = bentoRef.current;
    if (!root) return;
    const cards = Array.from(root.querySelectorAll('.cd-card'));
    if (typeof IntersectionObserver === 'undefined') {
      cards.forEach((c) => c.classList.add('playing'));
      return;
    }
    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((en) => en.target.classList.toggle('playing', en.isIntersecting));
      },
      { threshold: 0.15 },
    );
    cards.forEach((c) => io.observe(c));
    return () => io.disconnect();
  }, []);

  /* Desktop scroll-driven workflow steps */
  useEffect(() => {
    if (typeof IntersectionObserver === 'undefined') return;
    const mqDesk = window.matchMedia ? window.matchMedia('(min-width: 960px)') : { matches: true };
    const io = new IntersectionObserver(
      (entries) => {
        if (!mqDesk.matches) return;
        entries.forEach((en) => {
          if (en.isIntersecting) {
            const idx = Number((en.target as HTMLElement).dataset.step);
            if (!Number.isNaN(idx)) setActiveStep(idx);
          }
        });
      },
      { rootMargin: '-50% 0px -50% 0px' },
    );
    stepElsRef.current.forEach((el) => {
      if (el) io.observe(el);
    });
    return () => io.disconnect();
  }, []);

  return (
    <>
      {/* Product Bento */}
      <section className="cd-section" id="product" aria-labelledby="product-title">
        <div className="cd-wrap">
          <div className="cd-sec-head center">
            <div className="cd-chip3d-wrap cd-rv">
              <div className="cd-chip3d">
                <div className="cd-chip3d-face">
                  <CdIcon name="zap" />
                </div>
              </div>
            </div>
            <h2 className="cd-h2 cd-grad cd-rv" id="product-title" style={{ '--i': 1 } as CSSProperties}>
              从原始底表到签发结论的每一步
            </h2>
            <p className="cd-lead cd-rv" style={{ '--i': 2 } as CSSProperties}>
              FA Foundry 把资料快照、公式体检、差异趋势、异常整改与城市公司对比放进同一期间版本，不再靠人工拼表对数。
            </p>
          </div>

          <div className="cd-cq">
            <div className="cd-bento" ref={bentoRef}>
              {/* A: Multi-source snapshot ingestion */}
              <article className="cd-card cd-b-card cd-b-wide cd-rv">
                <div className="cd-b-vis cd-v-wire" aria-hidden="true">
                  <div className="srcs">
                    <div className="cd-orb">
                      <span>
                        <CdIcon name="table" />
                      </span>
                      月结套表 XLSX
                    </div>
                    <div className="cd-orb">
                      <span>
                        <CdIcon name="db" />
                      </span>
                      收费明细 CSV
                    </div>
                    <div className="cd-orb">
                      <span>
                        <CdIcon name="briefcase" />
                      </span>
                      合同台账
                    </div>
                    <div className="cd-orb">
                      <span>
                        <CdIcon name="receipt" />
                      </span>
                      预算底表
                    </div>
                    <div className="cd-orb">
                      <span>
                        <CdIcon name="file" />
                      </span>
                      背景文档 MD
                    </div>
                    <div className="cd-orb">
                      <span>
                        <CdIcon name="layers" />
                      </span>
                      外部月报 PDF
                    </div>
                  </div>
                  <svg className="cd-wires" viewBox="0 0 200 278" preserveAspectRatio="none">
                    <path d="M0 19 C 100 19, 100 139, 200 139" />
                    <path d="M0 67 C 100 67, 100 139, 200 139" />
                    <path d="M0 115 C 100 115, 100 139, 200 139" />
                    <path d="M0 163 C 100 163, 100 139, 200 139" />
                    <path d="M0 211 C 100 211, 100 139, 200 139" />
                    <path d="M0 259 C 100 259, 100 139, 200 139" />
                    <path className="flow" style={{ '--dl': '0s' } as CSSProperties} d="M0 19 C 100 19, 100 139, 200 139" />
                    <path className="flow" style={{ '--dl': '3s' } as CSSProperties} d="M0 67 C 100 67, 100 139, 200 139" />
                    <path className="flow" style={{ '--dl': '1.2s' } as CSSProperties} d="M0 115 C 100 115, 100 139, 200 139" />
                    <path className="flow" style={{ '--dl': '.6s' } as CSSProperties} d="M0 163 C 100 163, 100 139, 200 139" />
                    <path className="flow" style={{ '--dl': '2.4s' } as CSSProperties} d="M0 211 C 100 211, 100 139, 200 139" />
                    <path className="flow" style={{ '--dl': '1.8s' } as CSSProperties} d="M0 259 C 100 259, 100 139, 200 139" />
                  </svg>
                  <div className="cd-hub">
                    <div className="cd-hub-top">
                      <BrandMark />
                      期间快照
                      <span className="cd-n">42 份</span>
                    </div>
                    <div className="cd-hub-row">
                      <CdIcon name="table" />
                      11·城市公司明细表.xlsx
                    </div>
                    <div className="cd-hub-row">
                      <CdIcon name="db" />
                      收费明细 49,816 行
                    </div>
                    <div className="cd-hub-row">
                      <CdIcon name="list-checks" />
                      83 条勾稽控制已登记
                    </div>
                    <div className="cd-hub-row">
                      <CdIcon name="lock" />
                      SHA-256 哈希不可篡改
                    </div>
                  </div>
                </div>
                <div className="cd-b-copy">
                  <h3>多源资料汇入同一期间快照</h3>
                  <p>月结套表、百万行收费明细、合同与背景文档按内容哈希留存，重新导入自动生成版本链而不覆盖历史账面。</p>
                </div>
              </article>

              {/* B: Workbook formula health scan */}
              <article className="cd-card cd-b-card cd-b-third cd-rv" style={{ '--i': 1 } as CSSProperties}>
                <div className="cd-b-vis cd-v-scan" aria-hidden="true">
                  <div className="cd-scan-card">
                    <div className="who">
                      <span
                        className="cd-av"
                        style={{ '--h1': '#3f5f8a', '--h2': '#1e2f45' } as CSSProperties}
                      >
                        体
                      </span>
                      11·城市公司明细表 · 体检中
                    </div>
                    <div className="q">
                      自动识别表头、币种与单位，扫描跨簿引用、断链 #REF!、写死数字及无缓存公式，定位至原单元格。
                    </div>
                    <div className="cd-scan-tags">
                      <span className="cd-tag a">表结构已提议</span>
                      <span className="cd-tag ok">保留 Decimal</span>
                      <span className="cd-tag warn">2 处跨簿提示</span>
                    </div>
                    <span className="cd-beam" />
                  </div>
                </div>
                <div className="cd-b-copy">
                  <h3>公式体检与表结构复用</h3>
                  <p>导入即给出公式异常提示但不阻断流程；经经理确认的表结构模板在下月自动匹配复用。</p>
                </div>
              </article>

              {/* C: Collection & variance trend */}
              <article className="cd-card cd-b-card cd-b-third cd-rv">
                <div className="cd-b-vis cd-v-graph" aria-hidden="true">
                  <div className="cd-g-head">
                    <div>
                      <span className="t">当期本年收缴率</span>
                      <b>89.4%</b>
                    </div>
                    <span className="cd-g-delta">
                      <CdIcon name="up" />
                      较上期 +3.8pp
                    </span>
                  </div>
                  <svg className="cd-graph" viewBox="0 0 280 150" preserveAspectRatio="none">
                    <line className="gl" x1="0" y1="40" x2="280" y2="40" />
                    <line className="gl" x1="0" y1="85" x2="280" y2="85" />
                    <line className="gl" x1="0" y1="130" x2="280" y2="130" />
                    <path className="ln2" d="M0 118 L28 112 L56 116 L84 104 L112 108 L140 98 L168 102 L196 96 L224 99 L252 92 L280 94" />
                    <path
                      className="area"
                      d="M0 122 L28 116 L56 119 L84 108 L112 111 L140 92 L168 96 L196 74 L224 66 L252 40 L268 22 L268 150 L0 150Z"
                    />
                    <path
                      className="ln"
                      d="M0 122 L28 116 L56 119 L84 108 L112 111 L140 92 L168 96 L196 74 L224 66 L252 40 L268 22"
                    />
                    <circle className="ring" cx="268" cy="22" r="6" />
                    <circle className="dot" cx="268" cy="22" r="4" />
                  </svg>
                </div>
                <div className="cd-b-copy">
                  <h3>口径透明的趋势与情景</h3>
                  <p>按自然年度剥离预收与欠费迁徙率，对比实绩与预算基线，修改参数后一键重跑留档。</p>
                </div>
              </article>

              {/* D: Triage & manager sign-off */}
              <article className="cd-card cd-b-card cd-b-third cd-rv" style={{ '--i': 1 } as CSSProperties}>
                <div className="cd-b-vis cd-v-triage" aria-hidden="true">
                  <div className="cd-col">
                    <div className="cd-col-h">
                      待核对<span>4</span>
                    </div>
                    <div className="cd-tk">
                      合同年化额复算偏差
                      <small>
                        <CdIcon name="filter" />
                        数据问题
                      </small>
                    </div>
                    <div className="cd-tk moving">
                      宁波营业收入差异
                      <small>
                        <CdIcon name="table" />
                        E10 格
                      </small>
                      <span className="cd-cursor c1">
                        <svg viewBox="0 0 24 24" strokeWidth="1.5">
                          <path d="M4.037 4.688a.495.495 0 0 1 .651-.651l16 6.5a.5.5 0 0 1-.063.947l-6.124 1.58a2 2 0 0 0-1.438 1.435l-1.579 6.126a.5.5 0 0 1-.947.063z" />
                        </svg>
                        <b>林经理</b>
                      </span>
                    </div>
                  </div>
                  <div className="cd-col">
                    <div className="cd-col-h">
                      经理认可<span>79</span>
                    </div>
                    <div className="cd-tk">
                      科目余额表勾稽相符
                      <small>
                        <CdIcon name="list-checks" />
                        已锁版本
                      </small>
                    </div>
                  </div>
                  <span className="cd-cursor c2">
                    <svg viewBox="0 0 24 24" strokeWidth="1.5">
                      <path d="M4.037 4.688a.495.495 0 0 1 .651-.651l16 6.5a.5.5 0 0 1-.063.947l-6.124 1.58a2 2 0 0 0-1.438 1.435l-1.579 6.126a.5.5 0 0 1-.947.063z" />
                    </svg>
                    <b>陈分析师</b>
                  </span>
                </div>
                <div className="cd-b-copy">
                  <h3>分角色协同核对与复核</h3>
                  <p>分析师起草解释并分派异常整改，财务经理逐项确认问题类型、认可基数并签发正式版本。</p>
                </div>
              </article>

              {/* E: Regional company comparison cards */}
              <article
                className={`cd-card cd-b-card cd-b-third cd-b-rev cd-rv${revSwapped ? ' swapped' : ''}`}
                style={{ '--i': 2 } as CSSProperties}
                tabIndex={0}
                onClick={() => setRevSwapped((s) => !s)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    setRevSwapped((s) => !s);
                  }
                }}
                aria-label="城市公司经营对比卡片，悬停或点击切换宁波与苏州城市公司指标"
              >
                <div className="cd-b-vis cd-v-rev" aria-hidden="true">
                  <div className="cd-acct-stack">
                    <div className="cd-acct back">
                      <div className="cd-acct-top">
                        <span className="cd-av" style={{ '--h1': '#3f7a64', '--h2': '#1d3a30' } as CSSProperties}>
                          苏
                        </span>
                        <div>
                          <b>苏州城市公司</b>
                          <small>收缴率 92.6% · 0 项异常</small>
                        </div>
                        <div className="arr">
                          ¥8,420 万<small>8 月营收</small>
                        </div>
                      </div>
                      <div className="cd-acct-bars">
                        <i style={{ height: '48%' }} />
                        <i style={{ height: '54%' }} />
                        <i style={{ height: '60%' }} />
                        <i style={{ height: '58%' }} />
                        <i style={{ height: '66%' }} />
                        <i style={{ height: '72%' }} />
                        <i style={{ height: '78%' }} />
                        <i style={{ height: '82%' }} />
                      </div>
                      <div className="cd-acct-foot">
                        <span>11·城市公司明细表</span>
                        <span style={{ color: 'var(--cd-ok)' }}>预算达标</span>
                      </div>
                    </div>
                    <div className="cd-acct front">
                      <div className="cd-acct-top">
                        <span className="cd-av" style={{ '--h1': '#8a6330', '--h2': '#453118' } as CSSProperties}>
                          宁
                        </span>
                        <div>
                          <b>宁波城市公司</b>
                          <small>收缴率 84.1% · E10 来源</small>
                        </div>
                        <div className="arr">
                          ¥10,580 万<small>8 月营收</small>
                        </div>
                      </div>
                      <div className="cd-acct-bars">
                        <i style={{ height: '34%' }} />
                        <i style={{ height: '48%' }} />
                        <i style={{ height: '41%' }} />
                        <i style={{ height: '62%' }} />
                        <i style={{ height: '55%' }} />
                        <i style={{ height: '78%' }} />
                        <i style={{ height: '70%' }} />
                        <i style={{ height: '92%' }} />
                      </div>
                      <div className="cd-acct-foot">
                        <span>较预算 -412.60 万</span>
                        <span style={{ color: 'var(--cd-warn)' }}>待复核说明</span>
                      </div>
                    </div>
                  </div>
                </div>
                <div className="cd-b-copy">
                  <h3>穿透到城市公司与原格</h3>
                  <p>从风险雷达和经营看板直接下钻城市公司明细与账单行号，只向授权组织成员展示对应范围数字。</p>
                </div>
              </article>
            </div>
          </div>
        </div>
      </section>

      {/* Workflow Story */}
      <section
        className="cd-section"
        id="workflow"
        aria-labelledby="workflow-title"
        style={{ paddingTop: 'clamp(40px, 5vw, 72px)' }}
      >
        <div className="cd-wrap">
          <div className="cd-sec-head">
            <h2 className="cd-h2 cd-grad cd-rv" id="workflow-title">
              一套工作流，走完月结分析与签发闭环
            </h2>
            <p className="cd-lead cd-rv" style={{ '--i': 1 } as CSSProperties}>
              顺着华宸物业 2026-08 期间的真实路径，看一笔收入差异如何从导入套表走向经经理签发的管理层简报。
            </p>
          </div>

          <div className="cd-story">
            <div className="cd-story-tabs" role="tablist" aria-label="月结分析流程步骤">
              {WORKFLOW_STEPS.map((step, i) => (
                <button
                  key={step.key}
                  ref={(el) => {
                    tabElsRef.current[i] = el;
                  }}
                  type="button"
                  role="tab"
                  id={`cd-tab-${i}`}
                  aria-selected={activeStep === i}
                  aria-controls={`cd-step-${i}`}
                  tabIndex={activeStep === i ? 0 : -1}
                  onClick={() => setActiveStep(i)}
                  onKeyDown={(e) => {
                    const dir = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
                    if (!dir) return;
                    e.preventDefault();
                    const next = (i + dir + WORKFLOW_STEPS.length) % WORKFLOW_STEPS.length;
                    setActiveStep(next);
                    tabElsRef.current[next]?.focus();
                  }}
                >
                  {step.key}
                </button>
              ))}
            </div>

            <div className="cd-story-steps" ref={stepsBoxRef}>
              <div className="cd-story-rail" aria-hidden="true">
                <i ref={railRef} />
              </div>
              {WORKFLOW_STEPS.map((step, i) => (
                <article
                  key={step.key}
                  ref={(el) => {
                    stepElsRef.current[i] = el;
                  }}
                  className={`cd-step${activeStep === i ? ' active' : ''}`}
                  id={`cd-step-${i}`}
                  data-step={i}
                  role="tabpanel"
                  aria-labelledby={`cd-tab-${i}`}
                >
                  <span className="cd-step-dot" aria-hidden="true" />
                  <span className="cd-step-k">
                    <CdIcon name={step.icon} />
                    {step.key}
                  </span>
                  <h3>{step.title}</h3>
                  <p>{step.body}</p>
                  <ul>
                    {step.bullets.map((bullet) => (
                      <li key={bullet}>
                        <CdIcon name="check" />
                        {bullet}
                      </li>
                    ))}
                  </ul>
                </article>
              ))}
            </div>

            <div className="cd-story-stage" aria-hidden="true">
              {/* Screen 0: Sources & Snapshot */}
              <div className={`cd-screen${activeStep === 0 ? ' on' : ''}`}>
                <div className="cd-frame">
                  <div className="cd-win">
                    <div className="cd-win-top">
                      <CdIcon name="inbox" />
                      <h4>资料快照与导入</h4>
                      <span className="cd-pill">
                        <CdIcon name="plus" />
                        2026-08 版本 2
                      </span>
                    </div>
                    <div className="cd-win-body">
                      <div className="cd-srow">
                        <span className="ic">
                          <CdIcon name="table" />
                        </span>
                        <div>
                          <b>11·城市公司明细表.xlsx</b>
                          <small>已结账 · 人民币 · 万元</small>
                        </div>
                        <svg className="cd-spark" viewBox="0 0 92 26">
                          <path d="M0 20 L12 18 L24 19 L36 14 L48 16 L60 10 L72 12 L84 6 L92 4" />
                        </svg>
                        <span className="cd-sw" />
                      </div>
                      <div className="cd-srow">
                        <span className="ic">
                          <CdIcon name="db" />
                        </span>
                        <div>
                          <b>收费与欠费明细.csv</b>
                          <small>49,816 行 · Decimal 精度</small>
                        </div>
                        <svg className="cd-spark" viewBox="0 0 92 26">
                          <path d="M0 16 L12 17 L24 13 L36 15 L48 12 L60 14 L72 9 L84 11 L92 8" />
                        </svg>
                        <span className="cd-sw" />
                      </div>
                      <div className="cd-srow">
                        <span className="ic">
                          <CdIcon name="briefcase" />
                        </span>
                        <div>
                          <b>合同台账与项目对照表.xlsx</b>
                          <small>10 张匹配表沿用上月模板</small>
                        </div>
                        <svg className="cd-spark" viewBox="0 0 92 26">
                          <path d="M0 12 L12 14 L24 10 L36 13 L48 8 L60 11 L72 9 L84 12 L92 7" />
                        </svg>
                        <span className="cd-sw" />
                      </div>
                      <div className="cd-srow">
                        <span className="ic">
                          <CdIcon name="file" />
                        </span>
                        <div>
                          <b>外部管理层月报.docx</b>
                          <small>待经理点击数字交叉复核</small>
                        </div>
                        <svg className="cd-spark" viewBox="0 0 92 26">
                          <path d="M0 22 L12 20 L24 21 L36 18 L48 19 L60 15 L72 17 L84 13 L92 14" />
                        </svg>
                        <span className="cd-sw" />
                      </div>
                      <div className="cd-snippet">
                        <span className="c"># 资料快照留存原始哈希，重导生成版本链</span>
                        {'\n'}foundry <span className="k">--task</span> <span className="s">2026-08</span> dataset-add{' '}
                        <span className="s">&quot;11·城市公司明细表.xlsx&quot;</span>
                      </div>
                    </div>
                  </div>
                </div>
              </div>

              {/* Screen 1: Controls & Variance */}
              <div className={`cd-screen${activeStep === 1 ? ' on' : ''}`}>
                <div className="cd-frame">
                  <div className="cd-win">
                    <div className="cd-win-top">
                      <CdIcon name="tag" />
                      <h4>勾稽控制与差异排名</h4>
                      <span className="cd-pill">
                        <CdIcon name="calendar" />
                        2026-08 基数已确认
                      </span>
                    </div>
                    <div className="cd-win-body">
                      <div className="cd-kpis">
                        <div className="cd-kpi">
                          <span>勾稽控制</span>
                          <b>
                            83<em>79 相符</em>
                          </b>
                        </div>
                        <div className="cd-kpi">
                          <span>待确认差异</span>
                          <b>
                            4<em className="dn">2 待外部</em>
                          </b>
                        </div>
                        <div className="cd-kpi cd-m-hide">
                          <span>事实引用绑定</span>
                          <b>
                            368<em>100%</em>
                          </b>
                        </div>
                      </div>
                      <div>
                        <div className="cd-trow h">
                          <span>分析项</span>
                          <span>影响权重</span>
                          <span style={{ textAlign: 'right' }}>差额</span>
                          <span className="cd-m-hide" style={{ textAlign: 'right' }}>
                            状态
                          </span>
                        </div>
                        <div className="cd-trow">
                          <span className="nm">宁波营收预实差异</span>
                          <span className="cd-bar" style={{ '--w': 1 } as CSSProperties} />
                          <span className="cd-tnum ct">-412.6万</span>
                          <span className="cd-trend cd-m-hide">待复核</span>
                        </div>
                        <div className="cd-trow">
                          <span className="nm">应收账龄迁徙测算</span>
                          <span className="cd-bar" style={{ '--w': 0.78 } as CSSProperties} />
                          <span className="cd-tnum ct">244.2万</span>
                          <span className="cd-trend cd-m-hide">已复算</span>
                        </div>
                        <div className="cd-trow">
                          <span className="nm">8 月预收剥离占比</span>
                          <span className="cd-bar m" style={{ '--w': 0.62 } as CSSProperties} />
                          <span className="cd-tnum ct">14.0%</span>
                          <span className="cd-trend dn cd-m-hide">待定阈值</span>
                        </div>
                        <div className="cd-trow">
                          <span className="nm">收缴率量差与率差</span>
                          <span className="cd-bar m" style={{ '--w': 0.46 } as CSSProperties} />
                          <span className="cd-tnum ct">13.6万</span>
                          <span className="cd-trend cd-m-hide">可决策</span>
                        </div>
                        <div className="cd-trow">
                          <span className="nm">科目余额表 E7/I7</span>
                          <span className="cd-bar m" style={{ '--w': 0.34 } as CSSProperties} />
                          <span className="cd-tnum ct">0.00</span>
                          <span className="cd-trend dn cd-m-hide">相符</span>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>

              {/* Screen 2: Collaborative Review Board */}
              <div className={`cd-screen${activeStep === 2 ? ' on' : ''}`}>
                <div className="cd-frame">
                  <div className="cd-win">
                    <div className="cd-win-top">
                      <CdIcon name="kanban" />
                      <h4>复核与签发看板</h4>
                      <span className="cd-pill">
                        <CdIcon name="filter" />
                        四类状态分离
                      </span>
                    </div>
                    <div className="cd-win-body">
                      <div className="cd-board">
                        <div className="cd-lane cd-m-hide">
                          <div className="cd-lane-h">
                            待整改<span>4</span>
                          </div>
                          <div className="cd-rc">
                            <b>合同年化额复算偏差</b>
                            <div className="cd-rc-meta">
                              <span>已分派整改</span>
                              <span className="cd-rc-money">3 处</span>
                            </div>
                          </div>
                          <div className="cd-rc">
                            <b>跨簿公式无缓存提示</b>
                            <div className="cd-rc-meta">
                              <span>需人工核对</span>
                              <span className="cd-rc-money">2 格</span>
                            </div>
                          </div>
                        </div>
                        <div className="cd-lane">
                          <div className="cd-lane-h">
                            经理复核中<span>3</span>
                          </div>
                          <div className="cd-rc hl">
                            <b>宁波城市公司 8 月营业收入差异说明</b>
                            <div className="cd-rc-meta">
                              <span className="who">
                                <span
                                  className="cd-av"
                                  style={{ '--h1': '#2b6a86', '--h2': '#173746' } as CSSProperties}
                                >
                                  陈
                                </span>
                                <span
                                  className="cd-av"
                                  style={{ '--h1': '#3f7a64', '--h2': '#1d3a30' } as CSSProperties}
                                >
                                  林
                                </span>
                              </span>
                              <span className="cd-rc-money">E10 格</span>
                            </div>
                            <span className="cd-tag a" style={{ alignSelf: 'flex-start' }}>
                              证据等级：可决策
                            </span>
                          </div>
                          <div className="cd-rc">
                            <b>13 周现金压力情景</b>
                            <div className="cd-rc-meta">
                              <span>6 种压力</span>
                              <span className="cd-rc-money">可复算</span>
                            </div>
                          </div>
                        </div>
                        <div className="cd-lane">
                          <div className="cd-lane-h">
                            已认可签发<span>5</span>
                          </div>
                          <div className="cd-rc">
                            <b>2026-08 财务基数确认</b>
                            <div className="cd-rc-meta">
                              <span>林知微签发</span>
                              <span className="cd-rc-money">版本 2</span>
                            </div>
                          </div>
                          <div className="cd-rc">
                            <b>应收账龄与坏账准备</b>
                            <div className="cd-rc-meta">
                              <span>已钉看板</span>
                              <span className="cd-rc-money">49,816 行</span>
                            </div>
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>

              {/* Screen 3: Deliverable & Rollforward */}
              <div className={`cd-screen${activeStep === 3 ? ' on' : ''}`}>
                <div className="cd-frame">
                  <div className="cd-win">
                    <div className="cd-win-top">
                      <CdIcon name="send" />
                      <h4>正式简报与下月滚动</h4>
                      <span className="cd-pill on">
                        <CdIcon name="link" />
                        2026-08 经营简报 · 终稿
                      </span>
                    </div>
                    <div className="cd-win-body">
                      <div className="cd-mail">
                        <div className="cd-mrow">
                          <span>签发人</span>
                          <b>林知微 · 财务经理（正式归档已去草稿水印）</b>
                        </div>
                        <div className="cd-mrow">
                          <span>权限范围</span>
                          <b>集团管理层 · 限定组织仅见所属城市公司</b>
                        </div>
                        <div className="cd-mrow">
                          <span>关键结论</span>
                          <b>8 月营收与回款核心偏差及 9 月滚动安排</b>
                        </div>
                        <div className="cd-mbody">
                          <span>
                            1. 宁波城市公司 8 月营业收入 <span className="v">10,580.47 万元</span>，精确绑定{' '}
                            <span className="v">11·城市公司明细表!E10</span>。
                          </span>
                          <span>
                            2. 本期 83 条勾稽控制 79 条相符，4 条差异已附处置原因并进入整改跟踪。
                          </span>
                          <span>
                            3. 9 月滚动套表副本已按映射生成，原始快照保持只读不变。
                          </span>
                        </div>
                      </div>
                      <div className="cd-rcpts">
                        <span className="who">
                          <span className="cd-av" style={{ '--h1': '#3f7a64', '--h2': '#1d3a30' } as CSSProperties}>
                            林
                          </span>
                          <span className="cd-av" style={{ '--h1': '#2b6a86', '--h2': '#173746' } as CSSProperties}>
                            陈
                          </span>
                          <span className="cd-av" style={{ '--h1': '#3f5f8a', '--h2': '#1e2f45' } as CSSProperties}>
                            赵
                          </span>
                          <span className="cd-av" style={{ '--h1': '#8a6330', '--h2': '#453118' } as CSSProperties}>
                            周
                          </span>
                        </span>
                        <span>
                          Word / PDF / HTML / Markdown / <b>Excel</b>
                        </span>
                        <span className="cd-pill">
                          <CdIcon name="search" />
                          核对出处编号
                        </span>
                      </div>
                      <div className="cd-sendbar">
                        <CdIcon name="circle-check" />
                        <div>
                          <b>版本 2 已归档并同步可信数字接口</b>
                          <small>保留完整运行哈希与审计日志</small>
                        </div>
                        <div className="cd-sendstats">
                          <span>
                            <b>368</b>绑定事实
                          </span>
                          <span>
                            <b>5</b>交付格式
                          </span>
                          <span>
                            <b>0</b>未验差异
                          </span>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>
    </>
  );
}
