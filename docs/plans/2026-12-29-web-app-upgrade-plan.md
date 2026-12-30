# FA Foundry Web App 升级计划

日期：2026-12-29。基线：`40e357c29cc687b59c403dc770c93ba9429c7eda`。状态：第 10 版，并入经理意见：同意下线 Data Formulator；菜单按财务分析、经营分析和多人协作重新设计，不保留总览、工作区和成果库；财务分析在前，经营分析在后；应收账龄和三表联动归经营分析；财务基数未确认时不做经营分析；应收账龄覆盖小业主，分档等看过示例结果再定；用账龄测算坏账准备，放在财务分析；针对传统财务 BI 强化差异点并补齐基本项，见 [2026-12-30-competitive-positioning-vs-finance-bi.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/docs/plans/2026-12-30-competitive-positioning-vs-finance-bi.md)；按《附录3-物业收缴量化决策模型V2.7》新增物业收缴工具包，见 [2026-12-30-property-collection-toolkit.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/docs/plans/2026-12-30-property-collection-toolkit.md)，并入经理对工具包五项问题的答复；按经理建议提供标准导入模板，并把导入发现的问题汇成清单，见 [2026-12-30-import-templates-and-data-issues.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/docs/plans/2026-12-30-import-templates-and-data-issues.md)。菜单设计见 [2026-12-29-web-app-information-architecture.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/docs/plans/2026-12-29-web-app-information-architecture.md)。已按用户指令启动全量开发。当前实现、证据及未验收部分见[交付记录](web-implementation.md)。本文保留开工时的设计和基线文件位置，清单中的勾选框不代表合并状态。

## 1. 改什么

FA Foundry 从 macOS 单机 Electron 应用改为多人协作的纯 Web App。默认工作方式从“在应用里做月结”改为“导入已经结好的月结结果，再做分析和汇报”。

本计划保留全部财务工具和方法技能。月结相关的勾稽控制、差异处置、月结状态、管理调整、交易确认复核、下月套表滚动、工作簿公式体检、`close`、`reconciliation`、`journal-entry` 技能和 `close-checklist.md` 全部留在产品里。变化只在位置：它们不再是主流程里必须通过的第 3 步，改为“月结工具箱”，经理可以对导入的月结结果随时运行，也可以照旧对原始套表走一遍完整月结。

只有一项能力下线，经理已同意。Data Formulator 是旧版锁窗 catalog 的只读画图器，产出的数字在 [Formulator.tsx:80](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/Formulator.tsx:80) 一律标为稿外，不进入证据链，冻包约 710 MiB。它不是财务工具，随 Electron 一起退役，`launch-formulator`、`stop-formulator`、`purge-formulator` 三个命令同时删除。替代方案见 W18。

应用的菜单全部重新设计。一级菜单按主题组织，依次是首页、财务分析、经营分析、专题、汇报、数据、月结工具箱、方法库和管理。工作空间和期间是全局上下文。六步流程不再是导航，改为首页上带负责人的“本期进度”，顺序是导入、财务分析、经营分析、汇报。现有每个入口的去向见信息架构文档第 8 节。

财务分析回答“账上的结果是什么，为什么和预算、上期不一样”，经营分析回答“业务上发生了什么，钱能不能收回来，接下来会怎样”。归属看结论落在哪里：已发生的账面数字归财务分析；业务对象和对未来的测算归经营分析。财务分析确认的“财务基数”是经营分析的输入，所以财务分析在前。财务基数未确认时不做经营分析，由服务端拦截，对人和助手一样。应收账龄分小业主、关联方和机构客户三类对象，小业主按房产和账单计算。账龄先生成一张只用业务明细的底表，财务分析用它测算坏账准备，经营分析用它做催收，所以财务分析不用等经营分析。界限的完整定义和每项能力的归属见信息架构文档第 5 节。

改版同时针对主要竞品传统财务 BI 调整。BI 回答“数是多少”，FA Foundry 要回答“为什么变了、能不能信、谁签了字”。计划加强四项 BI 难以追上的能力：证据链到原始单元格、财务口径由财务经理掌握、结论有签发记录、物业收缴的行业方法；同时补齐 BI 买家一定会问的四项：自动导入、按组织的数据权限、订阅与预警、手机上看汇报。对已有 BI 的客户不要求替换，FA Foundry 把经理确认过的数字提供给 BI。解释质量目前没有达标，先固定评测再专项提升，达标前不把“AI 解释”作为卖点。

物业行业工具包是另一项独特价值，放在阶段 7。它回答四个问题：收缴率里有多少是预收撑起来的；收少了是应收盘子变小还是收得不好；欠费多快变成长账龄；开发商停付、降费或空置上升时现金能撑多久。方法来自经理提供的收缴模型，但不照抄：重复计算的公式已更正，奖金计算、经济资本和写回收费系统不做，所有阈值和比例由经理确认。

业务数据提供标准模板。收费明细、往来调整、合同台账和预算执行表各有一份，写明要哪些列、缺了影响哪项分析；公司已有的台账也可以直接导入。两条路用同一套检查，导入发现的问题汇成一张数据问题清单，可以发回给提供数据的部门。月结套表和财务系统导出的资料不做模板。

### 1.1 决策记录

| 编号 | 决策 | 理由 | 可推翻条件 |
|---|---|---|---|
| D1 | 全部财务工具、CLI 命令、助手工具和方法技能保留，由 W0 的清单锁测试保证 | 经理明确要求不下线月结相关工具 | 无 |
| D2 | 月结工具从主流程的必经步骤改为可选工具箱，不再挡住财务分析、经营分析和汇报 | 默认输入改为已结账结果，强制再走一遍勾稽会重复劳动 | 经理要求某个工作空间仍把勾稽设为必经 |
| D3 | 旧版 `period` 与 `f3` 流程的命令全部保留并迁到服务端，三个 Data Formulator 命令除外 | 属于月结工具，按 D1 保留 | 经理确认旧版流程只需只读归档 |
| D4 | Data Formulator 退役，经理已同意 | 不是财务工具，产出不可追溯，安全和体积代价最大 | 已确认 |
| D5 | 同一套容器镜像同时支持公有云多租户和企业内网单机部署 | 账套上云是大客户采购的主要阻力 | 无 |
| D6 | 工作簿预览只用 Univer 开源核心，只读查看，不采购 Univer Pro 协同服务 | 已封账底表不允许在线多人改写；旧版 Pro 授权已于 2026-11-15 到期 | 出现需要多人同表实时共编的真实场景 |
| D7 | 阶段 2 结束时先交付单机私有化部署，阶段 4 和 5 再交付多租户 | 每个阶段都能独立上线和验收 | 无 |
| D8 | 菜单按主题重建，不保留总览、工作区和成果库 | 经理要求；经营分析和财务分析需要一级可见，多人分工需要按主题分页 | W8a 原型试用后经理选择其他候选结构 |
| D9 | 期间结果归工作空间，任务分“月度分析”和“专题”两类，任务引用期间结果 | 同一份月结结果会被多个分析使用，各自导入会重复和分叉 | 原型试用显示专题概念多余 |
| D10 | 财务分析与经营分析按“结论落在哪里”划分，归属写进分析修订记录的 `theme` 字段；应收账龄、13 周现金、驱动预测、三表联动从财务分析移到经营分析 | 经理要求界定界限，已确认归属 | 已确认 |
| D11 | 财务分析在前，经营分析在后；财务分析发布经理确认的“财务基数”，经营分析的财务类输入只能引用它；当前期间版本的财务基数未确认时，服务端拒绝运行经营分析 | 经理要求；回款健康的输入包含营业收入、毛利率、费用率、应收账款等账面数字 | 已确认 |
| D12 | 应收账龄分小业主、关联方、机构客户三类对象。小业主和关联方按收费明细的房产和账单计算，默认按账期、自然年度分档；机构客户沿用现有按发票和到期日的账龄；三类合计与财务基数的应收账款核对 | 现有账龄只有发票级，收费明细只分当年和往年，小业主欠费没有账龄 | 经理看过 W7c 示例结果后选定其他分档或账龄依据 |
| D13 | 财务分析新增坏账准备测算：用欠费账龄底表按组合和分档乘以经理确认的计提比例，与账面坏账准备对比；应用不提供默认比例；第一版只做账龄组合法 | 经理要求加入财务分析；账龄底表不用财务数字，财务分析使用它不会和经营分析的闸门形成循环 | 经理要求加入单项计提或迁徙率 |
| D14 | 针对传统财务 BI：加强证据链、财务口径归属、签发记录和物业行业方法四项差异；补齐自动导入、组织数据权限、订阅预警、手机只读四项；与 BI 共存，提供可信数字接口；对外说法都要有 W0b 的评测数字 | 竞品已有 AI 问数、异动归因和差异叙述，单靠“AI 解释”不构成差异；缺基本项会在采购评估时被排除 | 经理调整目标客户或竞品范围 |
| D15 | 新增物业收缴工具包六项：数据质量与账龄改动检测、预收健康、收缴偏差归因、行业压力情景、实测迁徙率、催收资源测算；W23 到 W26 先做，W27 和 W28 后做；经理已同意 | 现有收费明细已能算出前三项和迁徙率，已在合成示例上试算，账龄改动检测除外；BI 需要客户自己建模 | 真实收费明细缺少到期日或对应账单，且客户补不出来 |
| D16 | 校准后收缴率 CR_adj 不作为正式指标，改为并列剥离预收后的收缴率、滚动 12 个月收缴率和实测迁徙率；不保留参考列 | CR_adj 与现金和账单对不上，且对已收款重复扣减风险 | 已确认 |
| D17 | 不做经济资本、VaR、RATCC、奖金计算和自动停收预收 | 5 年历史只有 60 期，仍不够算高分位损失；公式有错误；超出产品不改业务系统的边界 | 客户能提供上百期损失历史，并明确要求经济资本 |
| D18 | 为收费明细、合同台账、预算执行表等业务数据提供标准模板下载；公司已有的台账仍可直接导入，两条路用同一套字段标准和检查；导入发现的问题汇成数据问题清单。月结套表和财务系统导出的资料不做模板 | 经理建议；模板统一口径，检查能暴露企业现有的数据问题。只收模板会迫使公司手工转抄，增加错误并断开原始出处 | 经理要求某类数据只接受模板 |

## 2. 落地顺序与依赖

### 2.1 PR 清单

| 阶段 | PR | 内容 | 依赖 | 经理复核后才能合并 |
|---|---|---|---|---|
| 0 打底 | W0 | 财务工具清单锁 | 无 | 否 |
| | W0b | 竞品对照评测台与基线 | W0 | 否 |
| 1 解耦 | W1 | 前端抽出 `app/electron/reports` 里的纯 TS 模块 | W0 | 否 |
| 2 单机 Web | W2 | Python Web API 替代逐次 CLI 调用 | W0 | 否 |
| | W3 | 对话服务改为浏览器可用的 HTTP 与 SSE | W2 | 否 |
| | W4 | 文稿导入导出与 PDF 渲染迁到 Python 渲染服务 | W2 | 否 |
| | W5 | 前端 `WebBridge` 替换 Electron IPC | W1 W2 W3 W4 | 是 |
| | W6 | 删除 Electron、PyInstaller、签名公证和 Data Formulator，交付单机容器 | W5 | 否 |
| 3 导入与新菜单 | W7 | 月结结果包导入、工作空间级期间结果与月度分析 | W2 | 否 |
| | W7b | 分析主题字段、财务基数与经营分析闸门 | W7 | 否 |
| | W7c | 欠费账龄底表与小业主、关联方账龄 | W7b | 否 |
| | W7d | 坏账准备测算与计提政策 | W7c | 否 |
| | W7e | 标准导入模板、字段标准与数据问题记录 | W7 | 是 |
| | W7f | 收费明细容量：1,000 万行上限与计算内存限制 | W7e | 否 |
| | W8a | 菜单原型、路由壳、上下文条与菜单注册表 | W5 | 是 |
| | W8b | 首页与汇报 | W7b W8a | 是 |
| | W8c | 财务分析 | W7d W8a | 是 |
| | W8d | 经营分析 | W7c W8c | 是 |
| | W8e | 专题、数据、月结工具箱、方法库、个人设置与指南 | W7 W8a | 是 |
| | W8f | 模板下载、数据问题清单与跨表核对 | W7e W8e | 是 |
| | W9 | Excel 加载项接到 Web 后端 | W6 | 否 |
| 4 多租户底座 | W10a | PostgreSQL 承载任务、会话、作业和对话 | W6 | 否 |
| | W10b | PostgreSQL 承载分析与财务记录，含全部月结集合 | W10a | 否 |
| | W10c | 模板架迁到工作空间级 | W10a | 否 |
| | W11 | 对象存储、Parquet 快照与 DuckDB 计算服务 | W10b W7f | 否 |
| | W12 | Linux 脚本沙箱与作业租约 | W10a | 否 |
| | W13 | 旧版 `period` 与 `f3` 流程迁到服务端 | W10a W11 | 否 |
| 5 多人协作 | W14 | 登录、角色权限、组织数据权限、身份戳与审计日志 | W10b W10c | 是 |
| | W15 | 实时推送、乐观并发与看板卡片级操作 | W14 | 是 |
| | W16 | 私有与共享对话线程 | W3 W14 | 是 |
| | W17 | 文稿分章节协同编辑与审阅签发 | W14 W15 | 是 |
| | W18 | Univer 只读工作簿查看器与受控自助作图 | W5 | 是 |
| 6 竞品对照 | W19 | 解释质量达标 | W0b | 否 |
| | W20 | 导入通道 | W7 W7e W14 | 否 |
| | W21 | 订阅、推送与预警 | W8b W14 W15 | 是 |
| | W22 | 可信数字接口 | W7b W14 | 否 |
| 7 物业收缴工具包 | W23 | 收费数据质量与账龄改动检测 | W7c W7f W8f | 是 |
| | W24 | 预收剥离与预收健康 | W23 W8d | 是 |
| | W25 | 收缴偏差归因 | W23 W8d | 是 |
| | W26 | 行业压力情景 | W24 W7d | 是 |
| | W27 | 实测迁徙率与计提比例提案 | W23 W7d W8c | 是 |
| | W28 | 催收资源测算 | W27 W8d | 是 |

