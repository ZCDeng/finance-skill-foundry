import '@fontsource-variable/geist';
import '@fontsource-variable/geist-mono';
import './cadence.css';

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from 'react';
import type { WebSession } from '../lib/webBridge.js';
import { BrandMark, CadenceSprite, CdIcon } from './CadenceIcons.js';
import { HeroSection } from './HeroSection.js';
import { BentoAndWorkflow } from './BentoAndWorkflow.js';
import { SocialTrustPricing } from './SocialTrustPricing.js';
import {
  ChangelogRoute,
  LegalRoute,
  NotFoundRoute,
  SignInRoute,
  StoryRoute,
} from './InnerRoutes.js';
import { SITE } from './landingData.js';

type RouteName = 'home' | 'changelog' | 'story' | 'signin' | 'legal' | '404';
type ParsedRoute = { name: RouteName; anchor?: string | null };

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const FOCUSABLE =
  'a[href],button:not([disabled]),input:not([disabled]),select,textarea,[tabindex]:not([tabindex="-1"])';

const TITLES: Record<RouteName, string> = {
  home: SITE.homeTitle,
  changelog: `更新日志 | ${SITE.brand}`,
  story: `华宸物业实践拆解 | ${SITE.brand}`,
  signin: `登录工作空间 | ${SITE.brand}`,
  legal: `安全与合规说明 | ${SITE.brand}`,
  '404': `未找到页面 | ${SITE.brand}`,
};

function parseHash(hash: string): ParsedRoute {
  const h = hash || '';
  if (h.startsWith('#/')) {
    const p = h.slice(1).replace(/\/+$/, '') || '/';
    if (p === '/') return { name: 'home' };
    if (p === '/changelog') return { name: 'changelog' };
    if (p === `/${SITE.storySlug}`) return { name: 'story' };
    if (p === '/signin') return { name: 'signin' };
    const m = p.match(/^\/legal(?:\/(privacy|terms|security|subprocessors))?$/);
    if (m) return { name: 'legal', anchor: m[1] ? `legal-${m[1]}` : null };
    return { name: '404' };
  }
  if (h.length > 1) {
    const id = decodeURIComponent(h.slice(1));
    if (id.startsWith('legal-')) return { name: 'legal', anchor: id };
    return { name: 'home', anchor: id };
  }
  return { name: 'home' };
}

function clamp(v: number, a: number, b: number) {
  return Math.max(a, Math.min(b, v));
}

export type CadenceLandingProps = {
  expired: boolean;
  onSession(session: WebSession): void;
  session?: WebSession;
  onEnterWorkspace?(): void;
};

