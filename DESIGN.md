---
name: FA Foundry
description: 以任务、持续对话与真实成果组织的财务经理工作台（基于 BoardUI MIT 体系重构）。
colors: {fnd-bg: '#f7f7f7', fnd-surface: '#ffffff', fnd-surface-strong: '#f2f2f2', fnd-ink: '#0a0a0a', fnd-muted: '#595959', fnd-line: '#e5e5e5', fnd-accent: '#1454e0', fnd-on-accent: '#ffffff', fnd-selection-surface: '#ebebeb', fnd-line-hover: '#cccccc', fnd-focus: '#2563eb', fnd-selected: '#1454e0', fnd-on-selected: '#ffffff', fnd-warning: '#b91c1c', fnd-warning-line: '#dc2626', fnd-warning-fill: '#dc26261a', fnd-negative: '#94463d', fnd-level-ok: '#2f6b3a', fnd-level-watch: '#9a5310', fnd-level-watch-fill: '#d977061f', fnd-bg-dark: '#121212', fnd-surface-dark: '#1e1e1e', fnd-surface-strong-dark: '#171717', fnd-ink-dark: '#efefef', fnd-muted-dark: '#a3a3a3', fnd-line-dark: '#2e2e2e', fnd-accent-dark: '#3b82f6', fnd-on-accent-dark: '#ffffff', fnd-selection-surface-dark: '#262626', fnd-line-hover-dark: '#4a4a4a', fnd-focus-dark: '#60a5fa', fnd-selected-dark: '#60a5fa', fnd-on-selected-dark: '#121212', fnd-warning-dark: '#f87171', fnd-warning-line-dark: '#f87171', fnd-warning-fill-dark: '#f871711f', fnd-negative-dark: '#d9a097', fnd-level-ok-dark: '#86efac', fnd-level-watch-dark: '#fdba74', fnd-level-watch-fill-dark: '#fdba741f'}
typography:
  headline: {fontFamily: '''Noto Sans SC'', ''PingFang SC'', system-ui, sans-serif', fontSize: 24px, fontWeight: 600, lineHeight: 32px}
  task-title: {fontFamily: '''Noto Sans SC'', ''PingFang SC'', system-ui, sans-serif', fontSize: 20px, fontWeight: 600, lineHeight: 28px}
  title: {fontFamily: '''Noto Sans SC'', ''PingFang SC'', system-ui, sans-serif', fontSize: 16px, fontWeight: 600, lineHeight: 24px}
  body: {fontFamily: '''Noto Sans SC'', ''PingFang SC'', system-ui, sans-serif', fontSize: 14px, lineHeight: 22px, letterSpacing: '0'}
  small: {fontFamily: '''Noto Sans SC'', ''PingFang SC'', system-ui, sans-serif', fontSize: 13px}
  label: {fontFamily: '''Noto Sans SC'', ''PingFang SC'', system-ui, sans-serif', fontSize: 12px}
  document: {fontFamily: '''Noto Sans SC'', ''PingFang SC'', system-ui, sans-serif', fontSize: 16px, lineHeight: 28px}
  document-title: {fontFamily: '''Noto Sans SC'', ''PingFang SC'', system-ui, sans-serif', fontSize: 28px, fontWeight: 700, lineHeight: 36px}
  document-chapter: {fontFamily: '''Noto Sans SC'', ''PingFang SC'', system-ui, sans-serif', fontSize: 22px, fontWeight: 700, lineHeight: 30px}
  document-section: {fontFamily: '''Noto Sans SC'', ''PingFang SC'', system-ui, sans-serif', fontSize: 18px, fontWeight: 700, lineHeight: 26px}
  composer: {fontFamily: '''Noto Sans SC'', sans-serif', fontSize: 16px, lineHeight: 28px}
  brand: {fontFamily: '''Asap Sharp'', ''Noto Sans SC'', sans-serif', fontSize: 22px, fontWeight: 700, lineHeight: 1}
  figure: {fontFamily: '''IBM Plex Mono'', ''Noto Sans SC'', ''PingFang SC'', system-ui, sans-serif', fontSize: 14px, fontWeight: 400, lineHeight: 22px}
rounded: {mark: 8px, control: 10px, container: 16px, card: 24px, pill: 9999px}
spacing: {control-gap: 8px, compact: 8px, small: 12px, grid-gap: 20px, workspace-gap: 20px, gutter: 24px, section-gap: 32px}
components:
  button-primary: {backgroundColor: '{colors.fnd-accent}', textColor: '{colors.fnd-on-accent}', typography: '{typography.body}', rounded: '{rounded.control}', padding: 0 12px, height: 36px}
  button-secondary: {backgroundColor: transparent, textColor: '{colors.fnd-ink}', typography: '{typography.body}', rounded: '{rounded.control}', padding: 0 12px, height: 36px}
  input: {backgroundColor: '{colors.fnd-surface}', textColor: '{colors.fnd-ink}', typography: '{typography.body}', rounded: '{rounded.control}', padding: 0 12px, height: 36px}
  nav-current: {backgroundColor: '{colors.fnd-selection-surface}', textColor: '{colors.fnd-selected}', typography: '{typography.body}', rounded: '{rounded.control}', padding: 0 12px, height: 36px}
  chip: {backgroundColor: transparent, textColor: '{colors.fnd-ink}', typography: '{typography.label}', rounded: '{rounded.pill}', padding: 4px 10px}
  card: {backgroundColor: '{colors.fnd-surface}', textColor: '{colors.fnd-ink}', rounded: '{rounded.container}', padding: 20px 24px}
  card-compact: {backgroundColor: '{colors.fnd-surface}', textColor: '{colors.fnd-ink}', rounded: '{rounded.container}', padding: 16px}
  workspace-tab: {backgroundColor: transparent, textColor: '{colors.fnd-muted}', typography: '{typography.small}', padding: 12px 0}
  disclosure: {backgroundColor: transparent, textColor: '{colors.fnd-ink}', typography: '{typography.body}', rounded: '{rounded.mark}', padding: 5px 8px 5px 32px}
---

# Design System: FA Foundry

## Overview

**Creative North Star: "基于 BoardUI 的财务经理任务工作台"**

2026-12-26 完成全站 UI、交互与动效升级，全面切换至 **BoardUI MIT 开源体系**（[BoardUI/boardui](https://github.com/BoardUI/boardui)，详见 [LICENSE](app/src/components/boardui/LICENSE.txt)）：采用中性纯净画布、动态强调色引擎（默认 BoardUI 蓝，可在设置页一键切换为经典 **FA 琥珀金** 或任意预设 / 自定义 `#rrggbb`）、左悬浮可折叠导航栏 + 全局 `⌘K` 命令面板、`react-aria-components` 无障碍原语、`@remixicon/react` 线性图标与 `motion` 细腻微交互；同时**完整保留** FA Foundry 的财务专业护栏：离线字体（Noto Sans SC、IBM Plex Mono、Asap Sharp）、会计括号与等宽小数对齐、独立于警示砖红的负数暗红、筛查灯、数字来源溯源与纸面打印规范。

样式来源为 [boardui-theme](app/src/styles/boardui-theme.css)、[boardui-typography](app/src/styles/boardui-typography.css)、[boardui-motion](app/src/styles/boardui-motion.css)、[tokens](app/src/styles/tokens.css)、[base](app/src/styles/base.css)、[公共控件](app/src/components/components.css)、[工作区](app/src/components/Workspace.tsx)和[成果样式](app/src/views/analysis.css)；产品事实见 [PRODUCT.md](PRODUCT.md)。

**Key Characteristics:**

- FA 图形与 Asap Sharp 品牌字；离线 Noto Sans SC 中文工作界面；离线 IBM Plex Mono 财务数字。
- BoardUI 中性层级表面（浅色 `#ffffff`/`#f7f7f7`/`#ebebeb`，深色 `#121212`/`#171717`/`#262626`）+ 动态 OKLCH 强调色引擎（`blue` 默认、`fa-gold` 经典预设、其余色系及自定义 Hex，持久化至 `preferences.json` 并同步工作区原生对话栏）。
- 悬浮可折叠左侧导航栏（`244px ↔ 60px`，`--fnd-radius-card` 24px 圆角与 `shadow-sidebar`）+ 全局 `⌘K` 命令面板（`FoundryCommandPalette`）；持续对话与六步成果并排，窄窗下自动收窄侧栏优先让出工作区空间。
- 全量清除 `radix-ui`、`lucide-react`、`cmdk`、`react-day-picker` 历史依赖，原语层全部建立在 BoardUI + React Aria + Remix Icons + `@internationalized/date` 之上。
- 按真实参数、来源、版本和状态呈现结果与文稿，导出 Word / PDF / HTML / 一页纸保持既定纸面规范不变。

## BoardUI 体系重构与动效约定（2026-12-26）

- **令牌与动态强调色引擎**：[boardui-theme.css](app/src/styles/boardui-theme.css) 提供 BoardUI 中性面与语义令牌，[accent.ts](app/src/components/boardui/theme/accent.ts) 在运行时生成完整 OKLCH 强调色阶（50–950）与对比安全文字色（浅色 `accent-text` 与深色 `accent-300`），通过 [theme-bridge.tsx](app/src/components/boardui/theme/theme-bridge.tsx) 注入 `document.documentElement[data-accent]`，并同步映射到 `--fnd-accent` / `--fnd-selected` / `--fnd-focus`。默认 `blue`，设置页「显示 → 主题强调色」提供 `BoardUI 蓝`、`FA 琥珀金`（`fa-gold`）、靛蓝、青绿、紫、玫瑰与自定义 `#rrggbb` 输入。
- **应用壳与全局命令面板**：顶部主导航条替换为左侧悬浮导航栏 [FoundrySidebar.tsx](app/src/components/FoundrySidebar.tsx)（展开 244px、折叠 60px，内置顶部 `⌘K` 快速入口、总览 / 工作区 / 成果库主导航、底部指南 / 主题切换 / 设置）；工作区在窗口宽度 `< 1600px` 时自动折叠为 60px 图标条，确保 `1080×720` 与 `1440×900` 下双栏对话与成果区空间充裕。按下 `⌘K` / `Ctrl+K` 呼出 [FoundryCommandPalette.tsx](app/src/components/FoundryCommandPalette.tsx)（支持搜索页面、最近任务、当前任务六步、新建任务与快速切换 `BoardUI 蓝` / `FA 琥珀金`），打开任何弹层或命令面板时均经 `useNativeCover` 临时收起 Electron 原生对话视图，避免原生 WebContentsView 遮挡浮层。
- **动效与主题切换**：外观开关 [ThemeSwitch.tsx](app/src/components/ThemeSwitch.tsx) 支持基于点击坐标的圆形扩散 View Transition（`applyAppearanceWithTransition`，不支持或开启减少动态效果时瞬切）；按钮采用 BoardUI `button-press-motion`（`scale(0.985)` 微按压），浮层与命令面板采用 150ms `scale(0.95) + blur(2px)` 柔焦淡入；工作台启动等待升级为 BoardUI `AgentThinking`（`variant="infinity"`，`tone="accent"`），继续支持 `prefers-reduced-motion` 静帧降级。
- **右侧原生对话栏**与财务工作台共用 BoardUI 令牌和强调色。工作区内两栏独立滚动，打开命令面板期间保持消息流和输入草稿。只有 Formulator 仍需原生视图遮罩。
- **五档圆角体系**：`--fnd-radius-mark`（8px）、`--fnd-radius-control`（10px）、`--fnd-radius-container`（16px）、`--fnd-radius-card`（24px，用于悬浮侧栏、总览驾驶舱主卡、初次使用入口卡、汇报大卡）、`--fnd-radius-pill`（9999px），全部页面 CSS 继续受 `tokens.test.ts` 的令牌圆角、九档字号与 4px 间距网格自动化检查约束。

## 中文排版、信息架构与 BoardUI 组件深化（2026-12-29）

- **Cuvii 中文排版与节奏**：全局正文启用 `text-autospace: normal`（`code`/`pre`/`kbd`/`.fnd-figure` 例外），标题启用 `text-wrap: balance`，长段启用 `text-wrap: pretty`；移除中文 H1 负字距，按 `ic` 单位约束说明与文稿正文行宽（`36ic–42ic`，表格和图表仍享 `56rem` 宽栏）；离线字体全部切换为 `font-display: block` 消除冷启动闪烁，为 `FND Figures` 增加 `size-adjust: 95%`，并通过 `.fnd-figure { white-space: nowrap; word-spacing: -0.38em; }` 把数字与中文单位间距收至 `0.22em`（W3C 四分空以内）。浅色画布回落至 `#f7f7f7` 恢复卡片层差，深色主文字柔化至 `#efefef` 减轻光晕；文稿各级标题行高收紧至 `28/36`、`22/30`、`18/26`、`16/24`（与 `format.ts` 同步）。
- **工作区空间与信息架构**：任务侧栏默认常驻门槛提升至 `≥ 1680px`（`1440×900` 变为浮层抽屉），对话栏默认宽 `380px`（范围 `360–640px`），在 `1440×900` 双栏下把成果区可用宽度扩大至约 `905px`；`StepNav` 粘性吸顶并在常规分栏下完整保留六步中文名；`本月三句话` 从任务页常驻顶栏收进步骤条工具区的「本月摘要」浮层（总览页保持直出）；第 5 步「经营分析」拆为「回款健康 / 收费明细 / 合同到收款」三段子导航，合同到收款结果置顶。总览页统一全局当前任务、右上角新增「新建任务」下拉入口、主卡新增「继续处理」主按钮、侧栏总览按钮以 `aria-hidden` `StatusDot` 提示待办数；设置页把「使用者」提至首位，把「显示旧版工具与数据台」收入「高级与排查」。
- **零新增依赖激活既有 BoardUI 组件**：月结可用结论接入 `<Meter variant="dashes" />` 与「下一步」直达按钮，勾稽差异列表与合同到收款表格接入 `<SegmentedControl>` 筛选，收费明细下钻路径切换为 `<Breadcrumb>`（`aria-current="location"`），合同到收款项目详情与数字深层追溯接入右侧滑入 `<Drawer placement="end" />`，看板工具栏确立单一主按钮并给排名/瀑布图卡提供「图 / 表」切换，文稿保存与「发布前检查」跳转固定在粘性工具栏，对话卡片跳转增加 `.fnd-arrival` 到达高亮。

## Colors

**冷画布与卡片（2026-10-10）。** 中性色带一点午夜蓝：正文 `fnd-ink` #1c2232、次要文字 `fnd-muted` #5b6176、细线 `fnd-line` 是午夜蓝 12% 透明；金色、砖红、负数暗红和筛查灯不变。浅色模式补上和深色一样的两级：画布 `fnd-bg` #f5f6f8 是总览、成果库、指南的页底和对话栏的底，卡片、面板、输入框、弹层和顶栏用白色 `fnd-surface`；工作区的成果区也落在画布上，里面的 KPI 卡、月结步骤卡、输入框和收费明细卡是白卡。`fnd-surface-strong` #edeff3 比画布深一档，给任务栏、悬停和加载占位；`fnd-selection-surface` #eef0f4 上的金色字是 4.54:1，压在下限上，改这两个 token 前先跑 tokens.test.ts。深色由浅色推出：画布 #0f1117、卡片 #1a1d26、选择底 #262a35，同样带一点蓝。对话栏（`electron/harness/skin.ts`）的配色跟着这些 token 走，测试逐项核对。参考是 Fold 风格的 DESIGN.md，只借了冷灰、画布和卡片的一级明暗差和带色调的阴影；它的电光蓝链接（白底 2.90:1）、亮黄高亮、胶囊按钮和海报大标题都不用。

主操作使用 `fnd-accent/on-accent` 的中性反差。标题栏品牌字「FA Foundry」用 `fnd-selected` 金色。标题栏是左中右三栏网格，两侧等宽，「总览 / 工作区 / 成果库」始终在窗口正中，页签上不加计数（当前任务等你处理的件数写在总览主卡「等你处理」标题后面）；右侧依次是「使用指南」、外观切换和「设置」齿轮（和「使用指南」等高的圆形细边胶囊，只有图标，设置页打开时图标变金）；缩放后空间不够时先把品牌字收成只给读屏，再把「使用指南」收成图标。标题栏页签不用胶囊底，16px、字重 600，文字前一个 16px 线性图标（总览 `LayoutDashboard`、工作区 `BriefcaseBusiness`、成果库 `Library`，窗口窄于 860px 时先收起图标），和标题栏等高，平时用正文色（2026-10-11 起，原为次要文字色），悬停时文字变金、2px 金色下划线从中间展开，移开收回；当前页签用金色文字加贴着标题栏底边的 2px 金色下划线，当前位置因此不只靠颜色区分。这条线整栏只有一条（`.fnd-head__indicator`），和页面页签一样用 CSS 锚点定位贴在当前页签下，换页时用 `fnd-transition` 滑过去，下面一层很淡的金色柔光（`--fnd-glow-selected`，借 cult-ui halo-tabs 的发光下划线，颜色换成金色），停下后不再重绘；不支持锚点定位时当前页签自己画线；按下不变底色；键盘聚焦保留所在状态，另加 1px `fnd-focus` 焦点框，不改文字颜色。这几条只写在 `.fnd-head` 里，其他页面复用 `.fnd-head__tab` 的返回按钮和 Formulator 按钮保持中性。`fnd-selected` 作文字时，浅色在标题栏白底上 5.18:1、在选择底色 #efefed 上 4.50:1，正好压在下限，改这两个 token 前先跑 tokens.test.ts；深色分别为 9.55:1 和 8.43:1。品牌字和页签都保持静态，2026-09-27 试做的两个动效按门槛撤回。metal-fx 的 MetalText 材质固定为 chromatic，浅色下品牌字读成灰色，对比度最低 4.33:1；liquid-gooey 的滑动指示器每次切换后约 40 秒持续重绘，空闲时渲染进程和 GPU 占用都上升。页面里的页签（任务工作区、文稿复核结果、结果期间、文稿模式）都用 `components/ui/tabs.tsx` 的下划线样式：文字一排，当前页签正文色、字重 600，下面一条 2px 金色线。这条线是每组一个元素，相当于 Base UI 的 `Tabs.Indicator`，用 CSS 锚点定位贴在当前页签下，带和标题栏同一层金色柔光，切换时用 `fnd-duration/easing` 滑过去并随宽窄变化，停下后不再重绘；不支持锚点定位时由当前页签自己画线。`fnd-line-hover` 用于中性悬停边界，`fnd-focus` 仅用于焦点框，`fnd-selection-surface` 用于任务及布局选择底色，也是折叠摘要等文字行的中性悬停底。界面控件和折叠摘要只用中性色、金色（位置、选择、焦点）和砖红（警示）；蓝色只留给 external 历史标记，图表系列色另行规定；四个段色只给工作区分区标题图标（见「分区标题图标」）；总览采用中性分区图标，步骤图标沿用业务状态色。背景、容器、次要层、正文、次要文字和分隔线分别对应 `bg/surface/surface-strong/ink/muted/line`。

警告、错误、不可逆删除和输入错误使用砖红警示色 `fnd-warning`，文字用主色，边用 `fnd-warning-line`，浅底用 `fnd-warning-fill`。浅色主色 #a3372b 在白底上 6.69:1，深色主色 #eb9a8c 在 #1f1f1f 上 7.48:1。三件一起换，警示文字旁边不留金色边或金色浅底。

前置 YAML 的 `-dark` 项是同名 CSS token 的深色覆盖值。壳默认跟随系统主题，顶栏右侧的外观开关可以固定为浅色或深色：主进程把选择写进应用自己的目录并设为 `nativeTheme.themeSource`，壳、原生对话和 Formulator 读到的 `prefers-color-scheme` 一起变，不另打 `data-theme`；启动时先读选择再开窗口。开关在「使用指南」左侧，三个 14px 线性图标（跟随系统、浅色、深色）放在与「使用指南」等高的细边胶囊里，是一个 radiogroup，只有一个 Tab 停点，方向键移动并选择；选中项用可点 chip 的选中样式（选择底色加 `fnd-ink` 边）的圆环标出，不用金色，圆环随 `fnd-transition` 滑到新位置，减少动态效果时直接跳。改写自 chanhdai.com 的 theme-switcher（MIT，见[许可](app/src/components/chanhdai.LICENSE.txt)）。表格预览和原生对话随工作台同步切换外观。导出 HTML 跟随读者的浏览器，打印预览固定白底 A4。

**The Location Rule.** 金色只服务于品牌、当前位置、选择、焦点和原有的历史标记（稿外追问 chip）；警告、错误、不可逆删除和输入错误一律用警示色，不用金色。标题栏按钮平时保持中性，只在当前页签、悬停和聚焦时出现金色。主操作使用既有中性反差，数值与业务状态保留文字。

## Typography

Noto Sans SC 用于中文正文、标题、输入和控件，完整 WOFF2 随壳和原生客户端离线打包，真实变量字重 100–900，关闭合成字重；不依赖 localhost 或远程字体。Asap Sharp 仅用于品牌字。见[字体来源与许可](app/src/assets/fonts/noto-sans-sc/README.md)。

财务数字用 IBM Plex Mono（IBM 官方 npm 包 @ibm/plex-mono 2.5.0 的 WOFF2 原文件，OFL，不转换、不裁字、不改名），只打包 Regular、SemiBold、Bold 三个字重，随包离线，不在线加载。等宽字体里数字、千分位逗号、小数点、负号、括号、百分号和空格同宽，数字列在末位对齐。`--fnd-font-figure` 用于整格数字：表格数字格（`.analysis-number`、`.fnd-num`、`.fnd-figure`）、KPI 数值与明细、报告复核的数字、金额输入；万元、个百分点这类中文单位回落到 Noto Sans SC。`--fnd-font-prose` 用于结果区句子：结论、KPI 卡的说明行、勾稽结果、报告复核说明和计算历史。它只让 0–9 和 % 走 Plex Mono，文字、逗号、小数点仍用 Noto，不拆文本。标题栏、按钮、菜单、表单标签不换。负数色 `fnd-negative` 是柔和暗红（浅色 #94463d，白底 6.56:1；深色 #d9a097，#1f1f1f 上 7.40:1），饱和度低于警示砖红，只给负数，和警告、错误分开；负号或括号始终保留，颜色不单独表意。见[数字字体来源与许可](app/src/assets/fonts/ibm-plex-mono/README.md)。

任务标题 20px，窄窗为 18px；结果页结论优先，首句脚本结论 22px/32px、其余 18px/28px，结果区不画可见标题：顶栏已完整显示任务名，结果的 h3 用任务名（为空时用版本问题）并只留给读屏。有脚本结论时 22px 结论直接领起，没有时日期和四项状态领起。分析版本的问题是助手写的版本说明，放在「技术信息」的「版本问题」一行，版本选择器、比较下拉和计算历史里仍用它区分版本。文稿标题 28px/40px（字重 700）、章 22px/32px（700）、节 18px/28px、小节 16px/26px（700），编辑器、阅读视图与导出 HTML 共用 `--fnd-doc-*` token（h4 至 h6 同用小节字号），由 `document-headings.test.ts` 保持一致。壳与原生对话共用 14px/22px 控件字号，标签 13px、元信息 12px；文稿正文、原生消息和输入共用 16px/28px。应用内阅读与编辑共用一列居中、最大 56rem（896px）的正文；目录由文稿工具栏的「目录」打开，居中的正文列左侧留得下 200px 目录列和 32px 间距时放在正文列外侧，否则以浮层抽屉打开；开合时工具栏和正文都不移动，抽屉在焦点移出、点外面或按 Escape 时关闭，焦点回到「目录」；阅读视图里目录标出正在读的那一节（最后一个越过滚动区顶部下方 96px 的标题，滚到底时为最后一节）：正文色加选择底色，`aria-current="location"`。目录收起、且正文列左侧放得下目录列时，那里显示一列短横线小地图，每个标题一条（章 24px、节 16px 并缩进），当前一节为金色，随正文滚动保持在视野里；鼠标移上去在原处弹出完整目录卡片（Radix HoverCard），点标题跳过去并收起。小地图只服务鼠标，对读屏隐藏且不占 Tab 停点，键盘和读屏走「目录」；窄窗、编辑模式和目录打开时不显示。改写自 chanhdai.com 的 toc-minimap（MIT，见[许可](app/src/components/chanhdai.LICENSE.txt)），去掉了悬停音效。导出 HTML 正文最大 42em。段后 18px、章前 32px；Markdown 的最浅标题深度映射到正文一级章节，保留相对层级。代码使用 `ui-monospace`。全局启用 `tabular-nums`，结果数值列按真实列类型右对齐；文稿表格按单元格内容判断，数字格（含带单位的数）右对齐且不换行，文字格左对齐，以数字为主的列表头和列里的「—」「不适用」等说明格随列右对齐，文字格和数字列表头至少 4em、首列不在字间断开，首列和不带单位的年份不按数字排，放不下时表格横向滚动，阅读视图与导出 HTML 共用同一份 num/text 标记。

**字号与字重（2026-10-10）。** 字号只有九档，全部走 token：12 `label`、13 `small`、14 `body`、16 `h3`/`reading`、18 `lead`、20 `title`、22 `conclusion`、24 `h2`、28 `display`，最小 12px，原来的 11px（顶栏计数、图表刻度、注号）、15px、17px 已归档；品牌字「FA Foundry」的 22px 和行内代码的相对字号例外。字重只用 400/500/600/700，文稿标题和章标题由 750/720 改为 700，导出 HTML 同步。中文不压字距，Fold 的负字距和大写标签都不用。

**The Real Weight Rule.** 中文强调使用已打包的真实字重；数据保留原有精度、零和缺值，不借排版制造业务含义。负数在结果表和 KPI 卡上写成会计括号，只改写法、不改数值，保存、导出、文稿和交给助手的文字仍用负号。

## Layout

**4px 网格（2026-10-10）。** gap 和 padding 只用 4 的倍数，2px、6px 只用于图标和文字之间；两个量出来的例外：折叠摘要上下 5px（22px 行高凑成 32px 紧凑行），嵌套折叠的竖线后 11px（加 1px 线正好 12px）。原来的 3/5/7/9/10/14/18/22/28px 已逐处归位（gap 向下、padding 向上取整），节奏保持紧凑，分区间距仍是 32px。tokens.test 会检查。

工作区铺满窗口，不受普通页面 1200px 上限约束；应用顶栏 56px，任务栏最小 64px。当前桌面最小窗口宽度为 1080px。初次挂载在 ≥1360px 默认显示 256px 任务栏；1101–1359px 默认收起，打开时为 288px 模态抽屉；≤1100px 将默认并排状态显示为成果专注，并保留对话/成果切换。

进入窄布局收起任务栏，放大后保留收起状态，不承诺 1440px 自动展开。专注选择按任务保留。对话默认 420px，可调 400–640px；7px 分隔条支持拖动、左右键每次 20px、Home/End 到边界，双击恢复默认值。

对话与成果独立滚动，成果区 scrollTop 按任务保留；资料、结果、文稿复用该成果滚动容器，不承诺按三个页签分别恢复滚动。成果留白为顶部 24px、左右 24px、底部 32px，窄窗左右保留 20px；原生对话采用相同字号与边缘留白。侧栏以标题、状态分段、搜索、两行任务项和固定底部入口组织，任务名称 14px、期间 12px；「进行中 / 已归档 / 回收站」分段按常规控件做，36px 高、14px 字。依据抽屉最大 340px，结果容器 ≤620px 时局部覆盖；比较为两列，≤680px 逻辑视口回退单列。这些 CSS 回退不构成移动端交付承诺。

## Elevation & Depth

**阴影阶梯（2026-10-23）。** 三档阴影仍保留给需要浮起的内容：`fnd-shadow-sm` 给对话输入框、收费明细的输入，以及成果库的表格和右侧面板；`fnd-shadow-md` 给下拉、弹层和工具菜单（`fnd-shadow-menu` 指向它）；`fnd-shadow-lg` 给确认对话框、导入预览和打印预览的纸面。总览、设置行组和数据卡（KPI、月结步骤、收费明细汇总、看板）只用 1px 细线、6px 圆角和表面底色，不加静态阴影；普通面板与可点击卡片也使用 6px 圆角。浮层、控件圆角继续按各自 token。页面里不再写 `rgba(0,0,0,…)` 这样的字面量，背景不用渐变。shadcn 的 `shadow-xs` 设为无，输入框和描边按钮只靠细线。

工作区使用底色、细边框和留白；结果、计算定义以平面行与下边线分隔。帮助面板用 `fnd-shadow-guide` 柔和阴影，底色是画布，不推广到数据卡片。任务抽屉、壳弹层、成果专注、新任务及分隔条拖动期间实际隐藏原生层；结束后恢复会话，零尺寸不能替代可见性控制。原生工具详情在对话内占满整栏。

通用壳控件过渡为 `180ms ease`，时长与缓动独立为 `fnd-duration/easing`，`prefers-reduced-motion` 将时长归零；不据此承诺第三方原生客户端全部动画均已覆盖。

**等待动效。** 等待提示统一用 `WaitLoop`（[组件](app/src/components/WaitLoop.tsx)）：16px 线条环在圆和无穷符号之间 3 秒循环变形，描边 1.5、颜色随旁边文字，启动页连接时 20px。等待超过 2 秒才出现，状态由旁边的中文文字承担，图形不进入无障碍名称；只在等待期间挂载，结束即卸载，不常驻；系统开「减少动态效果」时停在静止的无穷符号。形状改写自 chanhdai.com 的 mobius-loop-icon（MIT，见 [许可](app/src/components/chanhdai.LICENSE.txt)），用 CSS 路径动画实现，不引入动画库。按钮自身的忙碌态和原生对话里的思考提示不用它。

**滚动渐隐。** 会被截断的滚动区用 `.fnd-scroll-fade`（components.css）：没滚到底时下沿 24px 渐隐，滚动后上沿也渐隐，滚到头或尾时那一侧消失；由滚动时间轴驱动，没有脚本和计时，不受减少动态效果影响；内容放得下或浏览器不支持时不渐隐。遮罩会连元素自己的边框、底色和阴影一起淡掉，所以只加在没有边框、底色、阴影的内层滚动区上，外框另留一层。现用在可搜索下拉和多选的选项列表、文稿目录抽屉、顶栏技术信息浮层、计算依据面板正文和计算定义原文。数字表格的横向滚动不加，边缘列的金额变淡会被误读；原生 `<select>` 加不了。改写自 chanhdai.com 的 scroll-fade-effect（MIT，同一许可文件）。sidecar 色阶为面板插值预览，非产品 token；组件片段仅展示现有外观与 CSS 状态。

## Shapes

**四档圆角（2026-10-10）。** 圆角只有四个 token：`mark` 6px 给小图标按钮、折叠摘要、菜单项、行内代码和嵌在卡片里的小视窗；`control` 8px 给按钮、输入、选择框、页签和任务行；`container` 12px 给卡片、面板、菜单、弹层、对话框、文稿编辑区和各种预览框；`pill` 9999px 给 chip、徽标、计数和状态小标签。原来的 `menu`（10px）、`menu-item`（7px）、`chip`（30px）和 `composer` 已并入，页面里不再写像素圆角，只有 1–2px 的刻度、滑块把手和复选框（shadcn 原样 4px）例外，tokens.test 会检查。资料页不再有文件卡。内容以细分隔线组织，避免把每个标题和操作组包成卡片。KPI 卡、月结步骤卡这类并排汇总卡用 `card-compact`。沿用线性 SVG 控件，装饰图标不进入无障碍名称。

## Components

**按钮与字段。** 主操作实心，次操作细描边；常规按钮、输入和选择框高 36px（紧凑图标动作 32px），长示例允许换行增高。一个表单或一排操作只有一个主操作，放在右下，宽度跟文字走，不做通栏。次操作/输入悬停为中性边界，主按钮没有额外悬停变色，按下时略降透明度或使用选择底色。字段组合为标签、控件、帮助或错误；`aria-invalid` 与警告边使用 `fnd-warning-line`，错误文字使用 `fnd-warning`。通用焦点外框 1px、偏移 -1px，与原边界重叠成单一指示；聚焦、错误或禁用的字段不叠加普通悬停边色。原生选择框与财务输入沿用同一字段状态。主按钮文字使用 `on-accent`，暗色下不得继承 ink。禁用使用真实 disabled 与既有透明度。会一直挡住操作的原因在按钮下方用一行 13px muted 文字写明，并用 aria-describedby 关联，几个按钮原因相同时合成一行；读取或保存中这类短暂禁用不写原因。例外是以损益表为主的任务里只缺预算资料时，「计算预算差异」的原因只给读屏（sr-only），不在主操作下常挂一行。工具菜单、选择弹出层和导出菜单共用 `fnd-shadow-menu`；工具菜单每一项左侧都有 15px 线性图标，文字左缘对齐；抽屉遮罩使用 `fnd-overlay`。成果页签为下划线式 tab，未选中悬停变为正文色。参数显示真实业务名称、类型、单位和约束，未标注语义的旧参数按原名留在高级区。不可逆删除使用次操作的 destructive 变体（`fnd-warning` 砖红文字与 `fnd-warning-line` 边，悬停为 `fnd-warning-fill`），菜单项用同名变体。能恢复的移除，例如移入回收站和删除分析要求，按普通次操作或普通菜单项处理，不用砖红。错误提示旁的修复动作沿用警示色。薄控件（按钮、简单输入、成果页签、菜单）来自 shadcn 原语，视觉仍只读 `--fnd-*` token。可点 chip 只有一种，即描边按钮的 chip 尺寸，28px 高、12px 字、chip 圆角、细描边；按下或选中时用选择底色加 `fnd-ink` 边，悬停时保持不变，不用主色实心，也不用金色；焦点框离边 1px，选中的 ink 边仍看得见。期间快捷项、资料里读到的候选值、结果页期间页签和成果库的导出格式按钮都用它。28px 是 chip 的单独规格，不按常规控件 36px 判违规。列表行的详情（资料页每份文件的表结构、公式体检、内容预览）用带 aria-expanded 与 aria-controls 的按钮在该行下方原位展开，不用 details；按钮用常规 36px 尺寸，可见文字以动词开头，可访问名称以可见文字开头并带对象名，按钮右侧 14px 向下 chevron 展开时转 180°。收起只是隐藏，明细留在页面里，没提交的改动不丢；在明细里按 Escape 收起并把焦点还给按钮；确认或追认之后焦点回到该行文件名。行内表结构卡的文件名标题只给读屏。原本可见的信息不挪进 title；需要补充说明时保持可见，或同时提供 sr-only 文字。

**折叠段落。** `app/src` 的 React 视图里原位展开的折叠段落都是原生 `details`，摘要统一用 `DisclosureSummary`（[组件](app/src/components/Disclosure.tsx)）。摘要为正文色 14px/22px 常规字重，左侧 16px Lucide `ChevronRight`，描边 1.5，随文字色，不进入无障碍名称，展开时旋转 90°，过渡用 `fnd-duration/easing`。悬停为 `fnd-selection-surface` 中性底，键盘焦点沿用 base 的 1px `fnd-focus` 框。chevron 挂在左侧留白里（图标盒在内容左缘外 4–20px），摘要文字、展开的内容和周围的分区标题都从同一条左边线开始，悬停底伸进左侧 24px 留白；结果区左边留白 44px（窄窗 36px），放得下箭头和分区标题图标块，右边 32px（窄窗 24px）。任务条里的「技术信息」是一排控件中的一个，箭头留在行内不外挂。左侧留白不足 24px 的地方，箭头留在框内：带框卡片（本月三句话、表结构建议、月结步骤卡、事实卡、文稿工具浮层等）在容器上加 `fnd-fold-inset` 类，表格单元格不用加。只画一条左竖线的块（结果顶上的脚本结论）把左内边距留足 24px，箭头落在竖线和文字之间，不加类。框内的摘要文字和展开内容都从 24px 处开始，对齐在同一条左边线上；二级箭头落在一级文字下方，竖线仍在箭头正下方。`tools/verify_ui_workspace.cjs` 每次截图都量一遍箭头，越过所在卡片或单元格左边框的会报错，新卡片忘了加类会在这里被查出来。技术信息、诊断、脚本输出、中间步骤和图表原始数据这类辅助折叠用 `tone="quiet"`，12px/18px、`fnd-muted`，图标 14px。标签文字直接作为 `summary` 的文本；需要标题层级或说明行时可以放块级标题或说明 span。警告这类语义图标可以和 chevron 并存，装饰图标不放。展开收起借 shadcn Accordion 的高度动画：仍是原生 details（页内查找能自动展开），内容经 `::details-content` 用 `fnd-duration/easing` 伸缩，减少动态效果时直接跳。展开内容统一距摘要 8px、段间 12px。并排的同级折叠像 Accordion 一样用 1px `fnd-line` 细线隔开。折叠里套折叠时，每一级都缩进 24px，箭头挂在这 24px 里、落在上一级文字的起点下方，文字和内容从缩进处开始；二级起的展开内容左侧有一条 1px `fnd-line` 竖线，竖线在箭头正下方。最多三级，再深的改成平铺。页面样式只给折叠调间距，不改摘要的颜色、字号、字重、标记和焦点，也不用文字三角、原生三角或右侧 chevron。行内展开（按钮带 `aria-expanded` 在行下展开，如资料列表每行的表结构、公式体检和查看内容）和 Popover 各按自己的规则，不在此列。原生对话标题区的「对话工具」打开浮层，保留向下 chevron，用正文色和原生中性悬停底。另有三处摘要不经过这个组件：导出 HTML 里图表的「查看图表数据与说明」（`app/electron/reports/format.ts` 生成，应用内阅读视图由 report.css 的一条限定规则画成同样的 quiet 行）、原生对话里的工具调用折叠（`foundry/resources/dsh-plugin/client.js`）和 Excel 加载项 taskpane。

**设置与技术信息（2026-10-11）。** 「设置」是独立一页（`views/Settings.tsx`），从顶栏齿轮或 ⌘/Ctrl + , 进入，选择写在应用自己目录的 `preferences.json`（`electron/preferences.ts`），只在这台电脑上生效。页面一列最宽 760px，按「通用 / 显示 / 助手 / 数据与存储 / 关于」分组，每组一张白卡，卡里每行左边是名称（14px 600）和一句说明（13px `fnd-muted`），右边是控件；620px 以下控件换到说明下方。外观在这里也有一个同样的开关，和顶栏的联动。模型和密钥不搬过来，仍在对话窗格自己的齿轮里，这里只说明位置。界面上的信息分三档：结论、数字、状态和等你做的事一直显示；依据、来源、口径和明细点开才显示；编号、摘要（哈希）、脚本、SQL、JSON、原始结果、引擎诊断和中间步骤默认不显示，「显示技术信息」打开后才出现，和以前完全一样。挡在开关后面的统一走 `TechnicalInfo` 和 `Technical`（`components/Preferences.tsx`），新加的技术内容也要包进去；数据照存，助手照常通过自己的工具读。开关关着时，计算出错的提示旁有「复制诊断信息」，把编号和诊断复制成几行文字。没有设置通道的旧版和单独渲染的组件（测试、设计系统页）按「显示」处理。示例任务的说明条第一次显示全文，点「知道了」后同类示例都收成一个「示例」标签加操作按钮，点标签再展开；说明条在讲出错或重建时不收。

**分区标题图标与左边线（2026-10-11）。** 任务页各步的分区标题（任务资料、工作簿总览、更多操作、分析范围、勾稽控制、自己动手算、回款与现金、收费明细与收缴率、看板、发布前检查）前面一个 `SectionIcon`（[组件](app/src/components/SectionIcon.tsx)）：28px 的 mark 圆角方块，底色是所属段色的 12%，里面 18px、描边 1.75 的 Lucide 线性图标用段色本色。段色四个，按六步分组：月结 `--fnd-seg-close` 石板灰蓝、财务分析 `--fnd-seg-finance` 靛蓝、经营分析 `--fnd-seg-operations` 青绿、汇报 `--fnd-seg-report` 紫灰，浅深两套在底色和卡片上都过 4.5:1（tokens.test 核对），和金色、砖红、筛查灯、external 蓝都不重。段色只标「这是哪一段的东西」，不表示状态，不用在按钮、折叠、页签和数字上。图标块挂在结果区的左侧留白里，离文字 8px、离栏边 8px，和折叠箭头同一个思路：标题文字、说明、表格和折叠摘要都从同一条左边线开始，层级靠字号、字重和间距区分，不靠缩进；窄窗图标块缩到 24px；放在带框卡片（`fnd-fold-inset`）里或结果区以外时图标块排在文字前面。说明文字（`analysis-note`）一行最多约 52 个字，宽栏里也不拉成一整条。

**六步（2026-10-11）。** 任务页右边原来的五个页签（资料、分析结果、看板、文稿、月结）换成六步一行（`views/analysis/StepNav.tsx`、`steps.ts`）：「月结」一个灰字后面是 1 资料 · 2 范围 · 3 勾稽，再用细竖线隔开 4 财务分析、5 经营分析、6 汇报。月结把数做对，财务分析解释数，经营分析看业务上的事，汇报是给老板的东西。顺序只是建议，哪一步都能随时打开，期间门槛照旧在步骤里面。每步前面一个 14px 线性图标表示状态，和总览、月结页同一套：已完成 `CircleCheck`（`--fnd-level-ok`）、请留意 `CircleAlert`（`--fnd-level-watch`）、待处理 `CircleSlash`（`--fnd-warning`）、未开始 `CircleDashed`（muted）；状态同时写进可访问名称和悬停提示（「3 勾稽，待处理」），不只靠颜色。状态不靠手点：前三步读总览为这个任务算好的月结块（来源、结构、范围、控制、异常），财务分析、经营分析看有没有业务结果，汇报看看板和文稿，不多起一次进程。成果列窄（对话开着）到 680px 以下时，除当前这一步外只剩序号，名字留给读屏和悬停。「汇报」下面再一行下划线页签：看板、文稿、写回 Excel，看板和文稿带个数。分析范围从资料页搬到「范围」，收费明细搬到「经营分析」，写回 Excel 搬到「汇报」；方法库没有自己的一步，从左边「更多工具」打开，打开时六步都不选中。总览、指南、本月三句话和月结页里原来写的地方（datasets、controls、billing……）都经 `sectionOf` 换算到对应的一步。

**每一步的骨架（2026-10-11）。** 每一步同一个样子（`StepIntro`、`StepNext`）：最上面一行灰字写这一步做什么，右边状态词（同导航那套颜色）；中间是这一步要做的事；可选的放在折叠里；最下面细线之上一个「下一步：n 名称」次按钮，右对齐，汇报没有。勾稽、财务分析、经营分析、汇报可以标「本期不做」（资料和范围是其他步骤的底，不能标）：按任务存在设置文件的 `skipped_steps` 里（一个任务就是一期），导航上换成 `CircleMinus` 和「本期不做」，「下一步」跳过它，内容照样能看能用，「恢复这一步」取消；存不了设置的版本和已归档的任务不出这个按钮。勾稽不是「已完成」（没做完或标了本期不做）时，财务分析、经营分析、汇报顶上一条左边 2px 留意色细条「未经月结勾稽」，写明是哪种情况，让引用套表数字的结论可追溯；财务分析、经营分析在范围没确认时多一行「先确认范围」。范围只在第 2 步改，财务分析的「范围与计算」只读一行，旁边「到「范围」修改」。

**本月进度、指南与使用者（2026-10-11）。** 总览「其他进行中的任务」每个任务一行（原来的「本月进度」）：六个 16px 状态图标排成一排，月结三步之后每段前一条细竖线，和任务页的六步同一套图标、颜色和规则（`overviewStepStates`，读 `overview.py` 给每个任务算好的摘要 `work`，不为总览多开任务），标了本期不做的步用 `CircleMinus`，整排的可访问名称逐步写出「1 资料已完成，2 范围待处理……」。点一行把它换成上面的主卡（见「总览驾驶舱」）。「等你处理」每条后面一个细描边胶囊小标签（和其他 `fnd-overview__tag` 一样）写它属于哪一步，如「3 勾稽」。一步的状态是「待处理」有两个来源：这一步自己的东西（看板上钉住待认可的卡），或「等你处理」里有指向这一步的事（要重算的计算、收费明细的列、文稿），后者不管这一步以前做没做过。「开始」里除了新建任务和问一个新问题，还有「做一次经营分析」：建一个名为「经营分析」的任务，直接打开第 5 步。指南按六步重排：「六步」一章每步一篇，标题以「第 n 步「名称」」开头；跟着做的每一课和其他文章的「适用于」都写到步（「第 3 步 勾稽 · 勾稽控制」）；快速开始清单就是这个任务的六步，读法同上，没有手动勾选，未完成的一步有「去处理」，打开到对应的那一步。对话框「/」菜单的财务快捷项按四段分组：月结、财务分析、经营分析、汇报，段名就是菜单里的段标题，顺序和六步一致。设置页「使用者」一组：在这台电脑上记几个人，每人姓名、角色（经理 / 财务分析 / 复核人）和署名，选一个「当前使用者」；处置差异时的处置人和复核人自动填当前使用者的署名，仍可改；看板认可和导出一页纸的「导出人」记下这个署名（要换人就在设置里换当前使用者），没有选当前使用者时不署名；处置人和复核人按 `finance_controls.same_person` 的规则（去空格、不分大小写）判断是不是同一人，自己的署名不会被预填为复核人；页面写明切换使用者不要密码，这是署名，不是权限，角色只是说明，不限制能做什么。文稿导出暂不署名：导出件按内容寻址、带完整性回执，加名字会改变同一份内容的去重，留到下一期。

**总览驾驶舱（2026-10-23）。** 总览回答账做到哪了、数怎么样、下一步点哪里（[Overview.tsx](app/src/views/Overview.tsx)、[cockpit/](app/src/views/cockpit/)）。参考 Vercel Geist 的低层级表面与分隔方式：一个中性 1px 细框、6px 圆角的任务表面，取消金色大框、彩色卡顶和嵌套数字卡。一次只放大一个任务，默认最近动过的那个（`overview.py` 的 `active_at`），切换按钮放在任务头部下方，选择在本次打开期间保留。头部仅展示任务名、期间和状态，不再单设「继续」按钮；六步为连续网格，14px 状态图标、「n 名称」、状态词和两行说明，1080px 窄窗允许三行。说明仍由 [lines.ts](app/src/views/cockpit/lines.ts) 读取原有数据、steps.ts 决定状态；点击打开对应步骤。960px 以下三列、600px 以下两列为 CSS 回退，不构成移动端交付。其下关键数字与待办左右分区，≤1100px 上下排；关键数字用连续单元格和单次内分割线，认可在前、钉住在后，最多四项，沿用 `figureView`、来源弹层、过期状态与原始数值字符串，不跨任务相加；无卡时保留说明和「打开看板」。待办先显示三条，其余折叠。后面依次为平铺的「本月三句话」「还没试过」、其他任务与最近成果、开始新的。标题与操作用少量 14–16px 线性图标，不加图标底片；摘要和提示的折叠偏好保持。初次使用的三种入口改为细线分隔的连续行，保留全部操作。点来源、汇报模式等使用记录仍由 `useMarkTried` 保存。

**分区与标题层级（2026-10-08）。** 工作区各页只用三级：分区标题是 h3，16px、字重 600；小节标题是 h4，14px、字重 600（base.css 统一给出，页面不再各自改字号）；再往下是折叠行，14px 常规。说明一律写在标题下一行，13px `fnd-muted`，不放在标题右端；标题行右侧只放操作按钮。不用 h5 和 `legend` 充当标题，也不用 15px 这类字号表以外的大小。月结和结果页置顶的结论行另有规定，不算分区标题；月结页的「套表可用结论」「勾稽控制」和文稿页的「发布前检查」是分区标题，「差异与处置」「文稿质量检查」「外部报告数字」是小节标题。容器只有两种：平铺的分区（区与区之间一条细线）和带边框的汇总或警示（月结步骤卡、KPI 卡、警示条）。勾稽控制、两处取数对比、文稿质量检查和外部报告数字复核都平铺，不套盒子，也不用可点击卡片的悬停效果。折叠打开的内容不再重复折叠行的标题，例如「本次分析要求」展开后直接是说明行。菜单只放一类东西：任务名右侧的「…」叫「这个任务」，第一行灰字写任务名，下面只有对它的操作（改名、归档、恢复，分隔线下是移入回收站或永久删除）；去别处的入口（方法库、数据台、任务记录与旧版流程）在任务列表底部的「更多工具」里。文稿「导出」菜单先是「版本」单选组（管理版、审计版），分隔线下是「导出格式」。

**计算历史时间线。** 结果页「计算历史」按分析版本分组：组头是版本问题（正文色 14px，不是标题元素），下面每次计算一行，用 1px 竖线串起，每行一个 7px 圆点，正在看的那次圆点为金色、行底为选择底色。行首写「第 N 次计算」，下一行 12px 次要文字写用途、状态和时间，用细竖线隔开。只借 chanhdai.com work-experience 的时间线排法（MIT，见[许可](app/src/components/chanhdai.LICENSE.txt)），外层折叠仍用 `DisclosureSummary`，不加图标块、右侧箭头和标签。其他用 `.analysis-history-list` 的列表保持原样。

**数值滑块。** `ElasticSlider`（[组件](app/src/components/ElasticSlider.tsx)）只给有上下限、凭手感挑值的字段，且总放在原输入框下方，不单独出现：现用于相对重要性阈值（0–30%，步长 0.5%）和回款延迟天数（0–90 天）。轨道 36px 高、选择底的中性色，标签在轨道内左侧，数值用数字字体在右侧；刻度和把手在悬停、聚焦、拖动时出现，不画在文字上，把手经过文字时变淡；拖出两端轨道最多伸长 8px，松手回弹，减少动态效果时不伸长。超出滑块范围的值在输入框里照填，滑块停在那一端。以 Radix Slider 为底座，键盘与读屏照 slider 规则；改写自 chanhdai.com 的 elastic-slider（MIT）。金额、行号、编号、期间和需要留痕的数值不用滑块。

**成果库。** 页首是 20px 标题「成果库」和按任务名搜索。表格按任务分组，组标题行与结果表的分组标题同一规则，写任务名，有期间时用中文期间跟在后面，两者都只出现一次。组内每个文稿修订一行，列为来源文稿、状态、导出件、最近更新。导出件按管理版、审计版分排，每种格式一个 chip，点开交给默认程序；导出文件带复核标记时在格内可见地写出来。状态只写一次。旧流程版本各占一行，成因写在版本名后面。

**使用指南。** 指南在对话栏里单栏显示。目录是顶部按章节分组的原生下拉，搜索命中列在正文上方。正文占满栏宽，整栏只有正文一个滚动区。

**导航与焦点。** 顶层为工作区/成果库，方法库、数据台、历史任务从次级入口可达。资料/结果/文稿用带计数的 tablist，支持左右键、Home/End 与 roving tabindex。任务抽屉聚焦搜索、限制 Tab、使主工作区 inert；Escape 关闭并返回开关。图标动作有名称和状态，分隔条提供方向与数值。

**持续对话。** 任务切换和隐藏/显示保留会话与未发送草稿；完整问题按准确任务转交，实际接收成功才确认提交，受阻时保留问题并允许重试，同一动作不重复发送。400/460px 设置与工具详情已有验收；这不等于未来客户端版本无需适配。

**结果与依据。** 分析版本选择器在结果最上方，比较版本在它右侧并在下方展开；结果正是最新文稿引用的那次计算时，下方用一行 12px 辅助文字说明，不加边框。随后是日期和四项独立状态，状态在任何宽度下都在日期下方，再以 22px 脚本结论领起结果；结果标题只给读屏，不重复顶栏的任务名。KPI 卡预算、差异、达成率各占一行，标签在左、等宽数字在右；期间、单位、依据与「推断」等标记合成一行元信息，每段不拆开，只在「 · 」处换行；结果区不超过 900px 时两列。达成率字段是差异率时标签写差异率，缺值照常写“—”。业务结果的「整理成文稿」是主按钮，和「查看本次计算依据」紧跟 KPI 卡，没有 KPI 卡时跟在结果表之后；版本问题、原始字段和诊断放进同一个「技术信息」折叠，一个结果只有一个。结果页上的会计期间经 formatPeriod 写成「2026 年 1–8 月」，技术信息里的原始表和版本比较的对照表保留原值；两个期间写成文字后相同时（如 2026-08 与 2026-08:2026-08）也用原值区分。保存、导出、筛选和交给助手的文字用原值。结果页以外也一样：任务栏、任务列表与详情、资料页的范围与就绪表、表结构建议、工作簿浏览、财务背景、成果库和月结范围上的会计期间一律经 formatPeriod 显示，跨年写全，并排列出的几个期间写成文字后相同时同样退回原值；月结范围由服务端按键给出各项原值，界面只改写期间。写成文字的期间不在中间断行（.fnd-period），所在的一行只在「 · 」等分隔处换行。输入框、已选期间按钮、资料候选按钮、存储、导出、读屏名称和服务端写给助手的文字保留 2026-01:2026-08 原值；任务搜索和可搜索下拉两种写法都能找到，比较前去掉空格、把「–」当作「-」，所以「2026年8月」「1-8月」也能搜到。定义、历史及方法保存按需展开。失败明确说明当前保留的是历史成功结果。依据按本次运行绑定定位确切快照；非模态 dialog 打开聚焦关闭按钮，Escape 返回触发按钮。参数/假设优先用保存版本的元数据；比较并列保存运行及原行序，不推断主键或差额。

**结果表格。** 表格使用中性横线与 10px 以上单元格内边距。Python/shell 结果包含明确的 label/value/unit 字段，且其余列仅为 metric、wb、sheet、cell、note、check 等已知依据字段时，先显示项目、数值、单位，完整原始列通过“完整明细”展开；额外数值列或未知字段继续默认显示全表。不改变行序、缺值或财务专用展示；唯一例外是「其他结果」按组织分组，组按首次出现排序，组内保持原行序。表格具备与表格左缘对齐的 caption、列标题、可聚焦横向滚动区，放不下时在表下写「右侧还有列，可横向滚动查看」；每页最多 100 行，截断明确提示，缺值显示“—”。脚本长表每行都有 metric_label 时不显示指标键列，悬停指标名显示指标键；metric 与 metric_key 等键列取值不一致时键列照常显示；全表只有人民币时不显示币种列；两者都留在技术信息的原始表里。重名按字段判断，和后端 label_ambiguous 同一口径，共用样例在 app/tests/fixtures/label-collisions.json：范围是没有进入配对的长表行（能配对时是「其他结果」，不能配对时是主表全部行）；组织取 organization、region、区域 中第一个非 null 的值；期间取原始 period，没有时取「期间」，不格式化；标签取 trim 后的 metric_label 按表格显示的文本（估算行未自述估算时带「（估算）」，等于指标代码的换成中文名），再 trim 比较；指标键取 metric、metric_key、business_key、result_key、item、name、指标 中第一个非 null 的原值，不换成配对用的基础指标。同组织、同期间、同显示标签下指标键有两个以上就算重名。不显示键列时名字后补中文名或指标键；开发环境不论是否补键都在控制台报警，指标名写清对象仍由脚本负责。「其他结果」每个组织一个 tbody，组标题是 14px 正文色的 rowgroup 表头，规则只在 components.css 定义一次，翻页延续的组注「（续）」。单位列在单位种类为比率或百分数且有值时写「%」，数值文本不变。两个比率之差的行单位写「百分点」，结果区和文稿附表都显示「3.30 个百分点」，单位列写「个百分点」，不显示成百分数，也不参与实际与预算配对。同一组织、同一期间有两行共用一个指标名而指标键不同时，运行记录给出 label_ambiguous 提示，结果区照上面的规则补键。后端提示按运行固定的需求版本和行自身信号判断估算；读取时从任务最新需求版本合入的估算会让结果区给标签补「（估算）」，但不重算 label_ambiguous，这种情况下两边可能差一组。「其他结果」的 source 或「来源」列超过 24 个字时显示第一条和条数，点开列出全部引用；source_note、「口径与来源」是说明，照旧全文显示，业务结果主表的来源也照旧全文显示。分组用行里原样的组织值，只有 null 和空串算未声明组织。滚动提示在滚到最右端后隐藏。改版时原来可见的信息继续可见，或同时给 sr-only 文字。

**财务数字。** 结果表和 KPI 卡的数字都经 `app/src/lib/figures.ts` 和 `Figure` 组件（[组件](app/src/components/Figure.tsx)）显示：金额两位小数、千分位，比率两位小数加 %，比率之差写「个百分点」。不带单位字的负数写成会计括号 `(18,843.06)`、`(3.30%)`；带单位字的（`-0.65 个百分点`、`-1,234.00 万元`）保留负号，以免括号读成注释。所有负数用 `fnd-negative` 柔和暗红。同一列里有括号负数时，正数右侧让出一个数字宽（1ch），个位与括号内的个位对齐。数字列按内容判断：引擎列类型是数字，或这一列显示的每个值都是数字（差异率、脚本的「数值」），表头和数字格都右对齐，文字格左对齐。首格以「合计」「总计」开头的行 700 字重，上方一条 `fnd-line-hover` 细线；以「小计」开头的行 600；明细 400；表头 600。全表只有这三档。技术信息的原始表和其他原样表（决定 6B）里，按列名是金额或比率的值照业务表格式化；其余数字只加千分位，不舍掉小数位，并按本列最多的小数位补零对齐，最多补到 4 位；期间、编码、行号、单元格、版本和精确值列照原样显示。改过写法的格悬停显示原值。勾稽和控制的合计、差额只加千分位，保留全部小数位，避免 0.0004 的差额显示成 0.00；差异结论兜底句同样只加千分位。滚动预览的原值和新值、Excel 协作的绑定区域读取结果和写回预览（`Table exact`），是单元格里或要写进单元格的内容：用数字字体右对齐、负数着色，但不加千分位、不补零、不改括号。

**回款与现金的筛查灯。** collection_health 运行（`CollectionHealthView`）的红黄绿是筛查提示：红用 `fnd-warning`，黄用 `fnd-level-watch` 橙褐，绿用 `fnd-level-ok` 灰绿，无法判断用 `fnd-mark-absent`；风险雷达多一档橙，用 `fnd-warning-line`；每个灯带 Lucide 圆形图标和「红」「黄」「绿」字，颜色不单独表意。黄不用金色，金色只标读者所在的位置。敏感性矩阵里倒贴现金的格铺 `fnd-warning-fill`，0 到 3 个百分点的格铺 `fnd-level-watch-fill`，当前位置用 `fnd-selected` 描边。

**表结构待确认与脚本草稿（2026-10-11）。** 回款健康只认财务引擎的结果。第 5 步顶上，当前任务还有表结构等经理确认、又没有引擎算出的回款健康时，用和「未经月结勾稽」同样的 `analysis-step-flag` 写一行「表结构待确认」：要先确认几份资料、确认一次下月同形状自动采用，后面跟「去确认表结构」（打开资料页那份文件的表结构）和「让助手整理表结构提议」。助手在表结构待确认时用脚本出的回款健康（版本带 `topic: collection_health`）也放在第 5 步，上面一行「脚本草稿」写明没经过财务引擎、哪些东西只读引擎的结果，后面跟「确认表结构后用引擎重算」。两行都只填问题到对话框，不自动运行。

**文稿和导出里的数字。** 文稿的数字要过核对，所以作者写的负号、括号和小数位一律不改，只换字体、颜色和字重（决定 1A）。阅读视图、导出 HTML 和 PDF 里，`format.ts` 判定为数字的格（`td.num`）用 IBM Plex Mono 右对齐，负数格（以负号或括号开头）加 `neg` 着 `fnd-negative`，首格「合计」「总计」的行 700 字重加上方细线，「小计」600。正文和表格里的文字用 `--fnd-font-prose`，句中数字也走 Plex Mono（决定 4B）。编辑模式下右对齐的格用数字字体，负数颜色和合计字重只在阅读视图和导出里显示。导出 HTML 和 PDF 用 data URL 内嵌三个字重的 WOFF2，打印时负数色固定为浅色值。Word 内嵌 IBM 官方发布包里的 `IBMPlexMono-Regular.ttf`（Word 每个字体只嵌一个 Regular，粗体由 Word 加粗）：数字格的拉丁字符用 Plex Mono、单位字用 Noto Sans SC，负数 #94463D，小计和合计行加粗，合计行上方加线；正文只有数字和 % 拆成 Plex Mono 的片段。图表里坐标刻度、数值标签和序号整段用 Plex Mono，数值标签加千分位、保留全部小数位，负值标签用 #94463d；图表其余文字只让数字走 Plex Mono。Word 里的图表在光栅化时同样内嵌这些字体。

**后端写好的显示文字。** 指标、差异和结果说明里由后端拼好的显示文字（如「利润影响 -10.00 万元」「成本增加 10.00 万元」）统一由 `foundry/display_numbers.py` 生成：金额保留 2 位小数、四舍五入（HALF_UP）、千分位，不出现 -0.00；比率保留 2 位加 %（决定 8A）。只改显示文字，计算值、存储值、文稿事实值和核对逻辑不变。显示文字变了，所以 `FINANCE_CALCULATION_VERSION` 升到 3，旧运行要重跑才显示新写法。

**文稿与方法。** 文稿支持 Markdown 阅读和独立编辑，借鉴 Kami 的行长、章节留白与轻表格规范。仅当已保存的计算依据与正文末尾完全匹配时，阅读区将该附录折叠，编辑和导出仍保留完整正文；旧版和不匹配内容直接呈现。工作副本按任务/版本使用会话级存储恢复，正式保存生成新版本；交给助手或导出前先保存改动。改正文不替换已引用的历史运行，导出、归档与经理认可分别操作，「归档此版」和导出并列在文稿工具栏。发布前检查里相同的阅读建议合并成一条，逐段写出章节、段序和段首文字，点「定位」切到阅读视图并滚到该段；分析要求的缺口按原因合并，要求和组织列在原因下面，完整说明留在「原始问题」里。方法保存是折叠的可选动作，复用重新选择资料与参数；未来领域入口随实际能力出现。

**验证边界。** 已核对最终整窗图与[流程](build/ui-workspace-review/final/verification.json)、[比较补拍](build/ui-workspace-review/final/comparison-recapture.json)、[原生检查](build/verification/native-workspace-final.json)、[产物记录](build/verification/ui-final-artifacts.json)：26 项原生检查和 6 项界面流程通过，资料为合成 fixture，真实 provider 调用为 0。真实模型接收/流式响应、物理 macOS 中文候选窗、完整屏幕阅读器流程未验收。[最终 ship](docs/reviews/2026-09-06-ui-finish-review.md)仅覆盖 F1–F4 修复评分；详细实现与限制见 [UI 实施记录](docs/plans/2026-09-06-ui-execution-log.md)。

### 原语层：BoardUI + React Aria（2026-12-26 取代原 shadcn / Radix）

底座已从 Radix（`radix-ui`）+ `lucide-react` + `cmdk` + `react-day-picker` 完整迁移至 **BoardUI MIT 原语**（`app/src/components/boardui/`）+ `react-aria-components` + `@remixicon/react` + `@internationalized/date` + `motion`；`app/src/components/ui/` 保留兼容导出契约并全部由 BoardUI / React Aria 驱动，不再引用任何已卸载旧依赖。

`shadcn-bridge.css` 与 `boardui-theme.css` 共同完成语义映射：任务栏对应 `--sidebar-*`；五档圆角逐级对齐（`mark` 8px、`control` 10px、`container` 16px、`card` 24px、`pill` 9999px）；阴影使用 BoardUI `shadow-2xs/xs/sm/dropdown/modal/sidebar` 与 `--fnd-shadow-*`；`font-mono` 是离线数字字体 IBM Plex Mono，`font-heading` 是离线中文界面字体 Noto Sans SC。

- **字段结构。** `FieldShell` 使用 Field 结构（`field`、`field-label`、`field-description`、`field-error` 四个 data-slot），错误时字段带 `data-invalid`、控件带 `aria-invalid`，类名仍为 `fnd-control*`。
- **选择框。** 一律用 NativeSelect：仍是原生 `select`，菜单由系统绘制，能盖在原生视图之上；外层只加 16px 下拉箭头，字段状态与输入框相同（高 36px、`fnd-field`）。任务栏的选择框沿用 `fnd-picker` 尺寸。页面样式不再单独给 `select` 写边框和内边距。
- **勾选与开关。** 多选和逐项纳入用 Checkbox（16px，选中为主色底）；保存即生效的设置用 Switch（如「接受差异后需要第二人复核」）。两者均为 `role="checkbox"`/`role="switch"` 按钮，标签包住控件即可点击文字切换。
- **空状态。** 整屏或整块的空状态用 Empty（`empty`、`empty-header`、`empty-title`、`empty-description`、`empty-content`）：左对齐、弱色说明、不加卡片和插图；标题用 `asChild` 保留所在页面的标题层级，操作按钮放在 `empty-content`。面板里一句话的「还没有……」仍用普通说明文字。不引入 Toast（内联提示更符合结论优先）、`cn` 独立包和 Rhea 紧凑风格（与 36px 控件高度冲突）。
- **日期与搜索选择。** 浮层统一用 Popover（Radix 定位，贴边自动翻转，挂到 body，宽度跟随触发控件）。来源引用弹层例外，宽度不跟随触发控件，上限 32em。日期选择用 Calendar（react-day-picker，按 shadcn Radix 版写法）：周一开头、星期单字，标题是「2026 年」「8 月」两个下拉（原生 select 透明叠在标签上，年份默认前后 10 年），日格 32px、等宽数字，已选日用 `fnd-accent` 实心，今天用细边加粗，底部「今天」一键选中；打开后焦点落在已选日（没有则今天），方向键、PageUp/PageDown、Enter 由日历处理。会计期间仍为 YYYY-MM 月份网格（shadcn 没有月份视图），放在同一种 Popover 里。搜索选择与多选用 Combobox（Popover + Command）：筛选和排序仍按名称、编码、说明的顺序且最多显示 80 项，Command 只负责高亮项、方向键与 Enter；输入法组字时 Enter 不选中。选中或 Escape 后焦点回到触发控件，点外面关闭时焦点留在点击处。
- **加载占位。** 读取用 Skeleton（`components/ui/skeleton.tsx`，`fnd-surface-strong` 底、1.5 秒呼吸，减少动态效果时静止），经 `Loading` 按读完后的形状画：列表画文件名一行加元信息一行，结果画结论一行加 KPI 卡，月结画步骤卡。读取超过 300ms 才出现；「正在读取…」文字留作视觉隐藏的 `role="status"` 给读屏。已有内容时的刷新，以及字段先渲染出来的表单（分析要求、分析范围），仍用一行文字。计算、整理、保存这类动作仍用 `WaitLoop`。
- **确认对话框。** 只给不能撤销或一次动很多的操作：清空回收站、永久删除单个任务、把已归档全部移入回收站。用 AlertDialog（`components/ui/alert-dialog.tsx`，`fnd-overlay` 遮罩、菜单阴影、宽 440px），点遮罩不关，只有「取消」和动作按钮；标题写清动作和个数（「永久删除回收站里的 2 个任务？」），说明写能否恢复。永久删除的动作按钮用 destructive 变体，能恢复的整批移动用主按钮。打开时工作区收起原生对话视图，因为原生视图总画在页面之上。单个任务的归档和移入回收站仍点了就生效，不弹确认：界面回到原来的任务列表，列表上方一行提示带「撤销」，打开别的任务或换筛选时提示消失。
- **自己动手算（原「设置与高级」）。** 结果页底部是一个「自己动手算」分区（改名是为了不和应用的「设置」页混淆）：h3 标题，下一行说明，下面是「范围与计算」折叠（没有财务工作台的分析是「计算定义与参数」）。范围在这里只读成一行，改范围只在第 2 步（2026-10-11）；「考核调整」跟在结果的折叠后面，「归档图」搬到「汇报 · 文稿」下面。「范围与计算」由 `SettingsPanel` 画成普通 `details` 折叠，内容只在展开时挂载；计算的进度和结果写在分区标题下面、折叠上面，计算成功自动收起折叠后仍可读。用户从折叠行打开时焦点留在折叠行；从「调整范围」打开时焦点进入内容并滚到它；之后无论 Escape 还是计算成功自动收起，焦点都回到打开它的位置（已不在页面时回到折叠行）。首次进入时默认展开的折叠不抢焦点。内容随页面滚动，不设内部滚动区。主计算按钮由当前分析决定，比较预算（差异运算或绑定 budget 资料）时「计算预算差异」为主，否则「计算损益表」为主；表单里的选择不改变主次和位置。「保存范围」在这里是次操作。面板不重复结果页的问题标题，假设只在本版本还没有成功运行时显示。「技术信息」「脚本输出」「生成的文件」「保存这次分析方法」「计算历史」跟在结果后面，是一组同样式的折叠。

### 设计系统页（2026-10-10）

`app/design-system.html` 是一张只在开发服务器上有的验收页：`cd app && npx vite`，打开 `http://localhost:5273/design-system.html`。它不是构建入口，打包版不带。页上有每种文字色在四种底上的对比度（实时从 token 算，低于 4.5:1 标红，标红的组合不能用作文字）、色板、九档字号样张、四档圆角、三档阴影、4px 间距，按钮各变体的悬停、焦点、按下、禁用矩阵（用 `data-preview` 钉住状态），以及 `components/ui` 的 18 个原语和折叠、数字两个自有组件，右上角切浅色、深色。改样式时在这页前后各截一次浅深两张图对比；新增 ui 原语要同时上页，`tests/design-system.test.tsx` 会核对每个原语都在页上（和 skill 的 `showcase-coverage.mjs` 同一检查，换成认仓库带 `.js` 的导入路径）。

shadcn skill 只装了 `shadcn` 一个，放在仓库 `.claude/skills/shadcn/`，来源记在 `skills-lock.json`；同包的 `migrate-radix-to-base` 与既定的 Radix 底座相反，不装。skill 里的 `init --preset`、`apply` 和 Base UI 默认值不适用，只用它的映射表、规则和验收方法。

## Do's and Don'ts

- **Do** 沿用现有 FA 标识、离线字体、系统主题（可在顶栏改为固定浅色或深色）、真实任务归属与可见焦点。
- **Do** 用保存的名称、单位、参数、来源与版本支持财务经理自主判断。
- **Don't** 合并执行/复算/阅核/发布状态，猜测旧参数语义或添加不可用业务入口。
- **Don't** 把工作副本恢复写成跨重启正式自动保存，或把窄窗回退写成移动端承诺。
- **Don't** 将分区标题做成大写 tracking 的 kicker；章节用标题元素承担层级。未定义的选择色 fallback 或原生控件局部色差也不推广为全局规则。

## 样式级联与来源披露（2026-09-08）

宿主按 `theme → base → components → layout → utilities` 排序：token 提供颜色，base 提供继承和可访问焦点，组件持有控件状态，页面持有排版，显式 utilities 用于局部组件变体。禁止在层外增加控件颜色/字体/焦点补丁。Input、Textarea 与财务字段共用 `fnd-field`；复合年月、日期和金额仅增加自己的布局及业务行为。年月内嵌图标为 26×26px，垂直居中于 36px 输入内部。

资料页自上而下是四个分区：「任务资料」（下面是「这批资料能算什么」和资料列表）、「分析范围」、「工作簿总览」和「更多操作」。「更多操作」是 h3 加一行说明，下面三个同样式、细线隔开的折叠：「更新 ERP 来源」「写回 Excel」「滚动到下月」，折叠里不再重复写标题，说明写在内容第一行。「分析范围」的保存状态和资料份数并进标题下的说明行，标题行右侧不放说明。「这批资料能算什么」不加卡片，下边一条细线收住。资料列表每份文件一行，文件名下一行 12px 元信息写类型、大小、派生表的来源、导入时间和资料声明的期间单位币种；右侧依次是表结构、公式体检和「查看内容」。表结构和公式体检的状态词用中性色，只有「其中 N 类需留意」用砖红。月结待处理卡是关卡汇总，用砖红；资料页是逐文件状态，用中性色。「任务资料」标题旁带指南「?」。空资料页优先展示添加资料与讨论入口。「更新 ERP 来源」默认折叠，展开后先是一行说明，再是原有刷新表单，保留填写内容及新旧快照语义。

## 经营分析文稿（2026-09-08）

文稿入口整合版本、导入、阅读、编辑、打印预览与五格式导出。Tiptap 开源编辑器支持段落层级、列表、链接、本地图片、表格合并拆分、章节末编号附注和分页；Markdown 保留源码入口，转换前展示结构降级。目录默认收起，由文稿工具栏的「目录」开关打开，宽时放在正文列外侧、窄时作浮层抽屉，正文不移动；证据与校验结果独立于连续正文。

模板借鉴保利物业、海信家电和 Berkshire 年报的章节、比较表、单位和附注组织，结合 Kami 的阅读节奏。阅读正文沿用主题及离线 Noto Sans SC，16px/28px，应用内正文列最大 56rem、导出 HTML 约 42em，至少 24px 内边距及 32px 章节间距。正式预览与 PDF 使用白底 A4、20mm 页边距、11pt 正文、至少 9pt 表格及附注；页眉页码统一。表格以细横线、重复表头及项目列组织长表和宽表，数字保持原始文本、精度与负号，放不下时由表格自身横向滚动，确实溢出的表格在应用内阅读视图里成为可用键盘聚焦、以表题命名的滚动区，导出 HTML 不加。界面和导出不改写数字文本，写法由写稿规则约定。章节只呈现已有内容，不自动补写管理结论。

[五格式实现与验收契约](docs/plans/2026-09-08-financial-documents-plan.md)记录结构模型、离线转换与安全边界。Excel 工作表/区域保留来源定位；PDF 原页与草稿对照，OCR 不可用时保留已提取内容并支持重试。导入文件不执行脚本，也不自动请求外部图片或链接。

## 工作簿公式体检（2026-10-04）

公式体检是资料页上的提示，不是关卡：它是资料列表每一行的一项状态，写「未做」「N 类提示」「无提示」或「未能完成（不影响使用）」；有提示时点「查看」在该行下方展开，现查后自动展开。展开后逐类给出中文说明、处数和至多 5 个样例单元格，样例用链接式「查看」在原表只读预览中定位。需留意的提示用砖红 `fnd-warning` 系列配「需留意」字样和警示图标，一般提示用 muted 配「提示」字样和信息图标，颜色从不单独表意，也不使用金色。提示不禁用任何按钮、不改变任何状态；结尾一句「这些是提示，不影响导入和计算；是否需要修改由你判断。」说明由谁决定。

## 差异问题类型与套表可用结论（2026-10-04）

月结页另起一块「套表可用结论」，放在步骤卡和「已就绪」「尚未开始」两行之后、勾稽控制之前，不替代顶部状态，不加边框和底色。级别用图标加文字表达，不可用的图标和级别字用 `fnd-warning`，无法判断用 `fnd-muted` 并配虚线圆 `CircleDashed`（不用像帮助的问号），「套表可用结论：」标签和工作簿名保持正文色，可用与带保留可用保持正文色；金色只留给位置、选择和焦点。结论行只放级别图标，指南「?」只放在顶部状态旁。原因不超过五条时全部列出，超过五条先列三条、其余折叠；「按工作簿看」始终折叠。确认的控制一条都没有时不显示「依据」。差异行头用描边 Badge 显示经理定下的问题类型；助手建议只写成「助手建议：…」文字，不用 Badge。

## 月结页顶部与步骤卡（2026-10-07）

顶部状态不加外框和单侧色条。尚未准备和需要复核在标题前放 20px 砖红 `CircleAlert`，标题文字用正文色；可计算时的副句照旧用砖红文字加图标。标题里的数字由服务端从六块里挡住月结的条目数出，等于待处理卡列表里的行数，「下一步」取同一份列表的第一条。版面自上而下是标题、「下一步」、待处理卡、「已就绪」「尚未开始」两行、套表可用结论、勾稽控制；结论的原因另算，不进标题，也不紧贴标题。

步骤卡只展开待处理和请留意的卡，卡号沿用 1 到 6，内边距和圆角用 `card-compact` token。已就绪的块合成一行「已就绪：…」，尚未开始的合成一行「尚未开始：…」。范围的确认值、复核的「经理尚未复核（提交后由经理完成）」和「另有 N 份旧版本已被更新的资料取代」跟在块名后用 `fnd-muted` 小字直接显示，免得「已就绪」被读成经理已签；来源文件名和其余块的一句话明细放在块名的提示里，并同时写进读屏文字。待处理卡的列表只放挡住月结的条目，用正文色；其余说明在列表下另起段落用 `fnd-muted`，请留意的说明以「请留意：」开头。请留意卡照原样列出全部条目。砖红只给卡头的状态词和图标。每张待处理卡底部一个 36px 描边「去处理」；控制和异常卡的按钮留在本页，滚到勾稽控制并聚焦它的标题。月结页的待处理状态词用砖红，因为它是关卡汇总；资料页逐文件的「表结构 待确认」用中性色，因为它是单个文件的进度。来源文件的摘要哈希只在提示里，读屏只读文件名。

## 证据标签与证据等级（2026-10-04）

文稿质量检查在核对状态下方单列「证据等级」块：一行「证据等级：{可决策/研究级/初步/假设主导/无法支持}」配图标和指南「?」，下一行固定写「这是对引用依据的分类，不代表经理认可。」，再列出决定等级的几条依据和各标签计数。它不进入待处理核对行、四项独立状态或月结顶栏。每张事实卡和每条引用带一个小标签（Badge）：矛盾来源、缺必需来源、过期来源用警示色、三角图标并直接写出原因，其余用中性描边、原因放在提示和读屏文字里；被覆盖的原依据写在标签内（「过期来源（原为标准化数据）」）。依据分类列表里每项写成「引用 1 · 计算 · 结果第 1 行 · actual」。资料页就绪表增加「截至日 / 期间」「时效」两列，时效用文字加图标并带原因（当前 / 资料过期（原因） / 期间不符（原因） / 未声明（原因）；分析期间还没确认时写「无法判断（原因）」，不说成资料没声明），警示色只给资料过期和期间不符。这些位置都不使用金色。

## 外部报告数字复核（2026-10-04）

复核结果先用一句话说有几个数字需要核对，再列出「不一致 / 疑似单位换算 / 需人工核对 / 一致」四个计数，每个计数都有图标和文字；需要核对的计数用砖红 `--fnd-warning*`，一致不着色。下方用同名页签逐项列出：文稿里写的数字、位置（第几页、表几第几行第几列或哪一节）、原文片段和最接近的来源（「套表 sheet!B12 = 1,234.56 万元」），不一致时另起一行写折算后的来源数值和差额。查看源区域沿用工作簿浏览，PDF 打开对应原页。结尾固定说明复核只比对数字，不代表报告可以对外发送；界面不出现“通过”。

## 数字来源卡片（2026-10-10）

分析结果页的 KPI 卡和结果表里，每个有值的数字都能点开一张来源卡片（Popover）。数字平时和普通数字一样，只在指针或键盘到达时出现浅底和点状下划线，表格不变花。卡片从上到下：指标和哪一个数（实际、预算、差异、达成率或列名）、数字本身、期间单位依据、「取数与口径」（结果行自己写的单元格引用和说明，原样显示）、「读取的资料」（资料名加这次计算读到的摘要前 12 位）、计算时间和复核状态、折叠的 SQL 或脚本，最后是「复制来源」「问助手解释」两个按钮。问助手只把问题填进对话框，不发送。结果读过的资料被新版本取代时，结果头部写「资料已更新，待重算」，所有可点的数字降低不透明度、下划线改用 `--fnd-level-watch`，卡片顶部加一条说明；数字照常显示，不隐藏。卡片不用金色，也不用警示砖红：资料更新不是错误。

## 应用内图表（2026-10-10）

应用里的图手写 SVG，不引图表库，放在 `app/src/components/charts/`：迷你折线、小图阵列、利润桥（瀑布图）、排名条四种，开发模式设计系统页有样张。颜色跟主题走：线和合计柱用墨色，利润桥里对利润有利的变动用 `--fnd-level-ok`，不利的和所有负值用 `--fnd-negative`，参考线（生死线、目标）用 `--fnd-warning-line` 虚线；不用金色。每根柱、每条线的末点都带数字，数字是调用方写好的原文（千分位、会计括号），图只用数值定位，颜色从不单独表意。迷你折线没有坐标轴，缺值和口径变化处断开；小图阵列共用一个刻度。利润桥只在「对照利润 + 各项贡献 = 实际利润」对得上时才画，缺项、单位不一致或对不上就不画，表格照旧。归档图打开时，有一列文字加一列数字、不超过 30 行的画成条形图，数据收进「图中数据」折叠；画不了的仍显示原表。导出到文稿和 Word 的图仍走 `app/electron/reports/visuals.ts`，颜色按纸面固定。

## 看板（2026-10-10）

工作区「分析结果」和「文稿」之间多一页「看板」。看板上的卡不存数字，只记读哪次计算结果、读哪几行（`foundry/dashboards.py`），所以卡上的数和结果页上是同一个数，点开是同一张来源卡片。卡有三种：单个数字（KPI 卡样式，下面列上年同期、变动或预算、差异、达成率）、排名条、利润桥。卡有三种状态：助手提议（虚线框，单列在「助手提议」下，钉住才上看板）、待认可（`--fnd-level-watch-fill` 胶囊）、已认可（`--fnd-level-ok` 描边胶囊，写认可时间）；只有经理能钉住、认可、移除，换到新结果后回到待认可。资料被新版本取代时，卡上的数照常显示但变淡，脚注写「资料已更新，待重算」。三套模板（月度经营、回款健康、城市公司）只读本任务已有的结果，没有可读的结果就写要先算什么。结果页 KPI 卡的来源卡片和利润桥下面有「钉到看板」。

换资料重算（`foundry/dashboard_recompute.py`）：卡读的资料有了同名新版本（重新加入、来源刷新、下月套表按同样的表名确认），打开任务时自动按原来的算法换到新资料上重算，卡回到待认可；空看板可以「从别的任务带过来」，按同名资料把上月任务的看板重算一遍。新资料写的是另一个月时，期间、卡按月份认的行、回款健康的「已过月数」跟着换；SQL、脚本或口径里写死了上月的，不重算，卡上写原因，资料再变才重试。卡上一块浅底（有变化时换成 `--fnd-level-watch-fill`）写「按 X 月的资料重算」、上次的数和变化，变化够得上「有变化」胶囊的标准：级别变了、正负号变了、比率动了 1 个百分点、其他数动了一成、排名前三（含并列）换了人、越过参考线的个数变了。看板顶上一条消息说这次重算或带过来了几张、几张有变化、哪几张没能重算。总览顶上一行「本月已为你自动重算 N 张卡、发现 M 处变化」（M 为 0 时写「没有发现明显变化」，N 为 0 时不显示），按电脑日历数本月，点开逐张列出，「去看看」直接到那个任务的看板。

回款情景卡（第四种卡，`kind: scenario`）：读回款健康结果里一个主体本期的毛利率、期间费用率、生死线收缴率和距生死线（有近 12 个月营业收入时也读它），经理用文本框或滑块（`ElasticSlider`，0.5 个百分点一档）改收缴率，卡上算出距生死线（同时是每收 100 元赚或倒贴的现金，按红黄绿同样的阈值标）、一年的现金经营利润和一年回款比现在多或少多少。卡顶常驻「情景，不是实际数」（`--fnd-level-watch-fill` 胶囊），状态胶囊写「情景」（虚线描边），没有「认可」按钮，后端拒绝认可，所以不进月结和文稿；读自计算的几项在下面列出、点开是来源卡片，只有收缴率是假设，脚注写公式。「回款健康」模板带一张集团的情景卡。看板底部一行「让助手加卡」（提议几张卡、按城市公司排一排、加一张回款情景卡），和对话框「/」菜单新增的「看板」两条一样，只填进对话框；助手用 `dashboard_read` 看已有的卡、`dashboard_propose` 提议，卡落在「助手提议」下，经理钉住才上看板。筛选只改卡读哪几行，不改口径。

导出一页纸（看板快照，`foundry/dashboard_snapshot.py`）：看板右上「导出一页纸」菜单有 PDF（一页 A4 横版）、PPT（一页幻灯片）和 Excel（数字和来源）三项，没有已认可的卡时按钮不可点，只读任务不出现。只放已认可、且认可在当前这次计算上的卡；待认可和情景卡不放，页脚写「没有放进这一页：待认可 N 张（…）；情景 N 张（情景不是实际数，不进快照）」。页面由渲染进程按看板现在显示的样子整理成数据（不传标记），主进程自己排版、转义每段文字，用纸面配色（浅色主题的墨色、细线、负数暗红，深色桌面印出来也一样），自己画排名条和利润桥；字体内嵌 Noto Sans SC 和 IBM Plex Mono，数字仍是会计格式。版式：标题「经营看板」+ 任务 · 期间，右上「只放经理认可的卡 · 每个数的来源见页脚」和导出时间、看板版本；上面一排关键数字（4–6 列，最多两行 12 个），下面图（1–2 张各占半页，3 张各占三分之一，图不画得比看板上大）；每个数和每张图右上角一个小号编号，对应页脚两栏的来源（公式、取数口径、排序和参考线）和带字母的计算（分析名、计算时间和状态、计算编号前 8 位、读的资料和摘要）。一页放不下的卡在页脚列出，Excel 里有全部。PDF 用 printToPDF 一页 A4 横版、零边距，内容超出时整页按比例缩到一页；PPT 是同一页离屏截成 2246×1588 的图片，占满一张 A4 横版幻灯片，图片的替代文字写着每个数，整页是图片是有意的：在 PPT 里改过的数和来源就对不上了。Excel 两张表：「看板快照」（关键数字、每张图的行、参考线；「计算里的数」放最后一列，是那次计算里原样的数，表格存不下的位数写成文字、左对齐往右延伸）和「来源」；打印横版、一页宽。存档前后端逐张核对：看板版本是最新的、放进来的加上放不下的正好是已认可的卡、每个数是它那次计算里的那一格、每根排名条是那次计算按卡的顺序排出的那一行、利润桥每一步是那条差异行、没放进来的卡和看板上一致，只有经理能导出；对不上就请经理刷新后再导一次。导出前渲染进程会再读一次看板，看板刚在别处改过就不导。每次导出在成果库存一条「看板快照 · 格式」（类型筛选「看板快照」，状态列写「N 张已认可的卡」），详情面板列放进来和没放进来的卡、摘要，可以打开、在访达中显示或回到这个任务的看板。示例「参考结果」任务带一块做好的回款健康看板（5 张认可、1 张情景，备注「示例预置的认可，不是经理的认可。」），跟着做第 11 步照着它走一遍。

## 合同到收款与项目对照表（2026-12-26）

第 5 步「经营分析」自上而下排三块：回款与现金、收费明细与收缴率、合同到收款。新分区用 `SectionIcon`（`segment="operations"`），块内标题用 `h4`，与「回款健康」各自保留独立的结果版本选择器，不混在一起。

- **项目对照表**：状态为「没有」「待确认」「已确认第 n 版」「不需要（四类金额都在合同台账同一行）」。一个任务显式套用一个模板（「套用：「X」第 n 版 · 更换」），模板改名、停用、删除、导出放折叠。每个来源一行显示 key 数、已对应、待选、冲突和未匹配金额；筛选 chip 为待你选 / 有候选 / 冲突 / 未匹配 / 本期没出现 / 全部，默认按未匹配金额降序，表格每页 100 行，超过 500 条待处理提示改用 Excel 往返。只有「冲突」「需要分摊」用砖红，其余用中性色。「确认对照表」是主按钮且仅经理可用，上方写「还有 n 个没对应，确认后计为未匹配（合计 X 万元）」。
- **计算设置与收费汇总**：首次提供「让助手提议设置」或简易表单（合同资料、四类来源、期间、统计日、计费规则、收费项目白名单）；收费汇总只能由经理点按钮生成，生成后下月沿用模板保存的设置，仍需经理点一下才重算。
- **结果**：未匹配金额与覆盖项目数始终显示在最上方，不放折叠；4 张 KPI 卡各写一个环节的比率、两边金额、分开的「应计未开」「超开」与「已覆盖 n/M 个项目」；项目表默认 10 列、每页 100 行，「完整明细」切换展开其余列；合同链断档、合同级明细和未纳入清单放折叠。差异一律写「差异待核（筛查差异，不代表漏收或多收）」，缺数显示「—」并写原因，依赖未确认口径的格子标「估」。