### 2.2 依赖图

```mermaid
flowchart LR
  W0 --> W1
  W0 --> W2
  W2 --> W3
  W2 --> W4
  W2 --> W7
  W1 --> W5
  W2 --> W5
  W3 --> W5
  W4 --> W5
  W5 --> W6
  W5 --> W8a
  W7 --> W7b
  W8a --> W8b
  W8a --> W8c
  W8a --> W8e
  W7b --> W8b
  W8c --> W8d
  W7b --> W7c
  W7c --> W8d
  W7c --> W7d
  W7d --> W8c
  W7 --> W8e
  W7 --> W7e
  W7e --> W8f
  W7e --> W7f
  W7f --> W11
  W7f --> W23
  W8e --> W8f
  W5 --> W18
  W6 --> W9
  W6 --> W10a
  W10a --> W10b
  W10a --> W10c
  W10a --> W12
  W10b --> W11
  W10a --> W13
  W11 --> W13
  W10b --> W14
  W10c --> W14
  W14 --> W15
  W14 --> W16
  W3 --> W16
  W14 --> W17
  W15 --> W17
  W0 --> W0b
  W0b --> W19
  W7 --> W20
  W7e --> W20
  W14 --> W20
  W8b --> W21
  W14 --> W21
  W15 --> W21
  W7b --> W22
  W14 --> W22
  W7c --> W23
  W8f --> W23
  W23 --> W24
  W8d --> W24
  W23 --> W25
  W8d --> W25
  W24 --> W26
  W7d --> W26
  W23 --> W27
  W7d --> W27
  W8c --> W27
  W27 --> W28
  W8d --> W28
```

可以并行的组合如下：

- W1 与 W2 都只依赖 W0，可以同时从主干开分支。
- W3、W4、W7 都只依赖 W2，可以并行。
- W8b、W8c、W8e 在 W8a 和各自的后端依赖之后可以并行，各自只改自己的一级菜单目录。W8d 等 W8c，因为经营分析页要链接到财务分析的财务基数页。
- W7e 只依赖 W7，可以与 W7b 到 W7d 并行。它和 W7c 都改 `billing_detail.py`，先合并的一方由另一方变基。W8f 等 W7e 和 W8e。W7f 排在 W7e 之后，只改收费明细的行数上限和数据库连接。
- W10b、W10c、W12 都只依赖 W10a，可以并行。
- W15、W16 都依赖 W14，可以并行。
- W18 只依赖 W5，可以在阶段 3 之后任何时间插入。
- W0b 应在其他功能 PR 之前合并，先测出基线。W19 只依赖 W0b，可以与阶段 1 到 3 并行；它会改对话服务里的提示和核验，与 W3 可能冲突，先合并的一方由另一方变基。
- W20、W21、W22 在 W14 之后可以并行。
- 阶段 7 不用等多租户。W23 在 W7c、W7f 和 W8f 之后就能开始，之后 W24、W25、W27 可以并行。W24 到 W26 建议排在 W10a 之前，先在单机容器里给客户看，所以行数上限和内存限制放在 W7f，不等 W11；W23 与 W10b、W11 都改 `billing_detail.py`，先合并的一方由另一方变基。

### 2.3 允许临时破坏的边界

按计划推进时，中间状态允许出现以下情况，其余功能必须保持可用：

- W5 合并到 W6 合并之间，Electron 桌面包仍可构建，但不再发布。
- W6 合并后到 W10a 合并前，服务端仍用 `var/` 文件存储，只支持单节点部署。
- W10a 到 W14 之间，服务端只有一个默认租户和一个默认经理账号。

## 3. 财务工具保留清单

W0 把下表写成测试。任何 PR 删除表内一项都会让测试失败。

| 工具或技能 | 现在的位置 | Web App 里的位置 | 行为变化 |
|---|---|---|---|
| 83 项勾稽控制，`finance_controls_*` 共 13 个 CLI 命令和 5 个助手工具 | 第 3 步“月结” | 一级菜单“月结工具箱 › 勾稽控制” | 不再挡住后续工作；结果以“核对状态”展示 |
| 差异类型、差异处置、第二人复核、外部确认单 | 第 3 步 | 月结工具箱 › 差异处置 | 第二人复核改为按用户 ID 判断，不再比较手填姓名 |
| `finance_close_status` 六块月结状态与套表可用结论 | 总览顶栏与第 3 步 | 月结工具箱 › 核对状态；首页本期进度引用 | 未运行时显示“未运行核对”，不显示警告横幅 |
| `finance_adjustments` 管理调整 | 第 4 步面板 | 财务分析与月结工具箱 | 确认动作补上经理权限检查 |
| `finance_transaction_checks` 与 `finance_transaction_reviews` | 文稿与情景 | 不变 | 复核人改为登录身份 |
| `workbook_rollforward` 下月套表滚动 | 第 1 步面板 | 月结工具箱的“滚动到下月” | 生成的副本改为浏览器下载 |
| `workbook_health` 全部公式体检项 | 资料页 | 导入页与月结工具箱 | 全部检查保留，按“阻止导入”和“提示”两档展示 |
| `master_map`、`finance_completion`、收缴率、合同到收款、情景、看板、文稿核验 | 各步骤 | 不变 | 无 |
| 应收账龄、13 周现金、驱动预测、三表联动四类场景 | 第 4 步“财务分析” | 经营分析 › 回款与应收、现金与预测 | 换菜单位置；现有 `receivables_aging` 作为机构客户账龄保留；运行前需要已确认的财务基数 |
| 方法技能 `financial-statements`、`variance-analysis`、`reconciliation`、`journal-entry`，路由包 `setup`、`close`、`bva`、`cash`，资源 `close-checklist.md` 等 | `method/` | 不变 | [packs.json](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/method/packs.json) 与 [support-matrix.json](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/method/support-matrix.json) 的 F01 至 F12 全部保留 |
| 快捷命令 `close-walk`、`suggest-controls`、`bank-rec`、`subledger-rec`、`intercompany-rec`、`accrual-je`、`depreciation-je` | 分组“月结” | 分组“月结工具箱” | 只改分组名 |
| 旧版 `period` 与 `f3` 流程的 `create`、`import`、`lock`、`record-questions`、`record-reference`、`emit-brief`、`workpaper`、`query-locked`、`re-import`、`export`、`probe`、`mark-done`、`host-smoke` | 本机 `var/windows` | 服务端，W13 | 窗口 catalog 改为对象存储里的只读文件；`host-smoke` 去掉对 Data Formulator 的检查 |
| Data Formulator 三个命令 | 数据台 | 下线 | 见 D4 |

## 4. 各 PR 说明

### W0 财务工具清单锁

- [ ] 依赖：无。
- [ ] 改动文件：新增 `tools/tool_inventory.py`、`tests/test_tool_inventory_lock.py`、`tests/fixtures/tool_inventory_40e357c.json`；修改 [cli.py:341](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/cli.py:341)，把建参数解析器的代码从 `main()` 抽成 `build_parser()`。
- [ ] 构建的变化：脚本从基线代码收集五类清单，写成快照。五类是 `foundry` 全部 CLI 子命令、[seat_rosters.json](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/resources/tool_contracts/seat_rosters.json) 的各席位工具和 `manager_only_commands`、四个 `*_tools.json` 的工具名、[method_skills.py:12](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/method_skills.py:12) 的技能与资源名、[shortcuts.json](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/resources/tool_contracts/shortcuts.json) 的快捷命令 ID。测试对比当前代码与快照，只允许删除写在 `ALLOWED_REMOVALS` 里的三个 Data Formulator 命令。
- [ ] 可见结果：删除任何一个月结工具，`pytest` 报出被删的名字。
- [ ] 验证，单元：在临时分支删掉 `finance-controls-run`，测试失败并列出该名；恢复后通过。
- [ ] 验证，实测：在基线上运行 `python tools/tool_inventory.py --check`，输出五类清单的数量，与快照一致。
- [ ] 验证，性能：不适用，测试耗时低于 2 秒。

### W0b 竞品对照评测台与基线

- [ ] 依赖：W0。
- [ ] 改动文件：新增 `tools/verify_positioning.py`、`tests/fixtures/positioning/`（含一份已知错 5 处的示例外部报告）、`docs/plans/positioning-baseline.md`；复用 [verify_finance_evals.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/tools/verify_finance_evals.py) 与 [benchmark_finance_baseline.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/tools/benchmark_finance_baseline.py)。
- [ ] 构建的变化：一条命令在示例数据上运行竞品对照文档第 6 节的六项指标：从导入到第一份带出处的差异解释的时间、可追溯比例、解释质量、第二个月的准备时间、外部报告复核的检出数、收费明细问题的检出数。每项记录测法、样本数、运行环境和提交号，结果追加到基线文档。基线在当前桌面版上测一次，之后每个阶段结束时再测。
- [ ] 可见结果：基线文档里有当前版本的六项数字，以及每项的测法。
- [ ] 验证，单元：脚本对缺少输入、评测失败、计时超限分别给出明确结果，不把失败记成零。
- [ ] 验证，实测：在基线提交上连续运行两次，可追溯比例和外部报告检出数两次相同；两次计时的差异写进基线文档。
- [ ] 验证，性能：完整运行一次不超过 30 分钟，不含真实模型的等待时间时不超过 5 分钟。

### W1 前端抽出纯 TS 模块

- [ ] 依赖：W0。
- [ ] 改动文件：把 `app/electron/reports/` 下的 `model.ts`、`readability.ts`、`format.ts`、`visuals.ts`、`visual-evidence.ts`、`dashboard-snapshot.ts` 移到 `app/src/lib/reports/`；把 `app/electron/ipc/contract.ts` 与 `app/electron/agent/` 里被前端引用的类型移到 `app/src/types/`；更新 [ReportEditor.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/ReportEditor.tsx)、`ReportVisualComposer.tsx`、`ReportVisualNode.ts`、`DraftEditor.tsx`、`readabilityLocation.ts`、`dashboardSnapshot.ts` 的引用；Electron 主进程改为从新位置引用。
- [ ] 构建的变化：`app/src` 不再有任何对 `app/electron` 的运行时引用。
- [ ] 可见结果：桌面版行为不变。
- [ ] 验证，单元：`npm test --prefix app` 与 `npm run build --prefix app` 通过；新增一条检查，`grep -r "electron/" app/src` 没有结果。
- [ ] 验证，实测：桌面版打开示例任务，编辑文稿并插入一张柱状图，导出 PDF，图和数字与基线一致。
- [ ] 验证，性能：前端构建产物体积与基线相差不超过 2%。

### W2 Python Web API

