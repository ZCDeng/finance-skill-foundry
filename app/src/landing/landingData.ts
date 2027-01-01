/**
 * Structured product story and copy for FA Foundry's Cadence marketing landing page.
 * Grounded in PRODUCT.md, README.md, and docs/plans/web-implementation.md.
 * Fictional customer quotes, benchmark personas, and subscription tiers are clearly tracked.
 * Strictly zero emoji, zero Unicode dingbats, zero em dashes, zero purple hues.
 */

export const SITE = {
  brand: 'FA Foundry',
  homeTitle: 'FA Foundry | 可追溯的 AI 财务分析工作台',
  storySlug: 'customers/huachen-property',
  newsToast: '当前自托管实例未开启外部邮件推送，邮箱未外发；请登录后在「个人设置 → 个人订阅」接收站内更新。',
  changelogToast: '当前自托管实例未开启外部邮件推送，邮箱未外发；版本记录可直接在本页查阅。',
} as const;

export type FeedItem = {
  id: string;
  initials: string;
  colors: [string, string];
  name: string;
  company: string;
  text: string;
  source: string;
  sourceIcon: string;
  tags: Array<[string, '' | 'a' | 'ok' | 'warn' | 'neg']>;
  time: string;
  selected?: boolean;
};

/* All avatar gradients stay strictly within teal, steel blue, pine, slate, and warm amber (zero purple). */
export const FEED: FeedItem[] = [
  {
    id: 'feed-1',
    initials: '陈',
    colors: ['#2b6a86', '#173746'],
    name: '陈思语',
    company: '华宸物业 · 宁波城市公司',
    text: '8 月营业收入 10,580.47 万，较预算低 412.60 万，已回溯至 11·城市公司明细表 E10。',
    source: '预实差异',
    sourceIcon: 'table',
    tags: [
      ['可决策', 'a'],
      ['待经理确认', 'warn'],
    ],
    time: '4m',
    selected: true,
  },
  {
    id: 'feed-2',
    initials: '赵',
    colors: ['#3f5f8a', '#1e2f45'],
    name: '赵欣怡',
    company: '华宸物业 · 应收账龄',
    text: '8 月收费明细 49,816 行完成账龄底表生成，1 年以上欠费余额同比压降 6.4%。',
    source: '账龄底表',
    sourceIcon: 'db',
    tags: [
      ['可复算', 'ok'],
      ['Decimal', ''],
    ],
    time: '12m',
  },
  {
    id: 'feed-3',
    initials: '林',
    colors: ['#3f7a64', '#1d3a30'],
    name: '林知微',
    company: '华宸物业 · 月结控制',
    text: '83 条勾稽控制复核完成：79 条相符，4 条差异已标注原因类型并分派整改。',
    source: '勾稽控制',
    sourceIcon: 'list-checks',
    tags: [
      ['4 处差异', 'warn'],
      ['已分派', ''],
    ],
    time: '26m',
  },
  {
    id: 'feed-4',
    initials: '周',
    colors: ['#8a6330', '#453118'],
    name: '周明哲',
    company: '华宸物业 · 预收健康',
    text: '按账期剥离 8 月预收后占比 14.0%，已提交阈值提案等待财务经理确认。',
    source: '收缴分析',
    sourceIcon: 'receipt',
    tags: [
      ['预收剥离', ''],
      ['待确认', 'warn'],
    ],
    time: '41m',
  },
  {
    id: 'feed-5',
    initials: '沈',
    colors: ['#3a5f6b', '#1d3036'],
    name: '沈清岚',
    company: '华宸物业 · 外部月报复核',
    text: '导入 8 月管理层 Word 月报，368 条引用数字已完成套表单元格交叉比对。',
    source: '外部复核',
    sourceIcon: 'file',
    tags: [
      ['数字复核', 'a'],
      ['零不一致', 'ok'],
    ],
    time: '1h',
  },
  {
    id: 'feed-6',
    initials: '顾',
    colors: ['#4d6b3a', '#26361d'],
    name: '顾承泽',
    company: '华宸物业 · 下月滚动',
    text: '9 月套表滚动副本已生成并登记为新快照，科目余额表 E7 与 I7 勾稽一致。',
    source: '套表滚动',
    sourceIcon: 'loop',
    tags: [
      ['新版本', ''],
      ['保留格式', 'ok'],
    ],
    time: '2h',
  },
];