export function CadenceLanding({
  expired,
  onSession,
  session,
  onEnterWorkspace,
}: CadenceLandingProps) {
  const [reducedMotion, setReducedMotion] = useState(() =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(prefers-reduced-motion: reduce)').matches
      : false,
  );
  const [route, setRoute] = useState<ParsedRoute>(() => {
    const currentHash = typeof window !== 'undefined' ? window.location.hash : '';
    if (!currentHash && expired) return { name: 'signin' };
    return parseHash(currentHash);
  });
  const [routeAnimKey, setRouteAnimKey] = useState(0);
  const [scrolled, setScrolled] = useState(false);
  const [activeNav, setActiveNav] = useState<string>('');
  const [menuOpen, setMenuOpen] = useState(false);
  const [toasts, setToasts] = useState<Array<{ id: number; msg: string }>>([]);

  /* Newsletter footer form */
  const [newsEmail, setNewsEmail] = useState('');
  const [newsErr, setNewsErr] = useState('');
  const [newsBusy, setNewsBusy] = useState(false);

  /* Contact sales native <dialog> */
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const [contactOpen, setContactOpen] = useState(false);
  const [contactSubmitted, setContactSubmitted] = useState<{
    name: string;
    email: string;
    summary: string;
  } | null>(null);
  const [contactCopied, setContactCopied] = useState(false);
  const [contactBusy, setContactBusy] = useState(false);
  const [contactErrors, setContactErrors] = useState<Record<string, string>>({});
  const [contactValues, setContactValues] = useState({
    name: '',
    email: '',
    company: '',
    size: '',
    message: '',
  });

  const rootRef = useRef<HTMLDivElement | null>(null);
  const mainRef = useRef<HTMLElement | null>(null);
  const pillRef = useRef<HTMLElement | null>(null);
  const navToggleRef = useRef<HTMLButtonElement | null>(null);
  const mnavPanelRef = useRef<HTMLDivElement | null>(null);
  const tiltRef = useRef<HTMLDivElement | null>(null);
  const macLidRef = useRef<HTMLDivElement | null>(null);
  const railRef = useRef<HTMLElement | null>(null);
  const stepsBoxRef = useRef<HTMLDivElement | null>(null);
  const toastSeqRef = useRef(0);

  const pushToast = useCallback((msg: string) => {
    const id = ++toastSeqRef.current;
    setToasts((prev) => [...prev, { id, msg }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((item) => item.id !== id));
    }, 3800);
  }, []);

  /* Activate dark-only Cadence document attribute only while landing is mounted */
  useEffect(() => {
    const html = document.documentElement;
    const prevTitle = document.title;
    html.setAttribute('data-cadence-landing', 'true');
    return () => {
      html.removeAttribute('data-cadence-landing');
      document.title = prevTitle;
    };
  }, []);

  /* Track reduced motion preference */
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onChange = () => setReducedMotion(mq.matches);
    mq.addEventListener?.('change', onChange);
    return () => mq.removeEventListener?.('change', onChange);
  }, []);

  /* Sync document title */
  useEffect(() => {
    document.title = TITLES[route.name] || TITLES.home;
  }, [route.name]);

  /* Scroll to anchor or top on route change */
  const applyAnchor = useCallback(
    (anchor: string | null | undefined, instant: boolean) => {
      if (anchor) {
        requestAnimationFrame(() => {
          const target = document.getElementById(anchor);
          target?.scrollIntoView?.({ behavior: instant || reducedMotion ? 'auto' : 'smooth', block: 'start' });
        });
      } else if (typeof window.scrollTo === 'function' && !navigator.userAgent.includes('jsdom')) {
        window.scrollTo({ top: 0, behavior: instant || reducedMotion ? 'auto' : 'smooth' });
      }
    },
    [reducedMotion],
  );

  const navigate = useCallback(
    (href: string) => {
      setMenuOpen(false);
      const next = parseHash(href);
      try {
        if (window.location.hash !== href) {
          history.pushState(null, '', href);
        }
      } catch {
        /* ignore in restricted environments */
      }
      setRoute((prev) => {
        const routeChanged = prev.name !== next.name;
        if (routeChanged) {
          setRouteAnimKey((k) => k + 1);
          requestAnimationFrame(() => mainRef.current?.focus({ preventScroll: true }));
        }
        applyAnchor(next.anchor, routeChanged);
        return next;
      });
    },
    [applyAnchor],
  );

  /* Browser hashchange / popstate listener */
  useEffect(() => {
    const sync = () => {
      const next = parseHash(window.location.hash);
      setRoute((prev) => {
        const changed = prev.name !== next.name;
        if (changed) setRouteAnimKey((k) => k + 1);
        applyAnchor(next.anchor, changed);
        return next;
      });
    };
    window.addEventListener('hashchange', sync);
    window.addEventListener('popstate', sync);
    return () => {
      window.removeEventListener('hashchange', sync);
      window.removeEventListener('popstate', sync);
    };
  }, [applyAnchor]);

  /* Initial hash anchor alignment */
  useEffect(() => {
    if (route.anchor) applyAnchor(route.anchor, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /* Measure pill nav horizontal spread & bind scroll-linked transforms */
  useEffect(() => {
    const measureSpread = () => {
      const pill = pillRef.current;
      if (!pill) return;
      const vw = window.innerWidth;
      if (vw < 960) {
        pill.style.setProperty('--spread', '0px');
        return;
      }
      const gutter = clamp(vw * 0.04, 16, 40);
      const spread = Math.max(0, (vw - pill.offsetWidth) / 2 - gutter);
      pill.style.setProperty('--spread', `${spread.toFixed(1)}px`);
    };

    let ticking = false;
    const frame = () => {
      ticking = false;
      setScrolled(window.scrollY > 40);
      if (route.name !== 'home' || reducedMotion) {
        if (tiltRef.current) tiltRef.current.style.transform = 'none';
        if (macLidRef.current) macLidRef.current.style.transform = 'none';
        return;
      }
      const vh = window.innerHeight || 900;
      if (tiltRef.current) {
        const r = tiltRef.current.getBoundingClientRect();
        const p = clamp(1 - (r.top - vh * 0.1) / (vh * 0.55), 0, 1);
        tiltRef.current.style.transform = `rotateX(${((1 - p) * 20).toFixed(2)}deg)`;
      }
      if (macLidRef.current) {
        const r2 = macLidRef.current.getBoundingClientRect();
        const p2 = clamp((vh - r2.top) / (vh * 0.72), 0, 1);
        macLidRef.current.style.transform = `rotateX(${(-68 + p2 * 68).toFixed(2)}deg)`;
      }
      const isDesk =
        typeof window.matchMedia === 'function' ? window.matchMedia('(min-width: 960px)').matches : true;
      if (railRef.current && stepsBoxRef.current && isDesk) {
        const b = stepsBoxRef.current.getBoundingClientRect();
        if (b.height > 0) {
          railRef.current.style.setProperty('--p', clamp((vh * 0.5 - b.top) / b.height, 0, 1).toFixed(3));
        }
      }
    };
    const onScroll = () => {
      if (!ticking) {
        ticking = true;
        requestAnimationFrame(frame);
      }
    };
    const onResize = () => {
      measureSpread();
      onScroll();
    };
    measureSpread();
    frame();
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onResize);
    if (document.fonts?.ready) {
      void document.fonts.ready.then(() => measureSpread());
    }
    return () => {
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('resize', onResize);
    };
  }, [route.name, reducedMotion]);

  /* Scroll reveal (.cd-rv -> .in) with immediate in-view safety net */
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const targets = Array.from(root.querySelectorAll('.cd-rv'));
    if (reducedMotion || typeof IntersectionObserver === 'undefined') {
      targets.forEach((el) => el.classList.add('in'));
      return;
    }
    const revealVisible = () => {
      const vh = window.innerHeight || 900;
      targets.forEach((el) => {
        if (el.classList.contains('in')) return;
        const r = el.getBoundingClientRect();
        if (r.top < vh && r.bottom > 0 && r.height > 0) el.classList.add('in');
      });
    };
    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((en) => {
          if (en.isIntersecting) {
            en.target.classList.add('in');
            io.unobserve(en.target);
          }
        });
      },
      { rootMargin: '0px 0px -6% 0px', threshold: 0.06 },
    );
    targets.forEach((el) => io.observe(el));
    requestAnimationFrame(revealVisible);
    return () => io.disconnect();
  }, [route.name, reducedMotion]);

  /* Active section spy for pill nav */
  useEffect(() => {
    if (route.name === 'changelog') {
      setActiveNav('changelog');
      return;
    }
    if (route.name !== 'home') {
      setActiveNav('');
      return;
    }
    if (typeof IntersectionObserver === 'undefined') return;
    const ids = ['product', 'workflow', 'customers', 'pricing'];
    const els = ids.map((id) => document.getElementById(id)).filter((el): el is HTMLElement => Boolean(el));
    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((en) => {
          if (en.isIntersecting) setActiveNav(en.target.id);
        });
      },
      { rootMargin: '-38% 0px -56% 0px' },
    );
    els.forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, [route.name]);

  /* Subtle mouse spotlight sheen on cards */
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const onMove = (e: PointerEvent) => {
      const card = (e.target as HTMLElement | null)?.closest('.cd-card') as HTMLElement | null;
      if (!card) return;
      const r = card.getBoundingClientRect();
      card.style.setProperty('--mx', `${(e.clientX - r.left).toFixed(0)}px`);
      card.style.setProperty('--my', `${(e.clientY - r.top).toFixed(0)}px`);
    };
    root.addEventListener('pointermove', onMove, { passive: true });
    return () => root.removeEventListener('pointermove', onMove);
  }, []);

  /* Mobile menu Escape & focus trap */
  useEffect(() => {
    if (!menuOpen) return;
    const firstLink = mnavPanelRef.current?.querySelector('a') as HTMLElement | null;
    const timer = window.setTimeout(() => firstLink?.focus(), 40);
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === 'Escape') {
        setMenuOpen(false);
        navToggleRef.current?.focus();
        return;
      }
      if (e.key !== 'Tab' || !mnavPanelRef.current) return;
      const list = Array.from(mnavPanelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE));
      if (navToggleRef.current) list.unshift(navToggleRef.current);
      if (!list.length) return;
      const first = list[0];
      const last = list[list.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener('keydown', onKey);
    };
  }, [menuOpen]);

  /* Native <dialog> synchronization */
  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    if (contactOpen) {
      if (!dlg.open) {
        if (typeof dlg.showModal === 'function') dlg.showModal();
        else dlg.setAttribute('open', '');
      }
    } else if (dlg.open) {
      if (typeof dlg.close === 'function') dlg.close();
      else dlg.removeAttribute('open');
    }
  }, [contactOpen]);

  const openContact = useCallback(() => {
    setContactSubmitted(null);
    setContactCopied(false);
    setContactErrors({});
    setContactOpen(true);
  }, []);

  const closeContact = useCallback(() => {
    setContactOpen(false);
  }, []);

  function guardImeEnter(e: KeyboardEvent) {
    if (e.key === 'Enter' && (e.nativeEvent.isComposing || e.keyCode === 229)) {
      e.preventDefault();
    }
  }

  function submitContact(e: FormEvent) {
    e.preventDefault();
    const errs: Record<string, string> = {};
    if (!contactValues.name.trim()) errs.name = '请输入您的姓名。';
    const mail = contactValues.email.trim();
    if (!mail) errs.email = '请输入工作邮箱。';
    else if (!EMAIL_RE.test(mail)) errs.email = '邮箱格式不完整，请检查后重试。';
    if (!contactValues.company.trim()) errs.company = '请输入公司或组织名称。';
    if (!contactValues.size) errs.size = '请选择财务团队规模。';
    setContactErrors(errs);
    if (Object.keys(errs).length > 0) return;

    setContactBusy(true);
    const summaryLines = [
      `联系人：${contactValues.name.trim()}`,
      `工作邮箱：${mail}`,
      `公司或组织：${contactValues.company.trim()}`,
      `财务团队规模：${contactValues.size}`,
      ...(contactValues.message.trim() ? [`分析场景：${contactValues.message.trim()}`] : []),
    ].join('\n');
    window.setTimeout(() => {
      setContactBusy(false);
      setContactSubmitted({ name: contactValues.name.trim(), email: mail, summary: summaryLines });
      setContactCopied(false);
      setContactValues({ name: '', email: '', company: '', size: '', message: '' });
    }, 350);
  }

  function submitNewsletter(e: FormEvent) {
    e.preventDefault();
    const mail = newsEmail.trim();
    if (!mail) {
      setNewsErr('请输入工作邮箱。');
      return;
    }
    if (!EMAIL_RE.test(mail)) {
      setNewsErr('邮箱格式不完整，请检查后重试。');
      return;
    }
    setNewsErr('');
    setNewsBusy(true);
    window.setTimeout(() => {
      setNewsBusy(false);
      setNewsEmail('');
      pushToast(SITE.newsToast);
    }, 550);
  }

  const navItems = useMemo(
    () => [
      { id: 'product', href: '#product', label: '核心能力' },
      { id: 'workflow', href: '#workflow', label: '工作流' },
      { id: 'customers', href: '#customers', label: '实践案例' },
      { id: 'pricing', href: '#pricing', label: '部署方案' },
      { id: 'changelog', href: '#/changelog', label: '更新日志' },
    ],
    [],
  );

  return (
    <div className="cadence-root cd-js" ref={rootRef}>
      <a className="cd-skip" href="#cd-main">
        跳至正文内容
      </a>
      <CadenceSprite />

      {/* Floating Pill Nav */}
      <header className={`cd-header${scrolled ? ' is-scrolled' : ''}`}>
        <nav className="cd-nav-pill" ref={pillRef} aria-label="主导航">
          <span className="cd-nav-bg" aria-hidden="true" />
          <a
            className="cd-brand cd-nav-brand"
            href="#/"
            aria-label="FA Foundry 首页"
            onClick={(e) => {
              e.preventDefault();
              navigate('#/');
            }}
          >
            <BrandMark />
            {SITE.brand}
          </a>
          <ul className="cd-nav-links">
            {navItems.map((item) => (
              <li key={item.id}>
                <a
                  href={item.href}
                  aria-current={activeNav === item.id ? 'location' : undefined}
                  onClick={(e) => {
                    e.preventDefault();
                    navigate(item.href);
                  }}
                >
                  {item.label}
                </a>
              </li>
            ))}
          </ul>
          <div className="cd-nav-cta">
            {session ? (
              <button
                type="button"
                className="cd-btn cd-btn-primary cd-btn-sm"
                onClick={() => onEnterWorkspace?.()}
              >
                进入工作空间
              </button>
            ) : (
              <>
                <a
                  className="cd-nav-signin"
                  href="#/signin"
                  onClick={(e) => {
                    e.preventDefault();
                    navigate('#/signin');
                  }}
                >
                  账号登录
                </a>
                <a
                  className="cd-btn cd-btn-primary cd-btn-sm"
                  href="#start"
                  onClick={(e) => {
                    e.preventDefault();
                    navigate('#start');
                  }}
                >
                  开始使用
                </a>
              </>
            )}
            <button
              ref={navToggleRef}
              type="button"
              className="cd-nav-toggle"
              aria-expanded={menuOpen}
              aria-controls="cd-mnav"
              aria-label={menuOpen ? '关闭菜单' : '打开菜单'}
              onClick={() => setMenuOpen((o) => !o)}
            >
              <CdIcon name={menuOpen ? 'x' : 'menu'} />
            </button>
          </div>
        </nav>
      </header>

      {/* Mobile Menu Sheet */}
      {menuOpen && (
        <div className="cd-mnav open" id="cd-mnav">
          <div className="cd-mnav-scrim" onClick={() => setMenuOpen(false)} />
          <div className="cd-mnav-panel" ref={mnavPanelRef} role="dialog" aria-modal="true" aria-label="导航菜单">
            {navItems.map((item) => (
              <a
                key={item.id}
                href={item.href}
                onClick={(e) => {
                  e.preventDefault();
                  navigate(item.href);
                }}
              >
                {item.label}
                <CdIcon name="chev-right" />
              </a>
            ))}
            <div className="cd-mnav-actions">
              {session ? (
                <button
                  type="button"
                  className="cd-btn cd-btn-primary"
                  style={{ gridColumn: '1 / -1' }}
                  onClick={() => {
                    setMenuOpen(false);
                    onEnterWorkspace?.();
                  }}
                >
                  进入工作空间
                </button>
              ) : (
                <>
                  <a
                    className="cd-btn cd-btn-ghost"
                    href="#/signin"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#/signin');
                    }}
                  >
                    账号登录
                  </a>
                  <a
                    className="cd-btn cd-btn-primary"
                    href="#start"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#start');
                    }}
                  >
                    开始使用
                  </a>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Main Content & Routes */}
      <main id="cd-main" ref={mainRef} tabIndex={-1}>
        <div
          key={`${route.name}-${routeAnimKey}`}
          className={`cd-route${routeAnimKey > 0 && !reducedMotion ? ' is-entering' : ''}`}
          data-route={route.name}
        >
          {route.name === 'home' && (
            <>
              <div className="cd-ambient" aria-hidden="true">
                <i />
                <i />
                <i />
              </div>
              <HeroSection
                reducedMotion={reducedMotion}
                onNavigate={navigate}
                tiltRef={tiltRef}
                signedIn={Boolean(session)}
              />
              <BentoAndWorkflow railRef={railRef} stepsBoxRef={stepsBoxRef} />
              <SocialTrustPricing
                reducedMotion={reducedMotion}
                onNavigate={navigate}
                onOpenContact={openContact}
                macLidRef={macLidRef}
                expired={expired}
                onSession={onSession}
                session={session}
                onEnterWorkspace={onEnterWorkspace}
                renderLoginForm={route.name === 'home'}
              />
            </>
          )}
          {route.name === 'changelog' && <ChangelogRoute onNavigate={navigate} onToast={pushToast} />}
          {route.name === 'story' && <StoryRoute onNavigate={navigate} />}
          {route.name === 'signin' && (
            <SignInRoute
              expired={expired}
              onSession={onSession}
              session={session}
              onEnterWorkspace={onEnterWorkspace}
              onNavigate={navigate}
            />
          )}
          {route.name === 'legal' && <LegalRoute onNavigate={navigate} />}
          {route.name === '404' && <NotFoundRoute onNavigate={navigate} />}
        </div>
      </main>

      {/* Footer */}
      <footer className="cd-footer">
        <div className="cd-wrap">
          <div className="cd-f-grid">
            <div className="cd-f-brand">
              <a
                className="cd-brand"
                href="#/"
                onClick={(e) => {
                  e.preventDefault();
                  navigate('#/');
                }}
              >
                <BrandMark />
                {SITE.brand}
              </a>
              <p>可追溯的 AI 财务分析工作台。面向财务经理与分析团队，让每一条结论都绑定原始快照与复核留痕。</p>
              <form className="cd-f-news" onSubmit={submitNewsletter} onKeyDown={guardImeEnter} noValidate>
                <label className="cd-field-label" htmlFor="cd-news-email">
                  版本动态通知说明（自托管实例默认关闭外部邮件）
                </label>
                <div className="cd-field-row" style={{ marginTop: 8 }}>
                  <input
                    className="cd-input"
                    id="cd-news-email"
                    type="email"
                    autoComplete="email"
                    placeholder="name@company.com"
                    value={newsEmail}
                    aria-invalid={newsErr ? 'true' : undefined}
                    aria-describedby={newsErr ? 'cd-news-err' : undefined}
                    onChange={(e) => {
                      setNewsEmail(e.target.value);
                      if (newsErr) setNewsErr('');
                    }}
                    required
                  />
                  <button
                    className={`cd-btn cd-btn-muted${newsBusy ? ' is-loading' : ''}`}
                    type="submit"
                    disabled={newsBusy}
                  >
                    查看订阅方式
                  </button>
                </div>
                {newsErr && (
                  <p className="cd-err" id="cd-news-err" style={{ marginTop: 8 }}>
                    <CdIcon name="alert" />
                    <span>{newsErr}</span>
                  </p>
                )}
              </form>
            </div>

            <div className="cd-f-col">
              <h2>产品</h2>
              <ul>
                <li>
                  <a
                    href="#product"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#product');
                    }}
                  >
                    核心能力
                  </a>
                </li>
                <li>
                  <a
                    href="#workflow"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#workflow');
                    }}
                  >
                    月结工作流
                  </a>
                </li>
                <li>
                  <a
                    href="#security"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#security');
                    }}
                  >
                    接口与边界
                  </a>
                </li>
                <li>
                  <a
                    href="#pricing"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#pricing');
                    }}
                  >
                    部署方案
                  </a>
                </li>
                <li>
                  <a
                    href="#/changelog"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#/changelog');
                    }}
                  >
                    更新日志
                  </a>
                </li>
              </ul>
            </div>

            <div className="cd-f-col">
              <h2>实践</h2>
              <ul>
                <li>
                  <a
                    href="#customers"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#customers');
                    }}
                  >
                    团队证言
                  </a>
                </li>
                <li>
                  <a
                    href={`#/${SITE.storySlug}`}
                    onClick={(e) => {
                      e.preventDefault();
                      navigate(`#/${SITE.storySlug}`);
                    }}
                  >
                    华宸物业示例拆解
                  </a>
                </li>
                <li>
                  <a
                    href="#faq"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#faq');
                    }}
                  >
                    常见问题
                  </a>
                </li>
              </ul>
            </div>

            <div className="cd-f-col">
              <h2>工作空间</h2>
              <ul>
                <li>
                  <a
                    href="#/signin"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#/signin');
                    }}
                  >
                    账号登录
                  </a>
                </li>
                <li>
                  <a
                    href="#start"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#start');
                    }}
                  >
                    立即开始
                  </a>
                </li>
                <li>
                  <a
                    href="#/legal/security"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#/legal/security');
                    }}
                  >
                    安全架构
                  </a>
                </li>
              </ul>
            </div>

            <div className="cd-f-col">
              <h2>合规说明</h2>
              <ul>
                <li>
                  <a
                    href="#/legal/privacy"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#/legal/privacy');
                    }}
                  >
                    数据归属
                  </a>
                </li>
                <li>
                  <a
                    href="#/legal/terms"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#/legal/terms');
                    }}
                  >
                    使用边界
                  </a>
                </li>
                <li>
                  <a
                    href="#/legal/subprocessors"
                    onClick={(e) => {
                      e.preventDefault();
                      navigate('#/legal/subprocessors');
                    }}
                  >
                    运行组件
                  </a>
                </li>
              </ul>
            </div>
          </div>

          <div className="cd-f-bottom">
            <span>© 2027 FA Foundry · 可追溯财务分析工作台</span>
            <span className="cd-f-status">工作空间认证服务在线</span>
            <div className="cd-f-social">
              <a
                href="#/changelog"
                aria-label="更新日志"
                onClick={(e) => {
                  e.preventDefault();
                  navigate('#/changelog');
                }}
              >
                <CdIcon name="rss" />
              </a>
              <a
                href="#faq"
                aria-label="帮助与常见问题"
                onClick={(e) => {
                  e.preventDefault();
                  navigate('#faq');
                }}
              >
                <CdIcon name="help" />
              </a>
              <a
                href="#/legal/security"
                aria-label="安全与治理说明"
                onClick={(e) => {
                  e.preventDefault();
                  navigate('#/legal/security');
                }}
              >
                <CdIcon name="shield" />
              </a>
            </div>
          </div>
        </div>
      </footer>

      {/* Native <dialog>: Contact Sales / Deployment Consultation */}
      <dialog
        ref={dialogRef}
        className="cd-dialog"
        aria-labelledby="cd-dlg-title"
        onClose={() => setContactOpen(false)}
        onClick={(e) => {
          if (e.target === dialogRef.current) closeContact();
        }}
      >
        <div className="cd-dlg-box">
          <button type="button" className="cd-dlg-close" aria-label="关闭窗口" onClick={closeContact}>
            <CdIcon name="x" />
          </button>
          {contactSubmitted ? (
            <div className="cd-success" role="status" style={{ marginTop: 8 }}>
              <span className="ic">
                <CdIcon name="check" />
              </span>
              <div style={{ minWidth: 0, flex: 1 }}>
                <b>已生成部署沟通摘要（本机未外发）</b>
                <p>
                  当前自托管实例不会向外部服务器发送表单数据。请复制下方摘要发送给您的实施联系人或系统管理员。
                </p>
                <pre
                  style={{
                    marginTop: 10,
                    padding: '10px 12px',
                    borderRadius: 8,
                    background: '#07080a',
                    border: '1px solid var(--cd-line)',
                    fontSize: '0.82rem',
                    lineHeight: 1.6,
                    color: 'var(--cd-text)',
                    whiteSpace: 'pre-wrap',
                  }}
                >
                  {contactSubmitted.summary}
                </pre>
                <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginTop: 10 }}>
                  <button
                    type="button"
                    className="cd-btn cd-btn-primary cd-btn-sm"
                    style={{ marginTop: 0 }}
                    onClick={() => {
                      void navigator.clipboard?.writeText(contactSubmitted.summary).then(() => {
                        setContactCopied(true);
                        pushToast('已复制部署沟通摘要。');
                      }).catch(() => {});
                    }}
                  >
                    {contactCopied ? '已复制摘要' : '复制评估摘要'}
                  </button>
                  <button type="button" onClick={closeContact}>
                    关闭
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <>
              <h2 className="cd-h3" id="cd-dlg-title" style={{ fontSize: '1.45rem' }}>
                预约方案沟通
              </h2>
              <p className="cd-small" style={{ marginTop: 6 }}>
                填写团队规模与部署需求，本地生成结构化沟通摘要以便发送给实施联系人（本实例不会向外部发送数据）。
              </p>
              <form onSubmit={submitContact} onKeyDown={guardImeEnter} noValidate>
                <div className="cd-form-grid">
                  <div className="cd-fld">
                    <label className="cd-field-label" htmlFor="cd-c-name">
                      姓名
                    </label>
                    <input
                      className="cd-input"
                      id="cd-c-name"
                      autoComplete="name"
                      value={contactValues.name}
                      aria-invalid={contactErrors.name ? 'true' : undefined}
                      onChange={(e) => {
                        setContactValues((v) => ({ ...v, name: e.target.value }));
                        setContactErrors((er) => ({ ...er, name: '' }));
                      }}
                      required
                    />
                    {contactErrors.name && (
                      <p className="cd-err">
                        <CdIcon name="alert" />
                        <span>{contactErrors.name}</span>
                      </p>
                    )}
                  </div>
                  <div className="cd-fld">
                    <label className="cd-field-label" htmlFor="cd-c-email">
                      工作邮箱
                    </label>
                    <input
                      className="cd-input"
                      id="cd-c-email"
                      type="email"
                      autoComplete="email"
                      value={contactValues.email}
                      aria-invalid={contactErrors.email ? 'true' : undefined}
                      onChange={(e) => {
                        setContactValues((v) => ({ ...v, email: e.target.value }));
                        setContactErrors((er) => ({ ...er, email: '' }));
                      }}
                      required
                    />
                    {contactErrors.email && (
                      <p className="cd-err">
                        <CdIcon name="alert" />
                        <span>{contactErrors.email}</span>
                      </p>
                    )}
                  </div>
                  <div className="cd-fld">
                    <label className="cd-field-label" htmlFor="cd-c-company">
                      公司或组织
                    </label>
                    <input
                      className="cd-input"
                      id="cd-c-company"
                      autoComplete="organization"
                      value={contactValues.company}
                      aria-invalid={contactErrors.company ? 'true' : undefined}
                      onChange={(e) => {
                        setContactValues((v) => ({ ...v, company: e.target.value }));
                        setContactErrors((er) => ({ ...er, company: '' }));
                      }}
                      required
                    />
                    {contactErrors.company && (
                      <p className="cd-err">
                        <CdIcon name="alert" />
                        <span>{contactErrors.company}</span>
                      </p>
                    )}
                  </div>
                  <div className="cd-fld">
                    <label className="cd-field-label" htmlFor="cd-c-size">
                      财务团队规模
                    </label>
                    <select
                      className="cd-input"
                      id="cd-c-size"
                      value={contactValues.size}
                      aria-invalid={contactErrors.size ? 'true' : undefined}
                      onChange={(e) => {
                        setContactValues((v) => ({ ...v, size: e.target.value }));
                        setContactErrors((er) => ({ ...er, size: '' }));
                      }}
                      required
                    >
                      <option value="">请选择</option>
                      <option value="1-10">1 至 10 人</option>
                      <option value="11-50">11 至 50 人</option>
                      <option value="51-200">51 至 200 人</option>
                      <option value="200+">200 人以上集团财务</option>
                    </select>
                    {contactErrors.size && (
                      <p className="cd-err">
                        <CdIcon name="alert" />
                        <span>{contactErrors.size}</span>
                      </p>
                    )}
                  </div>
                  <div className="cd-fld full">
                    <label className="cd-field-label" htmlFor="cd-c-msg">
                      主要分析场景 <span style={{ color: 'var(--cd-text-3)', fontWeight: 400 }}>（选填）</span>
                    </label>
                    <textarea
                      className="cd-input"
                      id="cd-c-msg"
                      rows={3}
                      placeholder="例如：多城市公司月结预实差异、收缴率与账龄回测、OIDC 私有化部署等"
                      value={contactValues.message}
                      onChange={(e) => setContactValues((v) => ({ ...v, message: e.target.value }))}
                    />
                  </div>
                </div>
                <button
                  className={`cd-btn cd-btn-primary${contactBusy ? ' is-loading' : ''}`}
                  type="submit"
                  disabled={contactBusy}
                  style={{ marginTop: 22, width: '100%' }}
                >
                  生成沟通摘要
                </button>
              </form>
            </>
          )}
        </div>
      </dialog>

      {/* Toasts */}
      <div className="cd-toasts" role="status" aria-live="polite">
        {toasts.map((item) => (
          <div className="cd-toast" key={item.id}>
            <CdIcon name="circle-check" />
            <span>{item.msg}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