- [ ] 依赖：W0。
- [ ] 改动文件：新增 `foundry/web/`，含 `app.py`、`routes/tasks.py`、`routes/analysis.py`、`routes/finance.py`、`routes/billing.py`、`routes/files.py`、`deps.py`；[pyproject.toml](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/pyproject.toml) 增加 `web` 依赖组；新增 `tests/test_web_*.py`。
- [ ] 构建的变化：常驻 ASGI 服务在进程内调用现有 `AnalysisStore`、`FinanceStore`、`BillingDetailStore` 等，覆盖 [register.ts](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/electron/ipc/register.ts) 现有 77 个通道背后的全部命令，包括月结控制、调整、交易复核和套表滚动。上传走 `multipart/form-data`，下载走带鉴权的文件流。路径解析、`newestFirst()` 排序和 [source-locator.ts](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/electron/source-locator.ts) 的校验逻辑移到 Python。工作簿预览缓存改为按 `(sha256, sheet)` 的无状态缓存。存储仍是 `var/`，CLI 保留给运维和测试。
- [ ] 可见结果：用 `curl` 能完成新建任务、上传资料、运行分析、运行勾稽控制和导出文稿。
- [ ] 验证，单元：每个路由组一个测试文件，覆盖成功、参数错误和权限拒绝三类；全量 `pytest` 通过。
- [ ] 验证，实测：脚本通过 HTTP 跑完示例任务的参考路线，结果为勾稽 83 条、79 条相符、4 处差异，与 [README.md:24](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/README.md:24) 一致。
- [ ] 验证，性能：先在基线上测 `foundry analysis-state` 的 CLI 冷启动耗时，取 20 次中位数；`GET /api/tasks/{id}/analysis-state` 的中位数高于该值即失败。

### W3 对话服务改为浏览器可用

- [ ] 依赖：W2。
- [ ] 改动文件：[server.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/agent_server/server.py)、[endpoint_preflight.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/agent_server/endpoint_preflight.py)、`foundry/agent_server/providers.py`（新增）、`foundry/web/routes/agent.py`（新增）。
- [ ] 构建的变化：删除拒绝 `Origin` 请求头的判断，改用会话凭证和 CSRF 校验。`/api/children` 的事件流按任务和会话分开推送，不再广播给所有连接。模型密钥改由服务端加密保存，浏览器只传 `model_profile_id`。出站请求拦截回环、链路本地和内网地址，管理员可以加白名单。附件上传和 `requestId` 幂等改到服务端。
- [ ] 可见结果：浏览器直接连接对话接口，断线后按 `Last-Event-ID` 续传。
- [ ] 验证，单元：两个会话各自订阅，只收到自己的事件；`baseUrl` 指向 `169.254.169.254` 被拒绝；客户端带来的 `apiKey` 被忽略。
- [ ] 验证，实测：在示例任务里问“华东利润为什么低于预算”，回答带结果卡片，点数字能打开来源单元格。
- [ ] 验证，性能：首个流式字符的时间与桌面版基线相差不超过 300 毫秒，各测 10 次取中位数。

### W4 文稿渲染服务

- [ ] 依赖：W2。
- [ ] 改动文件：新增 `foundry/render/`，含 `report_html.py`、`pdf.py`、`docx_import.py`、`docx_export.py`、`dashboard_render.py`、`ocr_http.py`；修改 [dashboard_snapshot.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/dashboard_snapshot.py)、[report_visuals.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/report_visuals.py)；新增 `deploy/render.Dockerfile`。
- [ ] 构建的变化：把 [converters.ts](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/electron/reports/converters.ts)、[host.ts](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/electron/reports/host.ts)、`dashboard-print.ts`、`visual-raster.ts` 的功能移到 Python。PDF 打印、看板 PNG 截图和 SVG 转 PNG 由容器内不联网的 Headless Chromium 完成，内置 Noto Sans SC 和 IBM Plex Mono。本机 [ocr.ts](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/electron/reports/ocr.ts) 改为可选的服务端 OCR HTTP 适配器，未配置时保留现有提示。
- [ ] 可见结果：Word、PDF、HTML、Markdown、Excel 五种格式的导入导出在服务端完成。
- [ ] 验证，单元：五种格式各一份样例做往返测试，金额、负数红字和脚注保留。
- [ ] 验证，实测：示例任务导出管理版 PDF，与桌面版 PDF 逐页比对，页数相同，页眉“分析草稿·待复核”位置相同。
- [ ] 验证，性能：先测桌面版导出同一份 PDF 的耗时；服务端耗时超过其 2 倍即失败。

### W5 前端 WebBridge

- [ ] 依赖：W1、W2、W3、W4。
- [ ] 改动文件：[bridge.ts](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/bridge.ts)、[App.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/App.tsx)、`app/src/lib/webBridge.ts`（新增）、[Settings.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/Settings.tsx)、`app/src/views/analysis/BoardPresentation.tsx`、[native-cover.ts](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/components/boardui/foundations/native-cover.ts)、`app/vite.config.mts`。
- [ ] 构建的变化：保留 `Bridge` 的类型约定，底层改为 `fetch`、文件选择控件、浏览器下载和 `EventSource`。全屏汇报改用浏览器全屏接口。设置页去掉“在访达中显示”。偏好设置拆为个人偏好和任务级的 `skipped_steps`。
- [ ] 可见结果：在浏览器里打开 `http://localhost:5273`，全部页面可用。
- [ ] 验证，单元：`npm test --prefix app` 通过；Playwright 浏览器测试覆盖上传、下载、对话和全屏。
- [ ] 验证，实测：在浏览器里完整走一遍指南“跟着做”十二步，包括第 5 课的勾稽核对和第 12 课的滚动到下月，每步看到的数字与指南一致。
- [ ] 验证，性能：总览页首屏可交互时间与桌面版相差不超过 500 毫秒。
- [ ] 经理复核：文件选择和下载的交互改变了，合并前请经理试用。

### W6 删除桌面壳并交付单机容器

- [ ] 依赖：W5。
- [ ] 改动文件：删除 `app/electron/`、`app/electron-builder.yml`、`app/tsconfig.electron.json`、`app/signing/`、`app/scripts/build-foundry.mjs`、`app/scripts/build-formulator.mjs`、`app/scripts/gate-formulator.mjs`、`app/scripts/notarize-app.sh`、`app/scripts/check-packaged-*.cjs`、[launch_formulator.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/launch_formulator.py)、`formulator-plugin/`、`foundry/resources/formulator-plugin/`、[Formulator.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/Formulator.tsx) 和只针对桌面包的测试与脚本；修改 [cli.py:410](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/cli.py:410)、`app/package.json`、[ci.yml](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/.github/workflows/ci.yml)、`seat_rosters.json` 的 `period` 席位；新增 `deploy/web.Dockerfile`、`deploy/api.Dockerfile`、`deploy/compose.single.yml`。
- [ ] 构建的变化：交付三个 Linux 镜像，分别是静态前端、API 与对话服务、渲染服务。一条 `docker compose up` 即可在企业内网单机运行。保留字体构建脚本和 `pdfjs-dist`。
- [ ] 可见结果：仓库里没有 Electron 和 PyInstaller，CI 不再需要 macOS 机器。
- [ ] 验证，单元：清单锁测试只报告三个已允许删除的 Data Formulator 命令；全量测试通过。
- [ ] 验证，实测：在一台干净的 Linux 机器上 `docker compose up`，用浏览器跑通 W2 的参考路线，结果仍为 83、79、4。
- [ ] 验证，性能：记录三个镜像的体积和冷启动到可用的时间，冷启动超过 60 秒即失败。

### W7 月结结果包导入与月度分析

- [ ] 依赖：W2。
- [ ] 改动文件：新增 `foundry/period_result.py`；修改 [task.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/task.py)、[context.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/context.py)、[structure_proposal.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/structure_proposal.py)、[structure_snapshot.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/structure_snapshot.py)、[structure_templates.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/structure_templates.py)、[finance_model.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_model.py)、[evidence_labels.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/evidence_labels.py)、[dashboard_recompute.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/dashboard_recompute.py)；新增 `foundry/web/routes/period_results.py` 和测试。
- [ ] 构建的变化：一次导入登记一个 `PeriodResultWindow`，记录期间、截至日、币种、单位、结账状态（`external_closed`、`post_close_adjusted`、`preliminary_closed`）、来源系统和导入人。重新导入调整后的结果生成下一版窗口并指向上一版，旧版快照、运行和文稿不变。表结构识别新增 `basis_kind`，已结账的中文宽表利润表按确认的列角色直接展开。`workbook_health` 全部检查都运行，其中无缓存值公式、单元格错误值、缺少期间币种单位和借贷方向未定四类阻止导入，其余作为提示。快报导入时文稿证据等级最高为“初步”。窗口数据可以直接交给月结工具箱运行勾稽控制。期间结果归工作空间所有，单机阶段只有一个默认工作空间，存在 `var/period_results/`。任务增加 `kind`，取值 `monthly` 或 `topic`；首次导入某期间时自动创建该期间的月度分析。任务通过引用使用期间结果的快照，引用的快照进入会话的资料范围，现有的范围检查不变。现有任务迁移为 `topic`。
- [ ] 可见结果：上传示例 8 月套表，选择“已结账”，一步进入分析。
- [ ] 验证，单元：导入、重导出第 2 版、快报封顶证据等级、四类阻止项各有测试；同一期间只有一个月度分析；两个任务引用同一份快照时只存一份；清单锁测试通过。
- [ ] 验证，实测：导入示例 8 月套表后直接运行管理利润表和预算差异，数字与参考路线一致；在同一窗口上运行月结工具箱的勾稽，结果仍为 83、79、4。
- [ ] 验证，性能：先测基线上示例套表从添加到可计算的耗时；新导入超过其 1.5 倍即失败。

### W7b 分析主题字段、财务基数与经营分析闸门

- [ ] 依赖：W7。
- [ ] 改动文件：新增 `foundry/finance_basis.py` 和测试；修改 [analysis.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/analysis.py)（分析修订增加 `theme`）、[finance_service.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_service.py)（新增 `finance_basis` 集合与提议、确认接口，经营分析场景运行前检查闸门）、[collection_metrics.py:300](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/collection_metrics.py:300)（输入新增引用财务基数一种写法，财务类输入拒绝单元格引用和手填）、[finance_scenario_service.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_scenario_service.py)、[billing_detail.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/billing_detail.py)（收缴率运行检查闸门）、[finance_locators.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_locators.py)、[financial_evidence.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/financial_evidence.py)、[sample_reference.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/sample_reference.py)（示例参考路线先以“示例预置”确认财务基数）、`finance_tools.json` 与 `seat_rosters.json`（新增助手工具 `finance_basis_propose`、经理命令 `finance-basis-confirm`）、[method/cash/SKILL.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/method/cash/SKILL.md) 与 [method/FOUNDRY.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/method/FOUNDRY.md) 的说明、`foundry/web/routes/finance.py`。
- [ ] 构建的变化：分析修订保存时记录 `theme`，取值 `finance` 或 `operations`。财务引擎场景按类型固定归属，规则见信息架构文档第 5.4 节；旧数据按同一规则补写一次。新增财务基数记录，按工作空间、期间和期间结果版本保存，每一项指向财务分析里一次成功运行的行和列。分析师和助手可以提议，只有财务经理能确认。闸门在服务层执行：当前期间版本的财务基数没有确认时，运行或重算经营分析场景、保存主题为经营分析的分析、把经营分析卡片钉到看板，都返回 `FINANCE_BASIS_UNCONFIRMED`，并附带待确认的项和提议状态；导入收费明细、确认列和收缴率口径不受影响。财务类输入的清单固定在代码里，初始内容见信息架构文档第 5.3 节；这些输入只能写成 `{"basis": "revenue"}` 这样的引用，引擎解析到财务基数指向的运行结果，出处链一直追到原始单元格。同一版本内重新确认财务基数后，用旧基数算出的经营分析运行标记为“基于旧财务基数”。
- [ ] 可见结果：财务基数确认前，经营分析的任何运行都被拒绝并说明原因；确认后，回款健康的生死线点开来源，先显示财务基数，再显示管理利润表的行和原始单元格。
- [ ] 验证，单元：每种场景类型的 `theme` 归属；未确认时每个经营分析场景、收缴率运行、经营分析卡片钉板都被拒绝，数据准备动作不受影响；只有经理能确认，助手调用确认被拒绝；财务类输入写成单元格引用被拒绝；新版期间结果使财务基数变为“需要重新确认”并重新关闸；重新确认后旧运行带标记；清单锁测试只报告新增项。
- [ ] 验证，实测：在示例 8 月，确认财务基数前让助手做回款健康，助手收到拒绝并转去提议财务基数；经理确认后再跑，生死线、应收天数和隐含回款率与基线上用单元格引用跑出的结果逐位相同；示例参考路线仍跑通，勾稽结果为 83、79、4。
- [ ] 验证，性能：闸门检查和财务基数解析让回款健康运行时间增加不超过 10%。

### W7c 欠费账龄底表与小业主、关联方账龄