export const INCOMING: Omit<FeedItem, 'id' | 'time'>[] = [
  {
    initials: '陈',
    colors: ['#2b6a86', '#173746'],
    name: '陈思语',
    company: '华宸物业 · 公式体检',
    text: '检出 2 处跨簿引用与 1 处无缓存公式，已定位单元格并列入人工复核清单。',
    source: '公式体检',
    sourceIcon: 'sparkles',
    tags: [
      ['只提示不阻断', 'warn'],
      ['已留档', ''],
    ],
  },
  {
    initials: '赵',
    colors: ['#3f5f8a', '#1e2f45'],
    name: '赵欣怡',
    company: '华宸物业 · 13 周现金',
    text: '行业压力情景重算完成，回款延迟两周场景下第 9 周出现现金净缺口预警。',
    source: '现金情景',
    sourceIcon: 'up',
    tags: [
      ['情景对比', 'a'],
      ['不执行划拨', ''],
    ],
  },
  {
    initials: '林',
    colors: ['#3f7a64', '#1d3a30'],
    name: '林知微',
    company: '华宸物业 · 汇报签发',
    text: '2026-08 经营简报第 2 章节经理复核通过，正式 PDF 归档已移除草稿水印。',
    source: '汇报签发',
    sourceIcon: 'shield',
    tags: [
      ['经理已签发', 'ok'],
      ['版本锁定', ''],
    ],
  },
  {
    initials: '许',
    colors: ['#8a6330', '#453118'],
    name: '许知行',
    company: '华宸物业 · 合同复算',
    text: '合同台账年化合同额与计费面积复算完成，3 条偏差记录进入整改跟踪。',
    source: '数据问题',
    sourceIcon: 'filter',
    tags: [
      ['整改跟踪', 'warn'],
      ['版本 2', ''],
    ],
  },
];

export type WallQuote = {
  quote: string;
  name: string;
  role: string;
  initials: string;
  colors: [string, string];
};

export const WALL: WallQuote[] = [
  {
    quote: '管理层问起宁波营收差额时，点一下数字就直接定位到套表 E10 原格，不用再翻三版 Excel。',
    name: '贺维安',
    role: '财务总监，恒达冷链',
    initials: '贺',
    colors: ['#3f7a64', '#1d3a30'],
  },
  {
    quote: '执行、可复算、经理阅核和发布四类状态拆开记录，复核会上不再争论草稿算不算定稿。',
    name: '陆嘉铭',
    role: '财务分析经理，云杉产业园',
    initials: '陆',
    colors: ['#2b6a86', '#173746'],
  },
  {
    quote: '月结前先跑一遍工作簿公式体检，跨簿引用和写死数字一目了然，审表时间压掉一大半。',
    name: '苏晚晴',
    role: '内控与合规经理，衡泰医疗',
    initials: '苏',
    colors: ['#8a6330', '#453118'],
  },
  {
    quote: '485 万行历史账单做迁徙率回测和账龄汇总，口径参数透明可改，重跑结果完全一致。',
    name: '许知行',
    role: '资金与预算主管，安澜制造',
    initials: '许',
    colors: ['#3f5f8a', '#1e2f45'],
  },
  {
    quote: '分章节协同写经营分析报告，分析师起草完交经理逐节签发，导出 Word 和 PDF 一步到位。',
    name: '唐若冰',
    role: '集团报表负责人，朗悦商业',
    initials: '唐',
    colors: ['#3a5f6b', '#1d3036'],
  },
  {
    quote: '区域公司账号限定在各自组织范围，查数和导出都在服务端做行级隔离，IT 评审一次通过。',
    name: '韩景深',
    role: 'IT 与数据架构师，盛景商管',
    initials: '韩',
    colors: ['#4d6b3a', '#26361d'],
  },
  {
    quote: '上月确认好的表结构和项目对照表，下月导入新套表直接复用，省去大量重复手工映射。',
    name: '顾承泽',
    role: '运营财务经理，明德能源',
    initials: '顾',
    colors: ['#6b5a3a', '#36301d'],
  },
  {
    quote: '外部导入的月报自动比对三千个以内数字，哪些一致、哪些疑似换算，复核清单清清楚楚。',
    name: '赵欣怡',
    role: '区域财务经理，华宸物业',
    initials: '赵',
    colors: ['#2b6a86', '#173746'],
  },
];

