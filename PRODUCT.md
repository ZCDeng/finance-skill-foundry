<!-- impeccable:product-schema 1 -->

# FA Foundry 产品事实

本分支依据 [Web 升级计划](docs/plans/2026-12-29-web-app-upgrade-plan.md) 实施。当前验收范围见[实施记录](docs/plans/web-implementation.md)。

## Platform

web

桌面浏览器用于分析、编辑和签发，手机与平板用于查看和汇报。

## Stack

React、TypeScript、Vite 与 Python ASGI 服务。单节点可使用文件存储，多人环境可使用 PostgreSQL、Redis 和对象存储。渲染容器通过 Unix 套接字接收任务。

## Users

主要用户是有财务知识和业务判断能力的财务经理。他们需要结合手头资料调查问题、修改口径、比较情景，并形成可使用的成果。

## Product Purpose

围绕财务分析，缩短从业务问题到计算、解释和交付的过程。用户可以边讨论边调整分析，成功的方法可以选择沉淀和复用。

## Positioning

允许财务经理主导判断的分析工作台。财务分析是当前重点，保留未来建账、资金管理等业务扩展空间。

## Operating Context

工作空间拥有期间结果。月度分析按期间建立，专题可引用期间结果。资料、对话、分析版本、运行与文稿共同服务于该任务。

用户在本轮明确选择“与助手持续讨论，同时查看结果”，作为日常财务分析的主要使用方式。

本轮结构优化方向已确认：统一分析、对话、资料与成果的工作区。

## Capabilities and Constraints

- 已有 CSV、XLSX、JSON、Markdown、TXT 分析资料导入，SQL 分析、参数与假设、运行记录、归档和 SQL 方法复用。文稿支持分章节协同编辑，以及 Word、PDF、HTML、Markdown、Excel 五格式导入和导出。
- harness 已接入任务上下文、隔离计算、子任务及后台任务。具体可用范围依实际运行配置，不以界面入口代替能力实现。
- 正式记录由 foundry 写入；任务工作草稿与正式存储分离。保留金额精度、来源快照、任务归属及历史版本。
- 执行状态、可复算状态、经理阅核状态和发布状态分别记录，不能相互替代。
- PDF 文稿导入保留原页并抽取可选文字；复杂表格和扫描页可调用已配置的 OCR 服务，应用不捆绑 OCR 模型。Excel 导入使用公式缓存值并提示缺失，不执行完整公式重算；尚未新增正式入账或支付执行。SQL 参数支持可选业务名称、类型、单位和约束；未标注语义的旧参数保留在高级编辑区。
- 建账与资金管理未来共享任务、资料、运行和成果基础；正式记账或资金执行需要独立领域对象及实际业务动作。

文稿的 `ReportDocument` 是新版本的编辑源，后端确定性生成 Markdown 供财务校验和助手读取。导入的内容、来源声明与审核状态不会自动得到经理认可；原始文件以任务内快照保留。Word 采用语义转换，复杂版式、页眉页脚及分页位置可能损失。Markdown 对合并单元格等结构给出降级预览，历史完整版本可恢复。

## Evidence on Hand

- [已接受的产品与架构方案](docs/plans/2026-09-05-finance-analysis-workbench-plan.md)。
- [基础实施记录与限制](docs/plans/2026-09-05-execution-log.md)。
- [本轮 UI 实施与验证](docs/plans/2026-09-06-ui-execution-log.md)。
- [本轮 UI 与交互设计优化提案](docs/plans/2026-09-06-ui-interaction-design-proposal.md)。
- 保留 FA 品牌、中性色与金色定位；用户已批准统一工作区，并允许 HarmonyOS 或 Noto 中文字体。实施选择离线打包的 Noto Sans SC，实际布局以 DESIGN.md 及本轮窗口验收为准。

## Product Principles

1. 从用户问题和已有资料开始；方法复用是可选动作。
2. 用户可以调整口径、假设和解释，系统准确表达计算结果及其依据。
3. 正常分析操作连续进行，避免无必要的逐步确认。
4. 让版本和来源支持判断，保留真实执行和历史记录。
5. 当前财务分析可用性优先，未来领域按实际能力逐步接入。

## Open Decisions

- 键盘、Chromium 中文组合输入、缩放和对比度已有本轮检查；物理 macOS 输入法候选窗与完整屏幕阅读器流程仍未验收。
- 未记录长期 comp-first/code-first 工作流偏好；本轮按用户已批准的提案实施，不推定长期偏好。