- [ ] 依赖：W7b。
- [ ] 改动文件：新增 `foundry/owner_aging.py` 和测试；修改 [billing_detail.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/billing_detail.py)（收缴率口径增加账龄分档方案和“个人”客户性质的取值）、[billing_drill.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/billing_drill.py)（下钻支持账龄分档）、[finance_scenarios.py:351](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_scenarios.py:351)（机构客户账龄增加客户维度）、`finance_tools.json` 与 `seat_rosters.json`（新增助手工具 `owner_aging_run`）、`foundry/web/routes/billing.py`。
- [ ] 构建的变化：在收费明细和发票台账上生成欠费账龄底表，不新增导入。底表按期间结果版本和统计日保存，记录对象类别、房产或客户、账单或发票、账龄分档、未收余额，以及所用的收费明细版本和收缴率口径版本；收费明细有到期日时一并记录。每个期间版本的底表都保留，不覆盖，W23 用它查账龄改动，W27 用它核对迁徙率。对象划分见信息架构文档第 5.5 节：客户性质为个人且产权归属不是关联方的算小业主，产权归属为关联方的单列。每张账单的未收余额等于应收净额减去统计日前已冲抵到该账单的实收，预收未冲抵的不减，作废和冲红剔除，与收缴率口径相同。账龄依据为账单的账期，默认按自然年度分为未到期、当年、上年、前年、更早，可选按 1–12、13–24、25–36、36 个月以上分档；分档方案和个人客户性质的取值由经理在收缴率口径里确认。结果按城市公司、项目、房产、账单汇总，给出欠费金额、欠费户数、户均欠费、3 年以上占比和头部欠费房产，可按房产类型、空间状态和收费项目切分。机构客户沿用现有 `receivables_aging`，增加客户维度。三类合计与财务基数里的应收账款账面余额对比，显示覆盖率和差额，账龄 1 年以上合计与套表报数对比。房产级和账单级结果只对财务经理和财务分析师返回。生成底表属于数据准备，只用业务明细，不受 W7b 的闸门约束；经营分析里的账龄页和与账面核对受闸门约束。
- [ ] 可见结果：经营分析 › 回款与应收 › 应收账龄有小业主、关联方、机构客户和“与账面核对”四个页签，小业主可以从城市公司一路点到某套房的某张账单。
- [ ] 验证，单元：财务基数未确认时底表可以生成，经营分析的账龄页被拒绝；按自然年度和按月数两种分档；部分冲抵、跨年冲抵、预收未冲抵、冲红各一例；关联方不进小业主；代收代缴不进账龄；每一层汇总等于下一层合计；只读查看者请求房产级被拒绝。
- [ ] 验证，实测：在示例约 12000 套房产上运行，往年欠费合计与收缴率运行里的期初往年欠费一致；南洋城开发商名下的空置房和车位出现在关联方页签，不在小业主页签；与账面核对页显示覆盖率和差额。
- [ ] 验证，性能：先测基线上同一份收费明细的收缴率运行耗时；账龄运行超过它的 1.5 倍即失败。

### W7d 坏账准备测算与计提政策

- [ ] 依赖：W7c。
- [ ] 改动文件：新增 `foundry/provision_matrix.py` 和测试；修改 [finance_service.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_service.py)（新增 `provision_policies` 集合与提议、确认接口，以及从测算结果提议管理调整的入口）、[finance_scenarios.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_scenarios.py) 与 [finance_scenario_service.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_scenario_service.py)（新增场景类型 `provision_matrix`，归财务分析）、[support-matrix.json](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/method/support-matrix.json)（新增 F13“账龄组合坏账测算”，三类证据状态均为未评估）、[method/financial-statements/SKILL.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/method/financial-statements/SKILL.md) 与 [method/accounting-basis.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/method/accounting-basis.md) 的说明、`finance_tools.json` 与 `seat_rosters.json`（新增助手工具 `provision_policy_propose`、经理命令 `provision-policy-confirm`）、`foundry/web/routes/finance.py`。
- [ ] 构建的变化：计提政策是一张按组合和账龄分档的比例表，组合为小业主、关联方、机构客户，每类用自己的分档。分析师和助手提议，财务经理确认，按生效期间保存版本；应用不提供默认比例。`provision_matrix` 场景读欠费账龄底表，每档余额乘以比例得到估算坏账准备，汇总到组合、城市公司和合计，金额用 Decimal，结果带“估算”证据标签。估算合计与月结结果里的账面坏账准备对比，显示差额和各档拨备覆盖率；财务基数确认后，账面数改为引用财务基数。政策分档与底表分档不一致时拒绝计算。页面提供“提议管理调整”和“起草补提分录”两个入口，分别进入现有的管理调整和月结工具箱的分录草稿，都不过账，都要经理确认。第一版只做账龄组合法，详见信息架构文档第 5.6 节。
- [ ] 可见结果：财务经理在财务分析 › 资产质量里看到按账龄组合估算的坏账准备、账面数和差额。
- [ ] 验证，单元：只有经理能确认计提政策，助手调用确认被拒绝；未确认政策时估算列为空并说明原因；分档不一致被拒绝；三个组合各一例的计算；结果带“估算”标签；提议的管理调整状态为待确认；清单锁测试只报告新增项。
- [ ] 验证，实测：在示例 8 月，用一份经理确认的测试比例表运行，各组合估算等于底表余额乘比例的手工结果；差额与套表坏账准备之差一致；从页面提议管理调整，管理利润表在经理确认后显示该调整。
- [ ] 验证，性能：在示例约 12000 套房产的底表上运行，耗时不超过 2 秒。

### W7e 标准导入模板、字段标准与数据问题记录

- [ ] 依赖：W7。
- [ ] 改动文件：新增 `foundry/import_schema.py`（字段定义）、`foundry/data_issues.py`、`foundry/web/routes/import_templates.py` 和测试；修改 [data_templates.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/data_templates.py)、[build_templates.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/tests/fixtures/templates/build_templates.py)、`foundry/resources/data_templates/`、[billing_detail.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/billing_detail.py)（标准列改为读字段定义，增加作废日期、减免日期等建议列）、[structure_proposal.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/structure_proposal.py)（识别模板编号和表头）、[test_templates.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/tests/test_templates.py)。
- [ ] 构建的变化：规则见 [2026-12-30-import-templates-and-data-issues.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/docs/plans/2026-12-30-import-templates-and-data-issues.md)。新增收费明细导出规格、往来调整清单和预算执行表三份模板，扩充合同台账；在管面积、人数和项目对照表沿用；应收发票与回款、收付款计划两份模板不在本 PR。预算执行表含经营预算、收缴预算和选填的实际执行三张表。经营预算按月展开成现有的预算长表；年初批复和年中调整存为 budget 情景的两个版本，预实差异用哪一版由经理选定，滚动预测存为 forecast 情景。模板文件、导入检查和页面字段说明都从同一份字段定义生成。模板导入和原文件导入走同一套检查，问题记录写明规则、级别、处数、金额、行号和影响的分析。系统不修改导入的数据。收费明细里出现业主姓名、电话或证件号列时停止导入，上传的文件立即删除，不保存。这是新增的检查，现在的程序不查这类列，并且把源文件原样存下来。检查只看列名，识别不了写在备注等其他列里的个人信息。
- [ ] 可见结果：通过接口下载合同台账模板，填好后导入，返回一份带行号的问题记录。
- [ ] 验证，单元：现有四份模板的旧版继续可以导入；列名改过、列顺序调换、多加一列各一例；空白和零分开统计；下拉选项以外的值保留原文并列为问题；示例行不计入；12 个月合计不等于全年时报出；缺少必填列时文件保存但相关分析不能运行；含姓名列的文件被拒绝，磁盘上不留副本；预算执行表的两个预算版本分开保存，互不覆盖；字段定义与模板表头不一致时测试失败；清单锁测试通过。
- [ ] 验证，实测：把示例三张收费明细的列名换成别名、调换列顺序后导入，收缴率与原文件导入逐分相同；把示例“01·年度预算总表”的营业收入合计填进经营预算表导入，1–8 月预算合计 344,487.0552 万元，与示例“09·预算执行分析”的 1–8 月预算相同，全年 527,999.9999 万元；导入示例合同台账，报出第 535 行年化合同额相差 154.33 万元、10 份合同的应收余额小于账单减实收共 142.69 万元、两个项目名各对应 2 份合同。
- [ ] 验证，性能：先测示例三张收费明细现在的导入耗时；加上检查后超过 1.5 倍即失败。合同台账 600 行检查不超过 2 秒。
- [ ] 经理复核：必填列、下拉选项和问题级别由经理确认。含个人信息列时是停止导入还是去掉该列后导入，也由经理确认。

### W7f 收费明细容量：1,000 万行上限与计算内存限制

- [ ] 依赖：W7e。
- [ ] 改动文件：[billing_detail.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/billing_detail.py)（`MAX_DETAIL_ROWS` 和超限提示）、[duckdb_offline.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/duckdb_offline.py)（连接可以设置内存上限和临时目录）和测试。
- [ ] 构建的变化：收费明细导出规格要求导出 5 年以上的历史。按示例的账单密度，约 4.7 万套房产的公司 5 年应收就超过现在每张明细表 500 万行的上限，会被拒绝导入。本 PR 把上限提高到 1,000 万行。收费明细的导入、收缴率和下钻查询给 DuckDB 限 1.5 GB 内存，允许在任务目录下写临时文件，用完删除；W7c 的账龄查询用同一个连接设置。超过 1,000 万行仍然拒绝，提示按城市公司分开导入。计算结果不变。分片存储、未变年份复用、跨城市公司合并和进程级的强制结束留在 W11。
- [ ] 可见结果：应收约 975 万行的 5 年明细可以在单机容器里导入并算出收缴率。
- [ ] 验证，单元：第 10,000,001 行被拒绝并提示按城市公司分开导入；查询超过内存上限时返回明确错误；临时文件在成功和失败后都被删除；示例的收缴率结果逐分不变；清单锁测试通过。
- [ ] 验证，实测：用应收、实收各约 500 万行和各约 1,000 万行的 60 个月合成明细导入并跑综合收缴率，前者与基线逐分相同，后者与放宽上限的基线程序逐分相同。
- [ ] 验证，性能：2026-12-30 在开发机上试测，机器有 10 个 CPU 和 24 GB 内存，明细由示例复制放大。应收 488 万行、实收 427 万行时，不限内存约 12 秒、进程峰值 3.9 GB，限 1.5 GB 后约 10 秒、峰值 2.1 GB，应收、已收和收缴率相同，其余字段没有逐项比对。应收 975 万行、实收 853 万行时，限 1.5 GB 约 30 秒、峰值 2.2 GB。合并条件：同一台机器上进程峰值不超过 2.5 GB，耗时不超过上述试测值的 1.5 倍。

### W8a 菜单原型、路由壳与菜单注册表

- [ ] 依赖：W5。
- [ ] 改动文件：新增 `app/src/nav/menu.ts`、`app/src/nav/routes.tsx`、`app/src/nav/ContextBar.tsx`、`app/src/nav/AssistantPanel.tsx`、`app/src/nav/menu.test.ts`、`docs/prototypes/web-ia/`；修改 [Shell.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/components/Shell.tsx)、[FoundrySidebar.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/components/FoundrySidebar.tsx)、[FoundryCommandPalette.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/components/FoundryCommandPalette.tsx)、[App.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/App.tsx)。
- [ ] 构建的变化：先做一个用示例数据的可点击原型，包含信息架构文档第 3 节的三个候选结构，经理试用后定稿。定稿后把菜单写成注册表，每个节点记录路径、标题、图标、可见角色和它提供的工具名。应用改为 URL 路由，取代 [Shell.tsx:5](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/components/Shell.tsx:5) 的 `Screen` 枚举。左栏按五组九项显示，财务分析排在经营分析前面，顶栏加工作空间、期间和专题上下文条，右侧助手面板在所有页面可用。本 PR 只搭壳，各一级菜单先挂现有页面。
- [ ] 可见结果：打开 `/w/default/p/2026-08/ops` 等链接能直接到达对应页面；刷新后停在原处。
- [ ] 验证，单元：`menu.test.ts` 把注册表里的工具名与 W0 的清单快照对比，每个只限经理的命令和每个快捷命令都要有菜单入口，只供助手使用的工具须显式标记；每个菜单路径都能渲染。
- [ ] 验证，实测：经理用原型完成四个任务，分别是找到 8 月收入对预算的差异、找到华东城市公司的收缴率、打开 8 月勾稽差异、找到上月已发布的经营月报；记录每个任务的点击次数，三个候选结构各做一遍。
- [ ] 验证，性能：菜单间跳转到页面可交互不超过 300 毫秒。
- [ ] 经理复核：原型试用和定稿都需要经理确认。

### W8b 首页与汇报