export type SpotlightItem = {
  quote: string;
  name: string;
  role: string;
  company: string;
  imageKey: 'lin' | 'zhou' | 'shen';
};

export const SPOT: SpotlightItem[] = [
  {
    quote: '以前开经营分析会，半小时都在核对哪份表才是终版。现在文稿里 368 条事实直接绑定来源单元格，经理复核终于回到业务判断本身。',
    name: '林知微',
    role: '财务经理，华宸物业',
    company: '华宸物业',
    imageKey: 'lin',
  },
  {
    quote: '财务基数未确认前不放行经营分析，所有情景测算保留原始快照与参数版本。团队跨区域协作，底线和口径一条都不会乱。',
    name: '周明哲',
    role: '集团财务运营总监，盛景商管',
    company: '盛景商管',
    imageKey: 'zhou',
  },
  {
    quote: '把月结套表和百万行收费明细放进同一期间工作空间，差异拆解、账龄迁徙和下月套表滚动全链路留痕，复算结果经得起追问。',
    name: '沈清岚',
    role: '财务分析负责人，嘉恒园区',
    company: '嘉恒园区',
    imageKey: 'shen',
  },
];

export type WorkflowStep = {
  key: string;
  icon: string;
  title: string;
  body: string;
  bullets: string[];
};

export const WORKFLOW_STEPS: WorkflowStep[] = [
  {
    key: '01 导入与体检',
    icon: 'inbox',
    title: '月结套表与台账入库即快照',
    body: '导入已结账、调整后或快报 XLSX 与 CSV 台账，原文件按内容哈希留存，自动提议表结构并完成工作簿公式体检。',
    bullets: [
      '保留 Decimal 金额精度与工作表原坐标，重导形成新版本不覆盖旧账',
      '体检跨簿引用、断链 #REF!、写死数字与无缓存公式，只提示不阻断',
      '跨月复用经理已确认的表结构模板与项目对照表，减少重复整理',
    ],
  },
  {
    key: '02 勾稽与差异',
    icon: 'tag',
    title: '确认财务基数，拆解预实差异',
    body: '在统一期间版本下核对 83 条勾稽控制，定位宁波等城市公司的收入预算差异、价量分解与资产质量，再由财务经理确认本期基数。',
    bullets: [
      '按口径比较本月实际、预算与同期，清晰区分缺项与零值',
      '差异问题分派整改跟踪，保留复核快照并跨期对比整改结果',
    ],
  },
  {
    key: '03 协同与复核',
    icon: 'kanban',
    title: '分析师起草，财务经理把关签发',
    body: '同一期间内按章节协同编辑经营分析文稿、测算收缴与 13 周现金情景，执行、可复算、经理阅核与发布四类状态严格分离。',
    bullets: [
      '每条引用由服务端计算 12 类证据标签与 5 级证据等级，不按正文措辞判定',
      '导入外部 Word、PDF、PPT 月报可逐个数字比对套表与计算结果',
    ],
  },
  {
    key: '04 交付与滚动',
    icon: 'send',
    title: '五格式交付成果，一键滚动下月',
    body: '签发正式管理层简报与已认可看板，限定组织成员按权限查看可信数字并核对出处，下月套表按映射生成新副本并保留原格式。',
    bullets: [
      '支持 Word、PDF、HTML、Markdown 与 Excel 五格式导入导出',
      '下月套表滚动仅写入普通单元格并逐格留存变更记录，原始快照不变',
    ],
  },
];

