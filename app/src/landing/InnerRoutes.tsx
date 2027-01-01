import { useState, type FormEvent, type KeyboardEvent } from 'react';
import type { WebSession } from '../lib/webBridge.js';
import { BrandMark, CdIcon } from './CadenceIcons.js';
import { CHANGELOG, SITE } from './landingData.js';
import { WorkspaceSignInForm } from './WorkspaceSignInForm.js';
import portraitLin from './images/portrait-lin.webp';
import portraitShen from './images/portrait-shen.webp';
import storyTeam from './images/story-team.webp';
import storyDetail from './images/story-detail.webp';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

export function ChangelogRoute({
  onNavigate,
  onToast,
}: {
  onNavigate(href: string): void;
  onToast(message: string): void;
}) {
  const [kind, setKind] = useState<'all' | '新增' | '优化' | '修复'>('all');
  const [query, setQuery] = useState('');
  const [email, setEmail] = useState('');
  const [emailErr, setEmailErr] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const q = query.trim().toLowerCase();
  const matchesQuery = (item: (typeof CHANGELOG)[number]) =>
    !q ||
    `${item.title} ${item.summary} ${(item.bullets ?? []).join(' ')}`.toLowerCase().includes(q);
  const filtered = CHANGELOG.filter((item) => (kind === 'all' || item.kind === kind) && matchesQuery(item));

  function handleSubscribe(e: FormEvent) {
    e.preventDefault();
    const trimmed = email.trim();
    if (!trimmed) {
      setEmailErr('请输入工作邮箱。');
      return;
    }
    if (!EMAIL_RE.test(trimmed)) {
      setEmailErr('邮箱格式不完整，请检查后重试。');
      return;
    }
    setEmailErr('');
    setSubmitting(true);
    window.setTimeout(() => {
      setSubmitting(false);
      setEmail('');
      onToast(SITE.changelogToast);
    }, 550);
  }

  function guardIme(e: KeyboardEvent) {
    if (e.key === 'Enter' && (e.nativeEvent.isComposing || e.keyCode === 229)) {
      e.preventDefault();
    }
  }

  return (
    <section className="cd-page">
      <div className="cd-wrap">
        <nav className="cd-crumb" aria-label="面包屑导航">
          <a
            href="#/"
            onClick={(e) => {
              e.preventDefault();
              onNavigate('#/');
            }}
          >
            首页
          </a>
          <CdIcon name="chev-right" />
          <span aria-current="page">更新日志</span>
        </nav>
        <div className="cd-cl-head">
          <div>
            <h1 className="cd-display cd-grad" style={{ fontSize: 'clamp(2.2rem, 1.5rem + 2.8vw, 3.8rem)' }}>
              更新日志
            </h1>
            <p className="cd-lead" style={{ marginTop: '1rem' }}>
              记录 FA Foundry 在数据治理、证据标签、协作复核与部署隔离上的每一次交付。
            </p>
          </div>
          <form
            className="cd-f-news"
            style={{ margin: 0, width: 'min(100%, 380px)' }}
            onSubmit={handleSubscribe}
            onKeyDown={guardIme}
            noValidate
          >
            <label className="cd-field-label" htmlFor="cd-cl-sub-email">
              版本通知说明（自托管实例默认不外发邮件）
            </label>
            <div className="cd-field-row" style={{ marginTop: 8 }}>
              <input
                className="cd-input"
                id="cd-cl-sub-email"
                type="email"
                autoComplete="email"
                placeholder="name@company.com"
                value={email}
                aria-invalid={emailErr ? 'true' : undefined}
                aria-describedby={emailErr ? 'cd-cl-sub-err' : undefined}
                onChange={(e) => {
                  setEmail(e.target.value);
                  if (emailErr) setEmailErr('');
                }}
                required
              />
              <button
                className={`cd-btn cd-btn-muted${submitting ? ' is-loading' : ''}`}
                type="submit"
                disabled={submitting}
              >
                查看说明
              </button>
            </div>
            {emailErr && (
              <p className="cd-err" id="cd-cl-sub-err" style={{ marginTop: 8 }}>
                <CdIcon name="alert" />
                <span>{emailErr}</span>
              </p>
            )}
          </form>
        </div>

        <div className="cd-cl-tools">
          <div className="cd-chips" role="group" aria-label="按类型筛选更新">
            {(['all', '新增', '优化', '修复'] as const).map((k) => {
              const count = CHANGELOG.filter((item) => (k === 'all' || item.kind === k) && matchesQuery(item)).length;
              return (
                <button
                  key={k}
                  type="button"
                  className="cd-chip"
                  aria-pressed={kind === k}
                  onClick={() => setKind(k)}
                >
                  {k === 'all' ? '全部' : k}
                  <span>{count}</span>
                </button>
              );
            })}
          </div>
          <div className="cd-search-in">
            <CdIcon name="search" />
            <label className="cd-sr-only" htmlFor="cd-cl-search">
              搜索更新记录
            </label>
            <input
              className="cd-input"
              id="cd-cl-search"
              type="search"
              placeholder="搜索更新关键词"
              autoComplete="off"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={guardIme}
            />
          </div>
        </div>

        <div className="cd-cl-list" aria-live="polite">
          {filtered.length === 0 ? (
            <div className="cd-empty">
              <span className="ic">
                <CdIcon name="search" />
              </span>
              <b>没有匹配的更新记录</b>
              <p>可以尝试更换关键词，或清除筛选条件查看全部版本记录。</p>
              <button
                type="button"
                className="cd-btn cd-btn-ghost cd-btn-sm"
                style={{ marginTop: 8 }}
                onClick={() => {
                  setQuery('');
                  setKind('all');
                }}
              >
                清除筛选
              </button>
            </div>
          ) : (
            filtered.map((entry) => (
              <article className="cd-entry" key={`${entry.date}-${entry.title}`}>
                <div>
                  <time dateTime={entry.date}>{entry.date}</time>
                  <div className="tags">
                    <span className={`cd-kind${entry.kind === '新增' ? ' new' : ''}`}>{entry.kind}</span>
                  </div>
                </div>
                <div>
                  <h2>{entry.title}</h2>
                  <p>{entry.summary}</p>
                  {entry.bullets && (
                    <ul>
                      {entry.bullets.map((b) => (
                        <li key={b}>{b}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </article>
            ))
          )}
        </div>
      </div>
    </section>
  );
}

export function StoryRoute({ onNavigate }: { onNavigate(href: string): void }) {
  return (
    <article className="cd-page">
      <div className="cd-wrap">
        <nav className="cd-crumb" aria-label="面包屑导航">
          <a
            href="#customers"
            onClick={(e) => {
              e.preventDefault();
              onNavigate('#customers');
            }}
          >
            团队实践
          </a>
          <CdIcon name="chev-right" />
          <span aria-current="page">华宸物业（基准示例账套）</span>
        </nav>

        <header className="cd-cs-hero">
          <span className="cd-label">基准示例实践</span>
          <h1 className="cd-display cd-grad">
            华宸物业：同一期间版本
            <br className="cd-br-desk" />
            完成 83 条勾稽与 368 条事实绑定
          </h1>
          <p className="cd-lead">
            华宸物业是 FA Foundry 内置的多城市公司合成账套。围绕 2026-08 月结结果，财务分析师与财务经理在同一工作空间内完成导入体检、基数确认、账龄收缴与管理层简报签发。
          </p>
          <figure className="cd-cs-cover">
            <img
              src={storyTeam}
              alt="华宸物业示例财务团队在暮色会议室核对月结资料与城市公司明细表"
              width={1800}
              height={1200}
              loading="lazy"
              decoding="async"
            />
          </figure>
        </header>

        <div className="cd-cs-grid">
          <dl className="cd-cs-facts">
            <div>
              <dt>账套性质</dt>
              <dd>FA Foundry 内置合成账套</dd>
            </div>
            <div>
              <dt>示例行业</dt>
              <dd>多城市物业与商管运营</dd>
            </div>
            <div>
              <dt>期间版本</dt>
              <dd>2026-08（版本 2）</dd>
            </div>
            <div>
              <dt>资料规模</dt>
              <dd>42 份快照 · 49,816 行收费明细</dd>
            </div>
            <div>
              <dt>协同角色</dt>
              <dd>财务经理、分析师、只读查看者</dd>
            </div>
            <div>
              <dt>交付形态</dt>
              <dd>签发 PDF、Word、可信看板与 9 月滚动套表</dd>
            </div>
          </dl>

          <div className="cd-prose">
            <h2>月结之后的真正耗时：不是算表，是证明数字从哪来</h2>
            <p>
              多城市公司月结完成后，财务团队往往同时面对合并套表、各城市明细、收费流水与合同台账。过去每当管理层追问「宁波城市公司 8 月营业收入为何低于预算」，分析师都需要回到多个版本的 Excel 文件里逐格比对口径与取数公式。
            </p>
            <p>
              在 FA Foundry 的华宸物业示例工作空间中，全部 42 份资料按内容哈希入库为不可变快照。11·城市公司明细表中的营业收入单元格 E10 保留 XML 原值 10580.4685 万元，展示为 10,580.47 万元，并与差异桥接、风险雷达及经营简报直接绑定。
            </p>

            <h2>表结构跨月复用与 83 条勾稽控制</h2>
            <p>
              导入套表时系统先执行公式体检并提议表结构。经理确认一次后，下月导入的 10 张匹配表自动沿用结构模板并标记待追认。当期 83 条勾稽控制检出 79 条相符、4 处差异（其中 2 条等待外部确认），异常记录直接分派整改跟踪并留存复核快照。
            </p>

            <figure className="cd-cs-figure">
              <img
                src={storyDetail}
                alt="桌面俯拍：财务人员对照纸质工作底稿与装订账册核对勾稽记录"
                width={1200}
                height={800}
                loading="lazy"
                decoding="async"
              />
              <figcaption>所有公式体检提示、人工核对项与整改原因均按期间版本独立归档。</figcaption>
            </figure>

            <blockquote className="cd-pull">
              <p>
                以前开经营分析会，半小时都在核对哪份表才是终版。现在文稿里 368 条事实直接绑定来源单元格，经理复核终于回到业务判断本身。
              </p>
              <footer>
                <img src={portraitLin} alt="林知微" width={44} height={44} loading="lazy" decoding="async" />
                <span>
                  <b>林知微（示例角色）</b>
                  <span>财务经理，华宸物业</span>
                </span>
              </footer>
            </blockquote>

            <h2>分章节协同签发与九月套表滚动</h2>
            <p>
              分析师完成应收账龄底表（49,816 行）与 13 周现金情景推演后，与财务经理分章节协同定稿 2026-08 经营简报。经理在界面确认审批并签发后，系统导出不含草稿水印的正式 PDF，并按映射生成 9 月套表滚动副本，科目余额表 E7 与 I7 均保持 1,858,000,000 勾稽一致。
            </p>

            <div className="cd-cs-stats">
              <div>
                <b>83 条</b>
                <span>月结勾稽控制集中核对，4 处差异全程留痕</span>
              </div>
              <div>
                <b>368 条</b>
                <span>文稿事实占位符精确绑定来源单元格</span>
              </div>
              <div>
                <b>49,816</b>
                <span>收费明细行完成账龄覆盖与回款测算</span>
              </div>
            </div>

            <div className="cd-next-cta">
              <div>
                <b style={{ display: 'block', fontSize: '1.15rem', fontWeight: 560, letterSpacing: '-0.02em' }}>
                  登录后直接打开华宸物业示例工作空间
                </b>
                <span className="cd-small">支持 12 课互动指南，体验完整的月结核对、经营分析与签发流程。</span>
              </div>
              <a
                className="cd-btn cd-btn-primary"
                href="#start"
                onClick={(e) => {
                  e.preventDefault();
                  onNavigate('#start');
                }}
              >
                登录工作空间
                <CdIcon name="arrow-right" className="cd-i-arr" />
              </a>
            </div>
          </div>
        </div>
      </div>
    </article>
  );
}

export function SignInRoute({
  expired,
  onSession,
  session,
  onEnterWorkspace,
  onNavigate,
}: {
  expired: boolean;
  onSession(session: WebSession): void;
  session?: WebSession;
  onEnterWorkspace?(): void;
  onNavigate(href: string): void;
}) {
  return (
    <section className="cd-page" style={{ paddingBottom: 'clamp(40px, 6vw, 80px)' }}>
      <div className="cd-wrap cd-auth">
        <div className="cd-card cd-auth-card">
          <BrandMark />
          <h1>登录工作空间</h1>
          <p>请输入工作空间账号与密码，或使用管理员配置的组织单点登录与成员凭证。</p>
          <div className="cd-auth-form-wrap">
            <WorkspaceSignInForm
              expired={expired}
              onSession={onSession}
              session={session}
              onEnterWorkspace={onEnterWorkspace}
            />
          </div>
          <p className="cd-auth-legal">
            想先了解产品能力？{' '}
            <a
              href="#/"
              onClick={(e) => {
                e.preventDefault();
                onNavigate('#/');
              }}
            >
              返回首页
            </a>
            。继续登录即表示您了解本工作空间的{' '}
            <a
              href="#/legal/security"
              onClick={(e) => {
                e.preventDefault();
                onNavigate('#/legal/security');
              }}
            >
              安全边界
            </a>{' '}
            与{' '}
            <a
              href="#/legal/privacy"
              onClick={(e) => {
                e.preventDefault();
                onNavigate('#/legal/privacy');
              }}
            >
              数据归属说明
            </a>
            。
          </p>
        </div>

        <aside className="cd-auth-side">
          <img
            src={storyDetail}
            alt=""
            width={1200}
            height={800}
            loading="lazy"
            decoding="async"
          />
          <blockquote className="cd-auth-quote">
            <p>把月结套表和百万行收费明细放进同一期间工作空间，差异拆解、账龄迁徙和下月滚动全链路留痕。</p>
            <footer>
              <img src={portraitShen} alt="沈清岚" width={40} height={40} loading="lazy" decoding="async" />
              <span>
                <b>沈清岚（示例角色）</b>
                财务分析负责人，嘉恒园区
              </span>
            </footer>
          </blockquote>
        </aside>
      </div>
    </section>
  );
}

export function LegalRoute({ onNavigate }: { onNavigate(href: string): void }) {
  return (
    <section className="cd-page">
      <div className="cd-wrap">
        <nav className="cd-crumb" aria-label="面包屑导航">
          <a
            href="#/"
            onClick={(e) => {
              e.preventDefault();
              onNavigate('#/');
            }}
          >
            首页
          </a>
          <CdIcon name="chev-right" />
          <span aria-current="page">安全与合规说明</span>
        </nav>
        <h1 className="cd-display cd-grad" style={{ fontSize: 'clamp(2.1rem, 1.4rem + 2.5vw, 3.5rem)' }}>
          安全、边界与数据归属说明
        </h1>
        <p className="cd-lead" style={{ marginTop: '1rem' }}>
          面向自托管部署与企业评审方的简明架构摘要（部署前请由组织法务与安全团队按实际托管环境复核）。
        </p>

        <div className="cd-legal">
          <nav className="cd-toc" aria-label="本页目录">
            {[
              ['privacy', '数据归属与隐私'],
              ['terms', '使用边界'],
              ['security', '安全控制'],
              ['subprocessors', '运行组件'],
            ].map(([slug, label]) => (
              <a
                key={slug}
                href={`#/legal/${slug}`}
                onClick={(e) => {
                  e.preventDefault();
                  onNavigate(`#/legal/${slug}`);
                }}
              >
                {label}
              </a>
            ))}
          </nav>

          <div>
            <section id="legal-privacy" aria-labelledby="lp">
              <h2 id="lp">数据归属与隐私</h2>
              <p>
                导入 FA Foundry 的财务套表、业务台账、分析运行记录与文稿草稿全部保存在部署方控制的数据目录或数据库中。单节点使用本地文件存储，团队环境使用部署方自管 PostgreSQL、Redis 与文件卷。
              </p>
              <h3>系统记录的信息</h3>
              <ul>
                <li>账号与角色信息：成员标识、角色授权、可见组织范围与会话审计日志。</li>
                <li>原始资料快照：按内容哈希保存原始上传文件及元数据，重新导入形成版本链。</li>
                <li>模型调用用量：按自然月记录调用次数、Token、延迟与估算费用，供管理员审计。</li>
              </ul>
            </section>

            <section id="legal-terms" aria-labelledby="lt">
              <h2 id="lt">使用边界</h2>
              <p>
                FA Foundry 是辅助财务经理进行数据分析、差异调查与汇报协同的工作台，不替代财务经理的专业判断与审批职责。
              </p>
              <ul>
                <li>不直连 ERP，读取导入文件；不执行正式凭证过账或银行资金划拨。</li>
                <li>不执行完整 Excel 公式重算，导入采用缓存值并在缺失时提示。</li>
                <li>AI 解释与外部报告数字比对仅作辅助校验，正式发布与对外发送须由经理复核签发。</li>
              </ul>
            </section>

            <section id="legal-security" aria-labelledby="ls">
              <h2 id="ls">安全控制</h2>
              <p>
                以下安全机制已在当前 Web 架构中实现并纳入自动化回归验证（不含未取得的第三方认证声明）：
              </p>
              <ul>
                <li>基于 HttpOnly / SameSite 会话 Cookie 与每次写操作校验的 CSRF 令牌，角色切换强制轮换凭证。</li>
                <li>支持个人密码登录、一次性临时密码首次强制修改、成员凭证与企业 OIDC（授权码 + PKCE）。</li>
                <li>团队部署启用 PostgreSQL 行级安全（RLS），限定组织成员仅能访问授权组织的已认可数字。</li>
                <li>文档渲染容器断网运行并仅通过 Unix 套接字通信；Linux 脚本执行运行在隔离无网络 nsjail 沙箱。</li>
                <li>模型凭证在服务端通过 Fernet 密钥加密保存于工作空间，管理员可限定内网模型主机白名单。</li>
              </ul>
            </section>

            <section id="legal-subprocessors" aria-labelledby="lsp">
              <h2 id="lsp">核心运行组件与外部依赖</h2>
              <p>FA Foundry 默认自托管运行，除非管理员主动配置外部模型或 OCR 服务，否则不向第三方云服务外发财务资料。</p>
              <table className="cd-sub-table">
                <thead>
                  <tr>
                    <th scope="col">组件</th>
                    <th scope="col">用途</th>
                    <th scope="col">运行位置</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>PostgreSQL / 文件卷</td>
                    <td>工作空间记录、期间快照与行级隔离</td>
                    <td>部署方自有主机或集群</td>
                  </tr>
                  <tr>
                    <td>Redis</td>
                    <td>多实例会话存储与任务实时协作通知</td>
                    <td>部署方内网</td>
                  </tr>
                  <tr>
                    <td>隔离渲染器与沙箱</td>
                    <td>无网络 PDF/Office 导出与受限脚本计算</td>
                    <td>部署方无网络容器</td>
                  </tr>
                  <tr>
                    <td>外部模型 / OCR（可选）</td>
                    <td>仅在管理员配置并授权后调用</td>
                    <td>管理员批准的服务商或内网网关</td>
                  </tr>
                </tbody>
              </table>
            </section>
          </div>
        </div>
      </div>
    </section>
  );
}

export function NotFoundRoute({ onNavigate }: { onNavigate(href: string): void }) {
  return (
    <section className="cd-page">
      <div className="cd-wrap cd-nf">
        <span className="code-big cd-grad">404</span>
        <h1 className="cd-h2">未找到该页面</h1>
        <p className="cd-body">链接可能已失效，或您访问的路由不存在。</p>
        <a
          className="cd-btn cd-btn-primary"
          href="#/"
          onClick={(e) => {
            e.preventDefault();
            onNavigate('#/');
          }}
        >
          返回首页
        </a>
      </div>
    </section>
  );
}