- [ ] 依赖：W7b、W8a。
- [ ] 改动文件：新增 `app/src/views/home/`、`app/src/views/reports/`；改造或拆分 [Overview.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/Overview.tsx)、[Cockpit.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/cockpit/Cockpit.tsx)、[Deliverables.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/Deliverables.tsx)、[LibraryPanel.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/LibraryPanel.tsx)、[Dashboard.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/Dashboard.tsx)、`ReportEditor.tsx`、`ReportReviewPanel.tsx`、`CompletionRecoveriesPanel.tsx`、`BoardPresentation.tsx`、`MonthBrief.tsx`；修改 [overview.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/overview.py)、[month_brief.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/month_brief.py)、[steps.ts](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/steps.ts)。
- [ ] 构建的变化：首页显示我的待办、本期进度、本月三句话、关键数字和团队动态。本期进度是四项，顺序固定：导入、财务分析、经营分析、汇报，完成规则见信息架构文档第 6.2 节。财务分析一项以财务基数已确认为完成；经营分析一项在财务基数未确认时显示“等待财务基数”，不能开始；财务经理的待办里出现“确认本期财务基数”。每项有负责人，点击跳到对应菜单。删除 [steps.ts:106](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/steps.ts:106) 的“未经月结勾稽”横幅，核对状态以中性文字显示，例如“未运行核对”或“核对有 4 处差异”。待办和本月三句话的第 3 句同时列出导入待办、待审批事项和月结工具箱里未处理的差异。汇报收拢看板、文稿、导出与写回 Excel、外部报告复核和归档与版本；成果库并入归档与版本。看板分财务、经营两区，财务区在上；一页纸、报告模板和本月三句话都按先财务后经营排列，见信息架构文档第 9 节。首页和汇报在手机和平板上只读可用：首页、看板汇报模式和已发布文稿按窄屏重排，数字仍可点开出处；分析页面在窄屏显示“请在电脑上打开”。
- [ ] 可见结果：打开应用先看到自己的待办；不运行勾稽也能直接出汇报。
- [ ] 验证，单元：本期进度四项的状态规则，包括财务基数未确认时经营分析一项为“等待财务基数”；`month_brief` 的第 3 句在有未处理差异时列出差异；归档与版本列出现有成果库的全部条目；看板和一页纸的卡片顺序为先财务后经营。
- [ ] 验证，实测：在 390px 宽的手机视口打开首页、汇报模式和一份已发布文稿，内容不横向溢出，点一个数字能看到出处。路线一，导入示例 8 月结果后直接在汇报里导出一页纸，全程没有警告横幅。路线二，在月结工具箱运行勾稽并处置 4 处差异后，首页显示“核对有 4 处差异，已处置 4 处”。
- [ ] 验证，性能：先测基线总览页首屏可交互时间；首页超过它即失败。
- [ ] 经理复核：合并前请经理试用。

### W8c 财务分析

- [ ] 依赖：W7d、W8a。
- [ ] 改动文件：新增 `app/src/views/fin/`；从 [Analysis.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/Analysis.tsx) 拆出第 2 步口径和第 4 步的管理损益、预算差异、报表部分；移动 [ScopePanel.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/ScopePanel.tsx)、`AccountMapEditor.tsx`、`MaterialityFields.tsx`、`FinanceWorkbench.tsx`、[FinanceAdjustmentPanel.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/FinanceAdjustmentPanel.tsx)、`FinanceChartPanel.tsx`、`RequirementsPanel.tsx`、`BusinessResultView.tsx`、`AnalysisEditor.tsx`、`RunPanel.tsx`、`RevisionDiff.tsx`；新增 `app/src/views/fin/FinanceBasisPage.tsx`；修改 [steps.ts](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/steps.ts)，让 `resultStep` 读 `theme` 字段。
- [ ] 构建的变化：财务分析按信息架构文档第 6.1 节组织，依次是财务概览、口径与映射、管理损益、预算与差异、报表与比率、资产质量、财务基数、自定义分析，默认读当前期间的月度分析。财务基数页列出每一项的数值、来源运行、提议人、确认人和被哪些经营分析引用，经理在这里确认。资产质量有坏账准备测算和计提政策两页，计提政策页按组合列出分档和比例，显示提议人、确认人和生效期间。自定义分析只列 `theme` 为 `finance` 的分析，新建时默认这个主题。财务概览只读已有运行，不触发重算；它列出本期金额最大的五项预实差异及其价量拆分，每项能点出处，并有“为什么”按钮，在助手面板里基于这次运行起草带引用的解释。
- [ ] 可见结果：财务经理在财务分析里从口径一路做到确认财务基数，不需要离开这个菜单。
- [ ] 验证，单元：每个三级菜单的空状态和有数据状态；应收账龄、13 周现金、驱动预测和三表联动的运行不出现在财务分析里。
- [ ] 验证，实测：在示例 8 月打开管理利润表和预实差异，数字与现有第 4 步一致；在财务基数页提议并确认营业收入、毛利率、费用率和应收账款四项，每项能点回原始单元格；财务基数确认前，资产质量页也能打开并算出估算坏账准备。
- [ ] 验证，性能：二级菜单切换到可交互不超过 300 毫秒。
- [ ] 经理复核：合并前请经理试用。

### W8d 经营分析

- [ ] 依赖：W7c、W8c。
- [ ] 改动文件：新增 `app/src/views/ops/`；从 [Analysis.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/Analysis.tsx) 拆出第 5 步，并接收第 4 步里的应收账龄、13 周现金、驱动预测和三表联动；移动 `CollectionHealthView.tsx`、`BillingPanel.tsx`、`BillingDrill.tsx`、`ContractToCashPanel.tsx`、`ContractToCashView.tsx`、`ScenarioCard.tsx`、`WhatIfCards.tsx`；新增 `app/src/views/ops/FinanceBasisGate.tsx`、`app/src/views/ops/AgingPage.tsx`。
- [ ] 构建的变化：经营分析按信息架构文档第 6.1 节组织，依次是经营概览、回款与应收、收费与收缴、合同到收款、经营规模、现金与预测、目标与情景、自定义分析。当前期间版本的财务基数未确认时，所有经营分析页显示等待页，列出待确认的项、提议人和待确认的经理；经理看到“去确认”，分析师看到“去提议”；上一版本或上一期间的结果可以切换查看。应收账龄页有小业主、关联方、机构客户和与账面核对四个页签。经营规模单独成页，读回款健康运行里的面积、续约和人均各行。用旧财务基数算出的结果标“基于旧财务基数”，提供“按新财务基数重算”。
- [ ] 可见结果：财务基数确认前，经营分析只显示等待页；确认后，高管点“经营分析 › 收费与收缴 › 收缴率”直接看到本期收缴率。
- [ ] 验证，单元：每个三级菜单的空状态和有数据状态；等待页对经理和分析师显示不同按钮；只读查看者在应收账龄页只看到项目级。
- [ ] 验证，实测：在示例 8 月，确认财务基数前打开经营分析看到等待页；在 W8c 确认后，分别打开回款健康、应收账龄、收缴率、合同到收款和 13 周现金，数字与现有第 4、5 步一致；小业主账龄能点到账单。
- [ ] 验证，性能：二级菜单切换到可交互不超过 300 毫秒。
- [ ] 经理复核：合并前请经理试用。

### W8e 专题、数据、月结工具箱、方法库、个人设置与指南

- [ ] 依赖：W7、W8a。
- [ ] 改动文件：新增 `app/src/views/topics/`、`app/src/views/data/`、`app/src/views/close/`、`app/src/views/library/`、`app/src/views/me/`；拆分 [Workspace.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/components/Workspace.tsx) 的任务列表；移动 `MaterialsFileList.tsx`、[StructurePanel.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/StructurePanel.tsx)、`StructureProposalCard.tsx`、`SourceRefreshPanel.tsx`、`ReadinessPanel.tsx`、`FinanceBackgroundPanel.tsx`、[MonthCloseControlCenter.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/MonthCloseControlCenter.tsx)、[ControlsPanel.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/ControlsPanel.tsx)、`TieOutForm.tsx`、[RollforwardPanel.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/RollforwardPanel.tsx)、`FormulaHealthPanel.tsx`、`Methods.tsx`；把 [Tasks.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/Tasks.tsx)、[TaskDetail.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/TaskDetail.tsx)、[Workbench.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/Workbench.tsx) 整理为月结工具箱 › 旧版期间流程；拆分 [Settings.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/Settings.tsx)；重写 [articles.ts](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/guide/articles.ts) 与 `GuideHub.tsx`；修改 `shortcuts.json` 的分组名。
- [ ] 构建的变化：专题页有概要、资料、财务分析、经营分析、文稿五个页签，专题里的运行、图表和看板卡片可以“发布到期间”，发布后出现在主题页和期间看板。数据、月结工具箱和方法库按信息架构文档第 6.1 节组织。月结工具箱有八个二级菜单：核对状态、勾稽控制、差异处置、对账、分录与交易复核、滚动到下月、公式体检、旧版期间流程。“对账”和“分录”两页把 `bank-rec`、`subledger-rec`、`intercompany-rec`、`accrual-je`、`depreciation-je` 五个快捷命令做成入口，点击后在助手面板里发起，结果回到本页。快捷命令分组从“月结”改为“月结工具箱”。设置拆为个人设置；模型与存储部分在 W14 移入管理。指南按新菜单重写，先讲财务分析再讲经营分析，保留勾稽和滚动的课程。
- [ ] 可见结果：全部月结功能都能从“月结工具箱”一个入口找到；专题结论能发布到当期。
- [ ] 验证，单元：菜单注册表测试覆盖全部月结工具；指南文章里的“适用位置”都能在注册表里找到；发布到期间后原记录不变、发布记录带发布人。
- [ ] 验证，实测：按新指南走一遍华宸物业 8 月，在月结工具箱里运行勾稽得到 83、79、4，在“滚动到下月”生成 9 月套表副本并下载，在“对账”发起一次银行对账；新建“华东利润”专题，把一张图发布到期间，期间看板出现该图。
- [ ] 验证，性能：与基线勾稽页加载时间相差不超过 10%。
- [ ] 经理复核：合并前请经理试用。

### W8f 模板下载、数据问题清单与跨表核对

- [ ] 依赖：W7e、W8e。
- [ ] 改动文件：新增 `app/src/views/data/TemplatesPage.tsx`、`app/src/views/data/DataIssuesPage.tsx` 和测试；修改 `foundry/data_issues.py`（逐期对比、接受，以及读取项目对照表和勾稽控制的结果）、`foundry/web/routes/import_templates.py`、`finance_tools.json` 与 `seat_rosters.json`（助手工具 `data_issues_read`、`data_issue_draft_note`，经理命令 `data-issue-accept`）、[articles.ts](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/guide/articles.ts) 的资料准备清单一文。
- [ ] 构建的变化：资料准备页列出每份模板的用途、必填列和缺少时的影响，提供空白版和预填版；预填城市公司和已确认的标准项目编号。数据问题页按表、级别和负责部门筛选，显示处数、金额、所在行和影响的分析，可以导出 Excel。新版本导入后，按规则和行键与上一版对比，分为已消失、仍存在和新出现。经理可以接受问题并写明原因，助手只能归纳和起草说明。跨表核对不另做一套：项目能否对应，读现有项目对照表的未匹配个数和金额；金额是否一致，读月结工具箱的勾稽结果。清单只显示这两处的结果并链接过去。指南里“不用先改成固定模板”一段改为“推荐用模板，已有台账也可以直接导入”。
- [ ] 可见结果：下载合同台账模板、填写、导入，在数据问题页看到哪几行有问题；把清单导出发给合同管理部；更正后再导入，已改的问题显示“已消失”。
- [ ] 验证，单元：接受问题必须有原因，助手不能接受；行的顺序变化不会让旧问题变成新问题；预填版只含当前成员有权看到的组织；房产级问题对组织管理员和只读查看者隐藏；导出的清单不含业主信息。
- [ ] 验证，实测：导入示例合同台账和收费明细，清单列出海口城市公司的合同台账和收费明细各有 6 个项目未对应，数字与项目对照表页相同。示例的两套数据是分别合成的，没有预置对应关系，所以只验证联动：在项目对照表里把一对项目对应并由经理确认后，清单上两边各减 1；改正第 535 行的年化合同额再导入，该问题显示“已消失”，其余不变。
- [ ] 验证，性能：示例台账和收费明细的问题清单首次打开不超过 2 秒。
- [ ] 经理复核：合并前请经理用公司自己的一份台账试用。

### W9 Excel 加载项接入 Web 后端

- [ ] 依赖：W6。
- [ ] 改动文件：[excel_bridge.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/excel_bridge.py)、`excel-addin/manifest.xml`、`foundry/web/routes/excel_bridge.py`（新增）；删除重复的 `foundry/resources/excel-addin/`。
- [ ] 构建的变化：加载项的接口挂到生产 HTTPS 服务上，使用同一套登录，去掉 `localhost:8765` 和自签证书。
- [ ] 可见结果：在 Excel 里打开加载项，读取任务结果。
- [ ] 验证，单元：现有 Excel 桥接测试改为调用新路由并通过。
- [ ] 验证，实测：在 Excel 网页版加载清单，读取示例任务的管理利润表。
- [ ] 验证，性能：不适用。

### W10a PostgreSQL 承载任务、会话、作业和对话