export const INTEGRATIONS = [
  { icon: 'table', title: '多格式台账导入', desc: 'XLSX / CSV / JSON / MD' },
  { icon: 'db', title: 'SQL 与隔离脚本', desc: 'DuckDB + nsjail 沙箱' },
  { icon: 'widget', title: 'Univer 工作簿预览', desc: '只读定位缓存值与原格' },
  { icon: 'file', title: '五格式协同交付', desc: 'Word / PDF / HTML / MD / XLSX' },
  { icon: 'loop', title: '下月套表滚动', desc: '保留数字格式逐格留痕' },
  { icon: 'list-checks', title: '公式体检与模板', desc: '跨月复用表结构与对照' },
  { icon: 'code', title: '可信数字接口', desc: '受权读取 JSON / CSV 出处' },
  { icon: 'key', title: 'OIDC 企业单点登录', desc: '授权码 + PKCE 身份接入' },
] as const;

export const CODE_TABS = [
  {
    label: 'certified.figure',
    lines: [
      '{',
      '  "period": "2026-08",',
      '  "version": 2,',
      '  "organization": "宁波城市公司",',
      '  "metric": "营业收入",',
      '  "value_decimal": "10580.4685",',
      '  "display": "10,580.47 万元",',
      '  "source_cell": "11·城市公司明细表!E10",',
      '  "state": "manager_accepted"',
      '}',
    ],
  },
  {
    label: 'evidence.binding',
    lines: [
      '{',
      '  "draft_id": "brief-2026-08-r2",',
      '  "evidence_grade": "可决策",',
      '  "bound_claims": 368,',
      '  "controls_checked": 83,',
      '  "controls_matched": 79,',
      '  "open_exceptions": 4,',
      '  "reproducible": true,',
      '  "manager_signed": false',
      '}',
    ],
  },
] as const;

export const SECURITY_ITEMS = [
  {
    icon: 'shield',
    title: '角色与组织范围行级隔离',
    desc: '内置组织管理员、财务经理、财务分析师与只读查看者四类角色；团队部署启用 PostgreSQL 行级安全，限定组织账号无法读取跨区明细。',
  },
  {
    icon: 'lock',
    title: '原始快照与四类状态严格分离',
    desc: '资料按内容哈希留存，重导生成新版本；执行、可复算、经理阅核与发布状态独立记录，程序运行成功不等于经理认可。',
  },
  {
    icon: 'key',
    title: '个人密码、成员凭证与 OIDC 登录',
    desc: '支持服务端哈希密码、首次临时密码强制轮换、HttpOnly/SameSite 会话 Cookie、CSRF 令牌轮换与设备级远程注销。',
  },
  {
    icon: 'db',
    title: '无网络渲染器与隔离脚本沙箱',
    desc: '文档渲染容器断网并仅通过共享 Unix 套接字接收任务；Linux 脚本执行运行在独立无网络 nsjail 沙箱，隔离缺失时拒绝执行。',
  },
  {
    icon: 'history',
    title: '明确产品边界，不做黑箱操作',
    desc: '不直连 ERP、不自动过账、不执行银行付款；外部消息发送默认关闭，模型配置与额度由管理员在服务端统一管控并留存审计日志。',
  },
] as const;

export type PricingTier = {
  id: string;
  name: string;
  badge?: string;
  monthly: string;
  yearly: string;
  perMonthly: string;
  perYearly: string;
  noteMonthly: string;
  noteYearly: string;
  desc: string;
  cta: string;
  action: 'login' | 'contact';
  featured?: boolean;
  features: string[];
};