- [ ] 依赖：W6。
- [ ] 改动文件：新增 `foundry/db/`（连接、迁移、仓储）、`migrations/`；修改 [task.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/task.py)、[context.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/context.py)、[analysis_jobs.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/analysis_jobs.py)、[server.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/agent_server/server.py)、[subagents.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/agent_server/subagents.py)；新增 `tools/migrate_var_to_pg.py`。
- [ ] 构建的变化：任务、会话、上下文版本、作业和对话事件写入 PostgreSQL，启用按租户的行级安全。去掉全局 `current-task` 指针和全局 `.sessions.lock`。对话事件改为追加写入，并通过 Redis 推送和续传。迁移工具把桌面用户已有的 `var/` 目录导入服务端。
- [ ] 可见结果：两个 API 实例同时服务，任意一个都能续上对方的对话。
- [ ] 验证，单元：会话查找不再扫描目录；两个实例并发登记会话不丢数据。
- [ ] 验证，实测：把一份桌面版 `var/` 迁入服务端，打开历史任务，对话、运行和文稿完整。
- [ ] 验证，性能：基线上测 `resolve_context` 在 200 个任务下的耗时；新实现 p95 高于基线即失败。

### W10b PostgreSQL 承载分析与财务记录

- [ ] 依赖：W10a。
- [ ] 改动文件：[analysis.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/analysis.py)、[finance_service.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_service.py)、[finance_files.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_files.py)、[billing_detail.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/billing_detail.py)、`foundry/db/` 与迁移；扩展 `tools/migrate_var_to_pg.py`。
- [ ] 构建的变化：数据集元信息、修订、运行、文稿、要求、方法，以及 `FinanceStore` 的全部集合写入 PostgreSQL。全部集合包括 `controls`、`control_runs`、`control_dispositions`、`control_settings`、`control_findings`、`adjustments`、`transaction_reviews`、`rollforward_plans` 和 `rollforward_runs`。序号由数据库原子分配，重复上传由唯一索引拦截。记录仍保留 `_integrity_hash`。
- [ ] 可见结果：功能不变，多个实例并发写同一任务不再冲突。
- [ ] 验证，单元：全量 `pytest` 在 PostgreSQL 后端通过；20 个并发请求向同一任务写运行记录，序号连续不重复。
- [ ] 验证，实测：在服务端跑参考路线，结果为 83、79、4；处置 4 处差异后刷新，处置记录和复核人都在。
- [ ] 验证，性能：基线上测示例任务 `AnalysisStore.state()` 的耗时；新实现 p95 高于基线即失败。

### W10c 模板架迁到工作空间级

- [ ] 依赖：W10a。
- [ ] 改动文件：[structure_templates.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/structure_templates.py)、[master_map_templates.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/master_map_templates.py)、[workbook_rollforward.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/workbook_rollforward.py) 的模板部分、`finance_service.py` 的科目映射部分。
- [ ] 构建的变化：表结构模板、项目对照表模板、滚动模板和科目映射按工作空间保存，示例任务的模板继续单独存放。科目映射从任务级提升为工作空间级，下月看板结转不再因为找不到映射而拒绝重算。
- [ ] 可见结果：同事 A 在 8 月确认的表结构，同事 B 在 9 月导入同形状的表时直接套用。
- [ ] 验证，单元：模板权重调整是单条原子语句；示例模板不会套到真实任务。
- [ ] 验证，实测：用两个账号分别导入 8 月和 9 月示例套表，第二次没有出现确认卡片。
- [ ] 验证，性能：模板匹配耗时与基线相差不超过 20%。

### W11 对象存储、Parquet 快照与 DuckDB 计算服务

- [ ] 依赖：W10b、W7f。
- [ ] 改动文件：新增 `foundry/blobstore.py`、`foundry/compute/`；修改 [analysis_data.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/analysis_data.py)、[analysis_sql.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/analysis_sql.py)、[billing_detail.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/billing_detail.py)、[duckdb_offline.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/duckdb_offline.py)、[workbook_preview.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/workbook_preview.py)。
- [ ] 构建的变化：原始文件按内容哈希存入对象存储，入库时另写一份保留 `DECIMAL(38, s)` 的 Parquet。收费明细中应收按账期年份、实收按收款日期年份，写成带 `_file`、`_line` 的 Parquet 分片，账单级“第几个文件第几行”的出处不变；重新导入时，内容哈希相同的年份直接复用，不再存一遍。单张明细表 1,000 万行的上限和 DuckDB 的内存限制已在 W7f 完成；更大的集团按城市公司分表，集团收缴率由各城市金额相加后再计算。计算服务每次查询新开内存 DuckDB，从本机只读缓存读 Parquet。SQL 查询限 256 MB 内存和 60 秒，收费明细沿用 W7f 的 1.5 GB 限制，进程峰值限 2.5 GB，限时 120 秒，超限由进程监督强制结束。浏览器上传下载走预签名地址。
- [ ] 可见结果：多个用户同时跑收缴率互不等待。
- [ ] 验证，单元：Parquet 往返后 `data_hash` 不变；超限查询被终止并返回明确错误；只改一个年份再导入时，只新增一个分片；两个城市相加的收缴率等于合并计算的结果。
- [ ] 验证，实测：用应收、实收各约 500 万行和各约 1,000 万行的 60 个月合成明细跑综合收缴率，前者与基线逐分相同，后者与放宽上限的基线程序逐分相同，下钻到账单显示原始文件和行号。
- [ ] 验证，性能：试测数字见 W7f。Parquet 分片的新实现在同一台机器上耗时超过 W7f 合并后实测值的 1.5 倍，或进程峰值超过 2.5 GB，即失败。

### W12 Linux 脚本沙箱与作业租约

- [ ] 依赖：W10a。
- [ ] 改动文件：[runner.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/runner.py)、[runner_entry.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/runner_entry.py)、[analysis_jobs.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/analysis_jobs.py)、新增 `deploy/sandbox/`。
- [ ] 构建的变化：脚本在 gVisor 或 nsjail 中运行，没有网络，输入只读，输出目录为 16 MB 的内存盘，内存上限 512 MB，禁止创建子进程。启动自检改读 `/proc/self/status`。后台作业每 5 秒续租，过期由清理任务结束，不再调用 `/bin/ps`。
- [ ] 可见结果：Linux 上可以运行分析脚本，不再提示“仅支持 macOS”。
- [ ] 验证，单元：脚本尝试联网、创建子进程和写超过 16 MB 时都失败并给出原因。
- [ ] 验证，实测：在示例任务里让助手运行一段 Python 账龄脚本，产物归档并可下载。
- [ ] 验证，性能：基线上测 macOS 沙箱空脚本的启动耗时；Linux 沙箱超过 1 秒即失败。

### W13 旧版期间流程迁到服务端

- [ ] 依赖：W10a、W11。
- [ ] 改动文件：[window.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/window.py)、`catalog.py`、`caliber.py`、`brief.py`、`workpaper.py`、`query.py`、`questions.py`、`references.py`、`sheet.py`、`probe.py`、`harness.py`、`host_profile.py`、[locking.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/locking.py)、`foundry/web/routes/legacy_period.py`（新增）。
- [ ] 构建的变化：窗口状态写入 PostgreSQL，生命周期锁改为数据库咨询锁。锁定后的 `catalog.duckdb` 存为对象存储里的只读文件，按需缓存到计算服务。全局 `current` 指针改为按用户记录。
- [ ] 可见结果：旧版期间流程的开窗、导入、锁定、出稿、追问在 Web 上可用。
- [ ] 验证，单元：现有 `test_window_concurrency.py`、`test_period_runtime.py`、`test_query.py`、`test_brief.py`、`test_workpaper.py` 在新后端通过。
- [ ] 验证，实测：在 Web 上开一个旧版窗口，导入、锁定、出简报，再用追问查询锁定 catalog，数字与桌面版一致。
- [ ] 验证，性能：`query-locked` 耗时与桌面版相差不超过 30%。

### W14 登录、角色权限、身份戳与审计

- [ ] 依赖：W10b、W10c。
- [ ] 改动文件：新增 `foundry/auth/`、`foundry/audit.py`；修改 [finance_service.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_service.py)、[analysis.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/analysis.py)、[billing_detail.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/billing_detail.py)、[month_brief.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/month_brief.py)、[structure_records.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/structure_records.py)、[dispatcher.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/agent_server/dispatcher.py)、`Settings.tsx` 与 `Preferences.tsx`、`app/src/nav/menu.ts`，新增 `app/src/views/admin/`。
- [ ] 构建的变化：接入 OIDC 登录，建立组织、工作空间和成员。角色为组织管理员、财务经理、财务分析师和只读查看者。每条写入记录带服务端生成的身份戳，区分人和助手会话。所有确认、追认、认可、处置复核和发布动作要求操作者是人且角色为财务经理。补上四处缺失的服务层检查，分别是管理调整确认、`professional_judgment` 背景保存、文稿审核状态变更和本月三句话改写。月结工具箱的第二人复核按用户 ID 判断。状态变化写入哈希链审计表。删除本机署名切换。增加按组织的数据权限：成员可以限定在一个或多个城市公司或项目，限定后查询、下钻、看板、导出和助手能读到的数据都只包含这些组织，汇总行按可见范围重算并标注“仅含你可见的组织”。菜单注册表按信息架构文档第 7 节的角色可见性生效，按钮不可用时写明需要的角色。财务基数的确认纳入经理专属动作，记录确认人身份戳。新增“管理”一级菜单，包含成员与角色、审批策略、审计日志、模型与推理服务、集成、存储与保留；原设置页的模型与存储部分移到这里。
- [ ] 可见结果：分析师能运行勾稽并提出差异类型，只有经理能确认控制和处置差异；只读查看者登录后只看到首页、财务分析、经营分析和汇报四个菜单；限定在华东城市公司的成员看不到其他城市公司的收缴率和账单。
- [ ] 验证，单元：权限矩阵每格一个测试；助手会话调用任何确认接口都被拒绝；同一用户既提交又复核同一处置被拒绝。
- [ ] 验证，实测：分析师账号导入并运行勾稽，经理账号处置 4 处差异，审计日志显示两人各自的操作和时间。
- [ ] 验证，性能：鉴权中间件让接口 p95 增加不超过 10 毫秒。
- [ ] 经理复核：登录和权限会改变每个人的操作范围，合并前请经理确认权限矩阵。

### W15 实时推送、乐观并发与看板卡片级操作

- [ ] 依赖：W14。
- [ ] 改动文件：`foundry/web/routes/events.py`（新增）、[dashboards.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/dashboards.py)、[dashboard_recompute.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/dashboard_recompute.py)、`finance_service.py`、`billing_detail.py`、[Dashboard.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/Dashboard.tsx)、`Analysis.tsx`、[ScopePanel.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/ScopePanel.tsx)、[StructurePanel.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/StructurePanel.tsx)、`BillingPanel.tsx`、`ControlsPanel.tsx`。
- [ ] 构建的变化：任务级事件流替代 5 秒和 8 秒轮询。范围、收缴率口径、表结构确认和勾稽控制设置要求带版本号，冲突返回差异。收缴率口径允许多份待确认提案并存。看板拆成提议、钉上、排序、认可等卡片级接口。看板重算只在新窗口封存时由服务端触发一次。
- [ ] 可见结果：经理认可一张卡片，其他人的页面立刻更新。
- [ ] 验证，单元：两人同时保存范围，后到者收到 409 和字段差异；五个浏览器同时打开看板，重算作业只有一个。
- [ ] 验证，实测：两个账号同时改看板，分析师钉卡片、经理认可另一张卡片，两边都成功。
- [ ] 验证，性能：事件从写入到另一个浏览器显示的延迟 p95 不超过 1 秒。
- [ ] 经理复核：协作交互变了，合并前请经理试用。

### W16 私有与共享对话线程

- [ ] 依赖：W3、W14。
- [ ] 改动文件：[ConversationPane.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/conversation/ConversationPane.tsx) 与同目录组件、`app/src/nav/AssistantPanel.tsx`、[answer_cards.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/answer_cards.py)、`dispatcher.py`、[tool_contracts.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/tool_contracts.py)。
- [ ] 构建的变化：右侧助手面板顶部增加线程切换。每个任务可以有私有线程和多条共享线程；在主题页打开时任务是本期月度分析，在专题页打开时是该专题。私有线程里的运行默认只有本人可见，点“发布到任务”后才进入团队视图。共享线程显示每条提问的作者，同一时间只跑一轮，只有提问人或经理能引导和停止。只读查看者的线程只能查询已认可的看板和已发布的文稿。月结工具箱里的助手工具对分析师和经理开放，对只读查看者关闭。
- [ ] 可见结果：分析师在私有线程里试算，不影响同事的结果列表。
- [ ] 验证，单元：只读查看者的会话看不到 `finance_controls_run`；共享线程的第二轮在第一轮结束前排队。
- [ ] 验证，实测：两个账号在同一共享线程提问，回答按顺序出现，作者正确。
- [ ] 验证，性能：不适用。
- [ ] 经理复核：对话交互变了，合并前请经理试用。

### W17 文稿分章节协同与审阅签发

- [ ] 依赖：W14、W15。
- [ ] 改动文件：[report_documents.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/report_documents.py)、[report_projection.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/report_projection.py)、`analysis.py` 的 `save_draft`、[ReportEditor.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/ReportEditor.tsx)、[workingCopy.ts](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/analysis/workingCopy.ts)、`DraftEditor.tsx`。
- [ ] 构建的变化：文稿节点加稳定的 `block_id`，按标题分章节。进入编辑时领取 60 秒自动续期的章节租约，其他人可以同时编辑别的章节。工作草稿存服务端。生成修订版时校验上一版 ID，跨章节的并发修改自动合并。Markdown 投影、事实占位符和证据标签的服务端流程不变。评论、复核和发布改为独立接口，绑定到不可变修订的内容哈希。发布状态与归档状态分开。
- [ ] 可见结果：两位分析师同时写利润章节和现金章节，经理对最终修订签发。
- [ ] 验证，单元：旧版文稿迁移到 `schema_version: 2` 后 Markdown 投影逐字相同；基于旧修订提交返回 409。
- [ ] 验证，实测：两个账号分别编辑两个章节，生成修订后两处修改都在；经理签发后导出的 PDF 没有“分析草稿·待复核”。
- [ ] 验证，性能：基线上测示例文稿 `save_draft` 的耗时；生成修订超过其 1.3 倍即失败。
- [ ] 经理复核：编辑和签发交互变了，合并前请经理试用。

### W18 Univer 只读查看器与受控自助作图

- [ ] 依赖：W5。
- [ ] 改动文件：[WorkbookPreviewPane.tsx](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/src/views/WorkbookPreviewPane.tsx)、[workbook_preview.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/workbook_preview.py)、新增 `app/src/views/analysis/ChartExplorer.tsx`、`app/package.json`、[check-packaged-bundle.cjs](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/app/scripts/check-packaged-bundle.cjs) 的替代检查（W6 后位于 CI 脚本）。
- [ ] 构建的变化：后端把工作簿转换成 Univer 的 `IWorkbookData`，单元格值使用归档缓存值，不在浏览器重算公式。前端用开源 `@univerjs/sheets` 只读展示，支持冻结窗格、框选求和和表内搜索。点数字溯源时切换到对应工作表并高亮单元格，单元格检查栏继续显示公式、缓存值和 XML 原值。旧检查里禁止 `@univerjs` 的规则改为只禁止 `@univerjs-pro` 和 `dsh-univer-*`。另加一个纯前端的字段拖拽作图面板，数据来自后端只读查询，钉到看板时保存为正式的分析修订和运行。
- [ ] 可见结果：几百列的宽表可以连续滚动，点数字直接定位。
- [ ] 验证，单元：合并单元格、数字格式和长整数在 `IWorkbookData` 中保留；查看器处于只读状态时写入被拒绝。
- [ ] 验证，实测：从文稿里点“11·城市公司明细表”的一个金额，查看器定位到对应单元格，检查栏的 XML 原值与现有查看器一致。
- [ ] 验证，性能：打开 200 列乘 5000 行的工作表，首屏渲染时间与现有查看器比较，超过 2 秒即失败。
- [ ] 经理复核：查看和作图交互变了，合并前请经理试用。

### W19 解释质量达标

- [ ] 依赖：W0b。
- [ ] 改动文件：[finance_explanations.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_explanations.py)、[evidence_labels.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/evidence_labels.py)、[method/FOUNDRY.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/method/FOUNDRY.md)、[method/variance-analysis/SKILL.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/method/variance-analysis/SKILL.md)、[method/financial-statements/SKILL.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/method/financial-statements/SKILL.md)、`foundry/agent_server/` 的提示与核验中间件、评测集与评分脚本 [verify_finance_evals.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/tools/verify_finance_evals.py)。
- [ ] 构建的变化：按 W0b 的失败分布逐类修复，每类修复单独提交并在评测上验证。先看失败集中在哪几类，例如漏引用、方向写反、把数学拆分写成业务原因，再决定改提示、改核验规则还是补方法说明。不为通过评测而放宽核验规则。
- [ ] 可见结果：解释质量主集达到 27/30、留出集达到 7/8。
- [ ] 验证，单元：每条新增或修改的核验规则各有正反两例；现有解释相关测试全部通过。
- [ ] 验证，实测：在固定的模型和配置下，主集和留出集各连续运行三次，三次都达到目标；留出集不参与调提示。
- [ ] 验证，性能：单份解释从准备到保存的平均耗时不比基线增加 20% 以上。

### W20 导入通道

- [ ] 依赖：W7、W7e、W14。
- [ ] 改动文件：新增 `foundry/import_channels.py`、`foundry/web/routes/import_channels.py`、`app/src/views/data/ImportChannels.tsx` 和测试；修改 W7 新增的 `foundry/period_result.py` 的导入入口。
- [ ] 构建的变化：每个工作空间可以配置导入通道，两种方式：带作用域令牌的上传接口，和对象存储里的约定目录。客户的 IT、RPA 或现有数据平台按月推送月结结果包，系统按现有规则导入、生成新的期间结果版本、运行导入检查，结果通知负责人。收费明细等标准模板文件也走这条通道，导入后生成数据问题清单并通知负责人。重复推送同一份文件不重复导入。不自建 ERP 连接器。
- [ ] 可见结果：数据 › 月结结果里显示每个通道最近一次推送的时间、文件、结果和导入人。
- [ ] 验证，单元：令牌只能写自己的工作空间；同一文件推送两次只导入一次；有阻止项的文件不生成可用版本并通知负责人。
- [ ] 验证，实测：用脚本通过接口推送示例 8 月结果包，再推送调整后的 v2，期间切换里出现两个版本，负责人收到两条通知。
- [ ] 验证，性能：推送到可计算的时间与手动上传相差不超过 10%。

### W21 订阅、推送与预警

- [ ] 依赖：W8b、W14、W15。
- [ ] 改动文件：新增 `foundry/notifications.py`、`foundry/alerts.py`、`foundry/web/routes/subscriptions.py`、`app/src/views/me/Subscriptions.tsx`、`app/src/views/admin/Channels.tsx` 和测试。
- [ ] 构建的变化：成员可以订阅期间结果导入、财务基数确认、报告发布和看板认可。管理员配置邮件、企业微信、钉钉或飞书的机器人地址。经理可以在已认可的指标上设预警线，例如收缴率低于生死线、某城市公司欠费 3 年以上占比高于某值；每次导入新版本或重算后检查，越线时通知。W24 的预收复合预警认可后也走这条通道。推送内容只含收件人有权看到的组织和数字，每个数字带回到应用的链接。
- [ ] 可见结果：经理发布 8 月经营月报后，订阅的高管在企业微信收到摘要和链接，点开在手机上看到汇报模式。
- [ ] 验证，单元：推送内容按收件人的角色和组织数据权限过滤；同一事件不重复推送；预警只用已认可的指标。
- [ ] 验证，实测：在测试群配置一个机器人，发布示例报告后收到消息；把收缴率预警线设在当前值之上，导入 v2 后收到预警。
- [ ] 验证，性能：事件发生到消息发出不超过 1 分钟。
- [ ] 经理复核：推送的内容和频率需要经理确认。

### W22 可信数字接口

- [ ] 依赖：W7b、W14。
- [ ] 改动文件：新增 `foundry/web/routes/certified.py`、`docs/api/certified-figures.md` 和测试。
- [ ] 构建的变化：只读接口按工作空间、期间和版本输出三类数字：财务基数、已认可的看板卡片、已发布报告里引用的数字。每个数字带出处编号、证据标签、确认人和确认时间，可以输出 JSON 和 CSV。BI 或数据平台用作用域令牌拉取，权限受组织数据权限约束。出处编号可以拼成应用内链接，打开即到出处页。
- [ ] 可见结果：客户的 BI 看板接入接口后，看板上的收缴率旁边有链接，点开是 FA Foundry 里的出处和签发人。
- [ ] 验证，单元：未确认的财务基数和未认可的卡片不出现；令牌越权被拒绝；同一版本多次拉取结果相同。
- [ ] 验证，实测：用 `curl` 拉取示例 8 月的财务基数和已认可卡片，用出处编号打开应用，看到原始单元格。
- [ ] 验证，性能：拉取一个期间的全部可信数字不超过 2 秒。

### W23 收费数据质量与账龄改动检测

- [ ] 依赖：W7c、W7f、W8f。
- [ ] 改动文件：[billing_detail.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/billing_detail.py)（`_prepare` 读入到期日、收款单号、计费面积和空间状态；口径增加费项三分类）、`foundry/owner_aging.py`（W7c 新增）、新增 `foundry/billing_quality.py`、`foundry/web/routes/billing.py`、`app/src/views/data/` 的业务明细页和测试；[billing_sample.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/billing_sample.py) 增加有问题的小样本，不改现有示例的字节。
- [ ] 构建的变化：规则见 [2026-12-30-property-collection-toolkit.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/docs/plans/2026-12-30-property-collection-toolkit.md) 第 4.1 节。历史覆盖检查按账期列出应收、已收和账单数，标出缺失的月份和只有未结清账单的年份。质量检查按处数、金额和行号输出；收款超过账单、重复收款单号、到期日缺失和未归类费项各为一类。总账核对按附件第 12 页等式计算，允许差额由经理设定。账龄改动检测比较同一账单在两次导入之间的账期、到期日和应收净额。争议、核销、转出和免收期账单从账龄剔除时另出清单；这些标记来自往来调整清单或应收明细的单据状态，两处都没有时显示“未提供，未剔除”。往来调整清单里“导出范围以外的旧欠费余额”并入账龄底表最老的一档，单列一行，不能下钻到账单，坏账准备测算因此不会漏掉这部分；没有填报时，账龄页和测算页提示可能偏低。检查结果写入 W7e 的数据问题记录，与其他业务数据在同一张清单里处理。实收明细没有应收单号时，按房产、费项和账期匹配账单，匹配不上的单独列出，结果标“估算”。属于数据准备，不受财务基数闸门约束。
- [ ] 可见结果：数据 › 业务明细里能看到历史明细覆盖哪些年月、每类问题的金额和所在行，以及两次导入之间被改过的账单。
- [ ] 验证，单元：每类检查正反各一例；账期被改、到期日被改、只新增收款三例中只有前两例报出；没有到期日列时标“估算”或“未提供”，不当作零；费项未归类时列出而不自动归类；缺一个月、某一年只有未结清账单各一例，都被标出；往来调整清单的核销、争议各一例，剔除金额等于清单金额；旧欠费余额进入最老一档，合计相符；现有收缴率结果逐分不变。
- [ ] 验证，实测：在示例上，到期日完整率为 100%，重复收款单号为 0；把 10 张账单的到期日改晚后再导入，10 张全部列出；删掉 2025-05 的账单后，覆盖检查指出缺这个月。
- [ ] 验证，性能：示例约 77 万行上，全部检查的耗时不超过现有收缴率运行的 1.5 倍。
- [ ] 经理复核：费项分类和允许差额由经理确认。

### W24 预收剥离与预收健康

- [ ] 依赖：W23、W8d。
- [ ] 改动文件：新增 `foundry/prepayment_health.py`、`app/src/views/ops/PrepaymentPage.tsx` 和测试；修改 `foundry/billing_drill.py`、`foundry/web/routes/billing.py`、`finance_tools.json` 与 `seat_rosters.json`（助手工具 `prepayment_run`、`prepayment_threshold_propose`，经理命令 `prepayment-threshold-confirm`）。
- [ ] 构建的变化：规则见 [2026-12-30-property-collection-toolkit.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/docs/plans/2026-12-30-property-collection-toolkit.md) 第 4.2 节。新增预收按账单账期判断，不看收款标签。输出预收桥、PDR（单月、滚动 12 个月、上年同月）和 PCM，按项目和业态分组；同页给出剥离预收后的收缴率、滚动 3 个月和 12 个月收缴率、线上支付占比。阈值由经理确认并保存版本，确认前只显示数值，不亮灯。复合预警需要两个条件连续两期成立。押金不算预收，按往来调整清单或实收明细的款项性质识别，两处都没有时显示“未提供，未剔除”。
- [ ] 可见结果：经营分析 › 收费与收缴 › 预收健康显示剥离预收后的回款，点每一段能到收款行。
- [ ] 验证，单元：标签误标、跨年预收、预收退款、押金、没有对应账单的收款各一例；预收桥各段相加等于本期实收；阈值未确认时不亮灯；只满足一期时不预警。
- [ ] 验证，实测：在示例 2026-08 运行，新增预收为 428,166.00 元，PDR 为 14.0%；只看收款标签的对照值为 0.0%；2025-12 单月为 54.2%，滚动视图不据此报警。
- [ ] 验证，性能：在示例上不超过 2 秒。
- [ ] 经理复核：阈值和预警文字由经理确认。