export const PRICING_TIERS: PricingTier[] = [
  {
    id: 'single',
    name: '单机试用版',
    monthly: '¥0',
    yearly: '¥0',
    perMonthly: '/ 节点',
    perYearly: '/ 节点',
    noteMonthly: '本地文件存储，开箱试用',
    noteYearly: '本地文件存储，开箱试用',
    desc: '适合个人财务经理或小团队在本机验证月结分析与华宸物业示例账套。',
    cta: '登录本地工作空间',
    action: 'login',
    features: [
      '完整财务分析、经营分析与月结工具箱',
      'CSV / XLSX / JSON / MD / TXT 资料快照',
      '工作簿公式体检与五格式文稿导入导出',
      '内置 12 课合成账套互动练习指南',
    ],
  },
  {
    id: 'team',
    name: '团队协作版',
    badge: '推荐方案',
    monthly: '¥4,800',
    yearly: '¥4,000',
    perMonthly: '/ 工作空间 / 月',
    perYearly: '/ 工作空间 / 月',
    noteMonthly: '按月订阅（示例报价）',
    noteYearly: '年付 ¥48,000，享 2 个月减免',
    desc: '适合多角色财务团队通过 Docker Compose 自托管运行，支持分章节协作与签发。',
    cta: '登录或申请试用',
    action: 'login',
    featured: true,
    features: [
      'PostgreSQL 行级安全（RLS）+ Redis 会话协作',
      'Linux nsjail 隔离脚本容器与无网络 PDF 渲染器',
      '分章节文稿协同编辑、经理复核与签发归档',
      '下月套表滚动副本生成与 12 类证据标签核验',
      '单表千万行级收费明细 DuckDB 分析与账龄回测',
      '模型中心目录加密、调用策略与月度用量统计',
    ],
  },
  {
    id: 'enterprise',
    name: '企业私有化',
    monthly: '定制',
    yearly: '定制',
    perMonthly: '',
    perYearly: '',
    noteMonthly: '年度私有化授权与实施支持',
    noteYearly: '年度私有化授权与实施支持',
    desc: '适合集团财务共享中心与多城市公司架构，按安全合规要求私有化部署。',
    cta: '预约方案沟通',
    action: 'contact',
    features: [
      '企业 OIDC / IdP 单点登录与成员权限对接',
      '多区域限定组织视图与可信数字 API 集成',
      '内网模型网关白名单与外部 OCR 服务对接',
      '独立对象网关与审计日志留存策略配置',
      '专属财务口径模板梳理与上线陪跑',
    ],
  },
];

export type CmpRow = [string] | [string, string | 0 | 1, string | 0 | 1, string | 0 | 1];

export const CMP_ROWS: CmpRow[] = [
  ['数据导入与治理'],
  ['月结套表与业务台账快照', 1, 1, 1],
  ['工作簿公式体检与表结构复用', 1, 1, 1],
  ['收费明细单表千万行级分析', 1, 1, 1],
  ['下月套表滚动副本生成', 1, 1, 1],
  ['协作、复核与交付'],
  ['分章节协同编辑与经理签发', 0, 1, 1],
  ['外部 Word / PDF / PPT 报告数字复核', 1, 1, 1],
  ['限定组织可信数字视图与导出', 0, 1, 1],
  ['部署与安全控制'],
  ['存储与隔离架构', '本地文件', 'PG RLS + Redis', '集团私有集群'],
  ['隔离脚本沙箱（Linux nsjail）', 0, 1, 1],
  ['企业 OIDC 单点登录', 0, 1, 1],
  ['自定义模型白名单与 OCR 对接', 0, 1, 1],
];

export const FAQ_ITEMS = [
  {
    q: 'FA Foundry 需要直连我们的 ERP 或财务系统吗？',
    a: '不需要。FA Foundry 读取从财务与业务系统导出的 XLSX、CSV、JSON 等文件，并按内容哈希留存为期间快照。当前不直连 ERP，也不会向账务系统自动过账或执行付款。',
  },
  {
    q: '导入带公式的 Excel 工作簿时，系统会重算公式吗？',
    a: '不会执行完整 Excel 公式重算。系统读取公式缓存值并在缺失时明确提示，同时自动完成工作簿公式体检，标出跨簿引用、断链 #REF!、写死数字和公式不一致单元格，由财务经理判断处置。',
  },
  {
    q: 'AI 生成的差异解释和文稿会自动发布给管理层吗？',
    a: '不会。系统严格区分执行状态、可复算状态、经理阅核状态和发布状态。文稿中的每条引用由服务端绑定来源快照并给出证据等级，所有正式文稿与看板数字都须经财务经理复核签发。',
  },
  {
    q: '如何保证多区域公司的成员只能看到各自权限范围内的数字？',
    a: '管理员可为成员配置可见组织列表。限定组织账号登录后仅进入受限可信数字视图，所有查询、看板卡片和 CSV 导出都在服务端按授权范围过滤，且不会暴露跨组织原始明细。',
  },
  {
    q: '支持哪些登录方式？没有账号怎么试用？',
    a: '登录表单会根据当前服务端配置自动展示可用方式，包括个人用户名或邮箱密码登录、企业 OIDC 单点登录以及管理员签发的成员凭证。本地开发可直接运行 deploy/start.py 启动试用环境。',
  },
  {
    q: '外部导入的 Word 或 PDF 月报怎么核对数字？',
    a: '在「汇报 → 外部报告复核」中可导入 Word、PDF、PPT、Markdown 或 HTML 月报，经理点击复核数字后，系统逐个比对套表单元格与计算结果，标出一致、四舍五入一致、疑似单位换算、不一致或需人工核对项。',
  },
  {
    q: '数据保存在哪里？模型调用会不会泄露工作空间资料？',
    a: '工作空间记录保存在您自托管的服务器或本地卷中（单节点用文件存储，团队版用 PostgreSQL、Redis 与文件卷）。模型服务商目录与凭证经 Fernet 加密存储，并支持管理员配置允许的内网模型主机白名单与月度额度。',
  },
  {
    q: '如何把本月确认好的口径和格式延续到下个月？',
    a: '确认过的表结构模板、项目对照表和科目映射会按工作空间跨月复用。使用「滚动到下月」可按映射把本月数写入上月套表副本并保留原有数字格式，逐格留存变更记录，原始快照保持不变。',
  },
] as const;