### W25 收缴偏差归因

- [ ] 依赖：W23、W8d。
- [ ] 改动文件：新增 `foundry/collection_variance.py`、`foundry/collection_budget.py`、`app/src/views/ops/CollectionVariancePage.tsx` 和测试；修改 [structure_proposal.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/structure_proposal.py)（识别收缴预算：模板里“指标”一列的三种取值，或公司预算表里的预算应收、预算已收、收缴率目标列）、表结构确认页、`finance_tools.json` 与 `seat_rosters.json`（助手工具 `collection_variance_run`）、`foundry/web/routes/billing.py`。
- [ ] 构建的变化：规则见 [2026-12-30-property-collection-toolkit.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/docs/plans/2026-12-30-property-collection-toolkit.md) 第 4.3 节。当期和往年欠费各拆量差、率差，对照为收缴预算、上年同期或上期，没有收缴预算时默认用上年同期。导入预算表时检查有没有收缴预算：没有就提醒，并提供 W7e 的预算执行表模板和手动指定列；有就提议行列对应关系，经理确认后存为表结构模板，下次同形状的表自动套用。只有收缴率目标时只算率差；预算只到区域或全年时在该层级对照，不往下分摊。计算直接用应收和已收金额，不把收缴率四舍五入后再乘。不复用 [finance_variance.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_variance.py) 的量、结构、价三因素分解，因为它在“金额不等于数量乘单价”时会拒绝计算，而收缴率除不尽是常态。量差再列减免、空置、单价和面积，余下写“其他”。
- [ ] 可见结果：经营分析 › 收费与收缴 › 收缴偏差显示四格归因，实际数能点到账单。导入没有收缴预算的预算表后，表结构页出现提醒和模板下载；补上并确认后，收缴偏差可以切换到预算对照。
- [ ] 验证，单元：预算应收 1,000、收缴率 80%，实际应收 900、已收 675，量差 −80、率差 −45，合计 −125；对照应收为零时不计算率差并说明原因；各项目合计等于总计；除不尽的收缴率仍然精确相加；只有收缴率目标时不给出量差；全年预算不分摊到月；助手不能确认列对应关系；选“今年不编”后本年度不再提醒。
- [ ] 验证，实测：在示例上以上年同期为对照，2026 年 1–8 月总差异 136,268.88 元，量差 1,747.88 元，率差 134,521.00 元，余数为零；统计范围与工具包文档第 3 节相同。导入示例预算表《2026年度全面预算与合同台账》，系统认出“四、分区域收缴率目标与实际”里的目标列，并提示缺预算应收；再导入填好“收缴预算”工作表的预算执行表模板，预算对照可用；第二次导入同形状的表时不再询问。
- [ ] 验证，性能：在示例上不超过 2 秒。
- [ ] 经理复核：对照口径、提醒文字和模板列名由经理确认。

### W26 行业压力情景

- [ ] 依赖：W24、W7d。
- [ ] 改动文件：新增 `foundry/property_stress.py`、`app/src/views/ops/StressPage.tsx` 和测试；修改 [what_if.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/what_if.py)、[finance_scenarios.py](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/foundry/finance_scenarios.py)、`finance_tools.json` 与 `seat_rosters.json`（助手工具 `property_stress_run`）。
- [ ] 构建的变化：规则见 [2026-12-30-property-collection-toolkit.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/docs/plans/2026-12-30-property-collection-toolkit.md) 第 4.4 节。六种情景是开发商集中违约、降费、空置上升、老旧小区改造、业委会换届、改为先服务后收费。冲击幅度全部由经理填写，附件的建议区间只作参考。财务类输入读财务基数，业务类输入读账龄底表和收缴率运行。结果沿用现有“情景，不是实际数”标记，不能认可、不能写入财务基数。
- [ ] 可见结果：经营分析 › 目标与情景 › 行业压力情景里，填写停付比例后看到 13 周现金、距生死线和坏账测算的变化。
- [ ] 验证，单元：六种情景各一例；冲击为零时结果等于基准；没有填写幅度时不运行；情景结果认可和导出一页纸都被拒绝；用旧财务基数时带标记。
- [ ] 验证，实测：在示例上让开发商全部停付 12 个月，坏账测算和现金的变化与手工计算一致；清空假设后回到基准。
- [ ] 验证，性能：改一个假设到结果更新不超过 1 秒。
- [ ] 经理复核：情景的输入项和文字由经理试用后确认。

### W27 实测迁徙率与计提比例提案

- [ ] 依赖：W23、W7d、W8c。
- [ ] 改动文件：新增 `foundry/roll_rates.py`、`app/src/views/fin/RollRatePage.tsx` 和测试；修改 W7d 新增的 `foundry/provision_matrix.py`、`finance_service.py` 的计提政策提议接口、[support-matrix.json](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/method/support-matrix.json) F13 的说明、`finance_tools.json` 与 `seat_rosters.json`（助手工具 `roll_rate_run`）。
- [ ] 构建的变化：规则见 [2026-12-30-property-collection-toolkit.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/docs/plans/2026-12-30-property-collection-toolkit.md) 第 4.5 节。用带日期的收款还原过去各月末的欠费，计算分档迁徙率和每年新滚入 365 天以上的金额；有保存的账龄底表时，用它核对还原结果并显示差额。支持最多 60 个月末，365 天以上可再分 1–2 年、2–3 年和 3 年以上。W23 标出的缺失月份和只有未结清账单的年份不参与计算。每档单独数期数，满 12 期的档才进入计提比例提案。历史满 5 年时用前 4 年推算、最后 1 年回测，误差写进提案。提案写明样本期数、金额、开发商占比和回测误差，经理在计提政策页确认后才生效。小业主、关联方、机构客户分开计算。只用业务明细，不受财务基数闸门约束。
- [ ] 可见结果：财务分析 › 资产质量 › 迁徙率显示欠费滚入长账龄的速度；计提政策页出现一份待确认的提案。
- [ ] 验证，单元：少于 12 期的档不提案；3 年以上一档的期数单独计算；回测只用前 4 年的数据推算，不读最后 1 年；只有未结清账单的年份被排除；没有收款日期时拒绝并说明；助手不能确认；开发商欠费不影响小业主的比例；作废和减免没有日期时结果标“估算”。
- [ ] 验证，实测：在示例上，2025-08-31 的欠费为 4,433,034.74 元，2026-08-31 仍未收回 2,441,909.28 元，占 55.1%。在 60 个月合成明细上，最后一个月末的还原欠费等于逐账单计算的欠费。
- [ ] 验证，性能：应收、实收各约 500 万行时，还原 60 个月末不超过 15 秒，进程内存峰值不超过 2.5 GB。2026-12-30 试测查询约 4 秒、峰值 1.8 GB，这不含页面和提案部分。
- [ ] 经理复核：提案口径由经理确认。

### W28 催收资源测算

- [ ] 依赖：W27、W8d。
- [ ] 改动文件：新增 `foundry/collection_effort.py`、`app/src/views/ops/CollectionEffortPage.tsx`、补充模板“催收成本与回收率”和测试；修改 `finance_tools.json` 与 `seat_rosters.json`（助手工具 `collection_effort_run`）。
- [ ] 构建的变化：规则见 [2026-12-30-property-collection-toolkit.md](/Users/zcdeng/.t3/worktrees/finance-skill-foundry/t3-06167ed0-1a1cbda425f9ff6d/docs/plans/2026-12-30-property-collection-toolkit.md) 第 4.6 节。经理填写各账龄档、各催收阶段的单位成本和预计回收率，系统在总预算内按每增加一万元的净回收排序。同一组输入结果相同，不用机器学习。结果标“情景，不是实际数”。
- [ ] 可见结果：经营分析 › 目标与情景 › 催收资源测算给出按账龄档和催收阶段的分配表。
- [ ] 验证，单元：预算为零、回收小于成本、两项并列各一例；分配合计不超过预算；没有填写回收率时不运行；小规模样例与穷举结果相同。
- [ ] 验证，实测：用示例欠费和一组测试假设运行，分配表与手工排序一致。
- [ ] 验证，性能：改一个假设到结果更新不超过 1 秒。
- [ ] 经理复核：输入项由经理和催收负责人试用后确认。

## 5. 尚未证明的事项

- Python 生成的 DOCX 能否与现在 `docx` 库的输出在版式上一致，W4 之前没有比对过。
- 容器里的 Headless Chromium 能否完全复现桌面版的数字字体分段和 A4 自动缩放，W4 实测前未知。
- 目标部署环境是否支持 gVisor，决定 W12 用 gVisor 还是 nsjail。
- Univer 开源版对复杂合并单元格和自定义数字格式的还原程度，W18 实测前未知。
- 桌面用户现有 `var/` 目录的规模和异常数据，W10a 迁移工具需要至少三份真实目录验证。
- 本计划没有估算服务器成本，需要在 W11 的性能数据出来后计算。
- 竞品能力来自帆软和微软的公开宣传，没有上手验证。对外材料只写 FA Foundry 自己的测量结果。
- 解释质量能否在 W19 达到 27/30 和 7/8，取决于 W0b 测出的失败分布；如果失败集中在模型能力本身，需要经理决定是否换模型或调整目标。
- 企业微信、钉钉、飞书的推送需要客户自己的机器人地址，实测只能在测试群完成。
- 目标客户实际使用哪几家 BI，决定 W22 是否需要专门的连接方式，例如 OData；第一版只提供 JSON 和 CSV。
- 新菜单的三个候选结构只在纸面上比较过，W8a 的原型试用后才能定稿。九个一级菜单对分析师是否偏多，也要在试用中观察。
- 期间结果升到工作空间级以后，现有带期间的任务如何拆成月度分析和专题，需要用真实的桌面数据试迁移一次。
- 小业主账龄默认按账期、自然年度分档，是否改用到期日或按月数分档，等经理看过 W7c 的示例结果再定。
- 各家收费系统对客户性质的取值不同，“个人”包括哪些取值需要用至少两家真实收费明细验证。
- 财务类输入清单里哪些项必须引用财务基数，例如账龄 1 年以上余额和关联方应收，W7b 实测时再与经理核对。
- 坏账准备测算第一版只做账龄组合法，单项计提、分城市公司比例和迁徙率是否需要，等经理用过第一版再定。示例数据没有真实的计提政策，实测用的比例表只用于验证计算。
- 财务基数的清单是按回款健康现有输入整理的，13 周现金和驱动预测是否也要引用财务基数，W7b 实测时再定。
- 物业收缴工具包只在合成示例上试算过。真实收费系统的导出是否带到期日、收款单号和对应账单，至少要用两家客户的明细验证。
- 标准模板的字段来自现有代码、示例台账和收缴模型附件，没有对照过真实收费系统的导出。公司能否按规格导出、是否需要供应商配合还不知道，W7e 至少要用两家公司的样本调整。
- 历史明细“超过 5 年”是理论年限。实际年数、旧年份是否包含已结清账单、中途是否换过收费系统，都要看到真实导出才知道，W23 的历史覆盖检查用来发现这些问题。
- W7f、W11 和 W27 的耗时与内存来自开发机，明细是把示例复制放大得到的。目标服务器上的数字要重测。
- 用带日期的收款还原历史欠费时，作废和减免没有日期，还原结果与当时账面的差额未知，W27 用保存的底表核对后才知道。
- 公司目前没有收缴预算，W25 先用上年同期对照。公司补编后会按哪个层级编，是金额还是收缴率目标，拿到第一份预算后再调整模板。
- 个人信息检查只按列名识别。真实导出里个人信息出现在哪些列、会不会写在备注里，要看到样本才知道。发现这类列时停止导入还是去掉该列后导入，等经理确认。
- 应收发票与回款、收付款计划两份模板没有排进 PR。这两类数据继续按公司原台账导入，等前四份模板用过后再决定做不做。
- 往来调整清单的字段按收缴模型附件的总账核对等式设计，没有对照过公司现有的核销和争议台账。

## 6. 本计划用到的原则

- 先打底，再动功能。W0 把“保留全部财务工具”写成测试，后面每个 PR 都受它约束，不靠口头提醒。
- 先删再加。Data Formulator 和桌面打包在多租户改造之前删除，避免把它们的进程锁和端口逻辑搬上服务端。
- 每个 PR 一个可验证的变化。参考路线的“83、79、4”在 W2、W6、W7、W10b 反复出现，用来证明月结工具在每次搬迁后仍然正确。
- 先分开，再串行。数据快照不可变，看板拆成卡片，对话分私有和共享，文稿分章节，减少需要加锁的共享对象。
- 校验放在边界。导入阻止项、身份戳和出站地址检查都在服务入口完成，内部计算逻辑不变。