export type ChangelogItem = {
  date: string;
  kind: '新增' | '优化' | '修复';
  title: string;
  summary: string;
  bullets?: string[];
};

export const CHANGELOG: ChangelogItem[] = [
  {
    date: '2026-12-31',
    kind: '新增',
    title: '空白资料模板直接下载与跨月表结构复用',
    summary: '新工作空间的财务经理和分析师可直接下载八类空白与示例模板，无需先建任务；正式月结确认的表结构与对照表会在整包通过后写入工作空间跨月复用。',
    bullets: [
      '包含八套资料模板共 19 张工作表与 6 份 CSV，收费明细附空白表头与示例',
      '10 张匹配表沿用上月结构并保留待经理追认标记，旧版追认不会覆盖新映射',
    ],
  },
  {
    date: '2026-12-30',
    kind: '新增',
    title: '12 类证据标签、5 级证据等级与外部月报数字复核',
    summary: '文稿中的每条引用与事实均由服务端按来源快照、复算规则和资料时效计算证据标签，并支持导入 Word、PDF、PPT 月报逐格核对最多 3,000 个数字。',
    bullets: [
      '区分可决策、研究级、初步、假设主导与无法支持五档证据等级',
      '外部报告数字比对细分一致、四舍五入一致、疑似单位换算、不一致与需人工核对',
    ],
  },
  {
    date: '2026-12-28',
    kind: '新增',
    title: '分章节协同编辑、租约保护与无水印签发 PDF',
    summary: '支持多位财务分析师同时分章节编辑经营分析文稿，编辑期间暂缓修订与签发，经理最终复核签发后自动生成去除草稿标记的正式归档 PDF。',
  },
  {
    date: '2026-12-26',
    kind: '优化',
    title: '工作簿公式体检与下月套表滚动预览',
    summary: '导入 XLSX 时同步检查外部链接、断链 #REF!、写死数字及复制写法不一致的公式；下月滚动先预览再写入普通单元格，保留原有数字格式并逐格记账。',
  },
  {
    date: '2026-12-22',
    kind: '新增',
    title: '个人密码登录、临时密码强制轮换与设备会话管理',
    summary: '团队工作空间新增个人用户名/邮箱密码登录，管理员创建或重置成员时生成一次性临时密码，首次登录须完成轮换，并支持在个人设置中远程退出其他设备。',
  },
  {
    date: '2026-12-18',
    kind: '优化',
    title: '限定组织可信数字视图与 PostgreSQL 行级安全隔离',
    summary: '团队部署启用数据库行级安全策略与 Redis 会话，区域限定账号仅可查询所属组织的已认可看板、查数助手与出处编号，并支持受限 CSV 导出。',
  },
  {
    date: '2026-12-14',
    kind: '修复',
    title: '外观偏好刷新闪烁与导入工作簿无效日期定位',
    summary: '页面首帧绘制前恢复用户保存的外观主题，避免重新加载时闪烁；月结导入新增正文与表头无效日历日期检测，并在数据问题页按工作表汇总前 100 个位置。',
  },
];
