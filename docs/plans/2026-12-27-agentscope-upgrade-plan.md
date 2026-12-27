# 用 AgentScope 2.0、BoardUI 原生视图与可选 PolyStrata 替换 DSH 的多 PR 升级计划

日期为 2026-12-27。基线为 `origin/main` 提交 `ec2fe5e`，对应 PR #193 合入后的 `0.15.0-beta.1`，该基线已完成 BoardUI MIT 组件栈重构。本文档是可执行的多 PR 核对清单，实施须在操作员明确批准后按序启动。

## 目标与架构变更摘要

本计划的目标是在不回退财务确定性校验、离线零外联打包门禁与 283 槽位专业评测基线的前提下，彻底移除闭源预发布包 `@deepseek-ai/dsh@0.1.1-rc.2` 及其捆绑的 `dsh-univer-office@0.1.0-alpha.4`，切换为内嵌于冻结二进制 `app/extra/foundry/foundry` 的阿里云 `agentscope==2.0.13` 本地守护进程 `foundry agent-serve`、基于现有 BoardUI 组件栈的原生 React 对话与表格预览界面，以及面向阿里云百炼 DashScope 与可选本地环回 `PolyStrata` 推理服务的多模型路由层。

本方案不引入 `simplexai-labs/linger` 运行时。实测代码审计表明 Linger 采用带商业托管限制的 Modified Apache-2.0 许可证，其运行时强绑定 Go 网关、PostgreSQL 17 `pgvector`、桌面 CUA 截屏控制循环与跨会话偏好记忆，同 FA Foundry 的本地无数据库任务目录及零幻觉财务铁律正面冲突。`simplexai-labs/PolyStrata` 采用纯 MIT 许可证且暴露标准 OpenAI 兼容接口 `http://127.0.0.1:8080/v1`，因此作为应用外置的可选本地私有推理节点接入，不在安装包内捆绑数十 GB 权重或 Xcode Metal 编译链。

### 最新主干 `ec2fe5e` 扫描结论对计划的约束

1. `app/package.json` 已移除 `radix-ui`、`lucide-react`、`cmdk` 与 `react-day-picker`。所有新增前端界面必须直接构建在 `app/src/components/boardui/`、`react-aria-components@^1.23.0`、`@remixicon/react@^4.9.0`、`motion@^15.0.3` 与 `@tanstack/react-table@^9.3.8` 之上，保持零新增前端重依赖。
2. `ec2fe5e` 已内置 `app/src/components/boardui/application/agent-thinking.tsx` 与 `app/src/components/boardui/application/composer-loader.tsx`，并交付了 `foundry/workbook_preview.py` 与 `app/src/views/analysis/WorkbookBrowser.tsx`。对话流思考态、输入框流光边框及工作簿精确 XML 数值加缓存公式读取均直接复用现有代码。
3. `ec2fe5e` 为规避原生 `WebContentsView` 遮挡弹层，新增了 `app/src/components/boardui/foundations/native-cover.ts` 以及向 DSH 注入动态 OKLCH 主题色的 `app/electron/harness/skin.ts`。将工作簿预览与对话栏先后迁回同一个 React 渲染进程后，`workbench`、`analysis` 与 `preview` 三个主界面不再挂载任何 `WebContentsView`。`useNativeCover` 仅保留给 `formulator` 界面，打开 `⌘K` 命令面板或下拉菜单时不再隐藏右侧对话栏，主题色与深浅色通过 `--fnd-accent` 原生生效。

## 原型实证与主干性能基线

所有未知分支均已在编写计划前通过隔离原型与线上包实测收口。性能基线采集自 10 核 24 GiB 内存的 Apple M4 机器，被测包为 `ec2fe5e` 构建的 `/Applications/FA Foundry.app`。测试期间系统后台存在高负载任务，起始 1、5、15 分钟平均负载为 `33.24, 15.05, 9.34`，结束平均负载为 `25.03, 16.45, 10.45`。为消除负载漂移与冷热缓存偏差，所有对比项均执行 7 轮 A 与 B 交替采样，全部 70 次采样错误数为 `0`：

1. **已打包应用体积实测。** `/Applications/FA Foundry.app` 当前包含 `Resources/dsh` 共 `13,204` 个文件、`343.38 MiB`，其中 `dsh-univer-office` 生态占 `246.70 MiB`，`@deepseek-ai/dsh*` 核心与依赖占 `96.68 MiB`。`Resources/dsh-plugin` 占 `0.43 MiB`，`Resources/foundry` 占 `68.38 MiB`，`Resources/formulator` 占 `709.50 MiB`，`Resources/app.asar` 占 `81.84 MiB`。
2. **Python 3.14 arm64 依赖解析实测。** 在隔离虚拟环境中以 CPython `3.14.2` 执行 `uv pip install --dry-run "agentscope==2.0.13" "duckdb>=1.5.5,<1.6" "openpyxl>=3.1"`，耗时 `5.77 s` 完整解析全部 `97` 个预编译包，包括 `agentscope==2.0.13`、`pydantic-core==2.50.5`、`grpcio==1.86.1`、`cryptography==51.0.1`、`dashscope==2.1.8`、`openai==3.76.1`、`anthropic==2.25.0`、`mcp==2.4.1`、`starlette==1.11.2`、`uvicorn==0.58.0` 与 `tiktoken==0.14.0`，零源码编译冲突。
3. **开源 `@univerjs/*` 依赖审计实测。** 检查 npm 注册表确认 `@univerjs/presets@1.7.0` 与 `@univerjs/preset-sheets-core@1.7.0` 传递依赖 `@univerjs/telemetry@1.7.0`、`@univerjs/network@1.7.0` 与 `@univerjs/engine-formula@1.7.0`，既引入遥测外联风险，又会在前端重算公式并覆盖 Excel 归档缓存值。因此放弃引入 `@univerjs/*`，直接扩展仓库现有的 `foundry/workbook_preview.py` 与 BoardUI 表格视图。
4. **工具分发延迟基线与原型对比实测。** 在华宸物业 2026 年 8 月示例任务上校验 `5` 份数据集返回，主干每次工具调用由 Node `execFile` 拉起冻结 `foundry analysis-state` 子进程，7 轮中位数为 `1033.42 ms`，范围 `570.89 ms` 至 `2224.41 ms`，瓶颈为 PyInstaller 单目录二进制冷启动及 `duckdb` 与 `openpyxl` 动态库加载。目标常驻 Python 环回 HTTP 服务经 `ThreadPoolExecutor` 进程内调用 `AnalysisStore.state()`，7 轮中位数为 `23.52 ms`，范围 `20.98 ms` 至 `163.25 ms`，提速 `43.9` 倍，瓶颈收敛为单核任务 JSON 读取与 `flock` 文件锁。
5. **工作簿预览打开延迟基线与原型对比实测。** 针对 `华宸物业_2026年08月_月结财务套表_GL-AP-AR-CF.xlsx` 的 `04·合并利润表`，主干 `dsh-univer-office` 首次打开容器需启动 `gateway.cjs`，该网关单次冷启动耗时 `2660.32 ms`，随后每次派生 `unit-content-worker.mjs` 解析全部 `14` 张工作表再执行 4 次网关容器合并。7 轮容器构建中位数为 `3126.53 ms`，范围 `2332.55 ms` 至 `4122.29 ms`，其中仅 worker 导入中位数为 `2461.00 ms`。主干 CLI 子进程 `foundry workbook-range-preview` 读取 `320` 个单元格的 7 轮中位数为 `2003.80 ms`，范围 `1394.33 ms` 至 `2736.37 ms`。目标常驻 Python 环回调用 `FinanceFiles.range_preview` 的 7 轮中位数为 `762.25 ms`，范围 `534.37 ms` 至 `1717.73 ms`，瓶颈为 `openpyxl` 双模式打开整本 `.xlsx` 与 XML 精确数值扫描。
6. **Agent 守护进程冷启动基线实测。** 主干以 `ELECTRON_RUN_AS_NODE=1` 启动 `dsh web --host 127.0.0.1 --port 0 --no-open` 直至返回 HTTP `200` 页面的 7 轮中位数为 `3033.30 ms`，范围 `2044.76 ms` 至 `5439.88 ms`，瓶颈为 `@deepseek-ai/dsh` 与 Cordis 插件模块图加载。主干冻结 `foundry task-list` 冷进程启动的 7 轮中位数为 `1060.43 ms`，范围 `690.20 ms` 至 `1569.76 ms`，瓶颈为 macOS `dyld` 加载 Python 与 DuckDB 原生扩展。

## 合入顺序与 PR 依赖图

整套升级拆分为 6 个独立可验证的 PR，按 `PR-1`、`PR-2`、`PR-3`、`PR-4`、`PR-5`、`PR-6` 顺序合入主干：

```mermaid
flowchart LR
	MAIN["main ec2fe5e"] --> PR1["PR-1 原生工作簿预览替换 Univer 需人工评审交互"]
	MAIN --> PR2["PR-2 语言无关工具契约与 Python 数值投影器"]
	PR2 --> PR3["PR-3 冻结 foundry agent-serve 与财务确定性门禁"]
	PR3 --> PR4["PR-4 Keychain 凭证、DashScope 与 PolyStrata 本地预检"]
	PR1 --> PR5["PR-5 BoardUI 原生对话栏替换 DSH 需人工评审交互"]
	PR3 --> PR5
	PR4 --> PR5
	PR5 --> PR6["PR-6 迁移 283 槽位评测观察器并清退全部 DSH 资产"]
```

### 分支拓扑、人工评审门禁与文件归属边界

各 PR 的分支基线、合入门禁与独占文件范围如下：

1. **`PR-1`** 直接自 `main` 提交 `ec2fe5e` 切出独立分支，不依赖其他 PR。因改变工作簿预览交互界面，**合入前须经操作员人工评审**。允许修改文件为 `foundry/workbook_preview.py`、`foundry/finance_files.py`、`app/electron/reads.ts`、`app/electron/source-locator.ts`、`app/electron/ipc/contract.ts`、`app/electron/ipc/register.ts`、`app/electron/preload.ts`、`app/electron/main.ts`、`app/src/bridge.ts`、`app/src/views/Preview.tsx`、`app/src/components/Workspace.tsx`、`dsh-plugin/package.json`、`app/scripts/fetch-harness.mjs`、`app/scripts/check-packaged-bundle.cjs`、`tools/verify_standalone_bundle.cjs` 与 `tests/test_harness_dependency_pins.py`。允许新增文件为 `app/src/views/WorkbookPreviewPane.tsx`、`app/src/views/WorkbookPreviewPane.css` 与 `tests/test_workbook_sheet_preview.py`。允许删除文件为 `app/electron/univer.ts`。
2. **`PR-2`** 直接自 `main` 提交 `ec2fe5e` 切出独立分支，可与 `PR-1` 并行开发且文件集合完全正交。不改变用户界面，无需人工交互门禁。允许新增路径为 `foundry/resources/tool_contracts/` 目录、`foundry/tool_contracts.py`、`foundry/model_result.py` 与 `tests/test_tool_contracts_and_model_result_parity.py`。允许修改文件为 `dsh-plugin/index.js`、`dsh-plugin/analysis.js` 与 `dsh-plugin/finance-tools.js`。
3. **`PR-3`** 等待 `PR-2` 合入后切出分支，不改变前端交互，无需人工交互门禁。允许修改文件为 `pyproject.toml`、`foundry/cli.py`、`app/scripts/build-foundry.mjs` 与 `app/scripts/source-hash.mjs`。允许新增路径为 `foundry/resources/tiktoken_cache/`、`foundry/agent_server/__init__.py`、`foundry/agent_server/agent.py`、`foundry/agent_server/builtins.py`、`foundry/agent_server/compaction.py`、`foundry/agent_server/dispatcher.py`、`foundry/agent_server/middlewares.py`、`foundry/agent_server/protocol.py`、`foundry/agent_server/server.py`、`foundry/agent_server/subagents.py`、`tests/test_agent_server_cold_boot.py`、`tests/test_agent_terminal_delivery.py`、`tests/test_agent_public_stream.py` 与 `tests/test_agent_subagents.py`。
4. **`PR-4`** 等待 `PR-3` 合入后切出分支，不改变现有页面交互，无需人工交互门禁。允许修改文件为 `foundry/agent_server/server.py`、`app/electron/ipc/contract.ts`、`app/electron/ipc/register.ts`、`app/electron/preload.ts` 与 `app/src/bridge.ts`。允许新增文件为 `foundry/agent_server/models.py`、`foundry/agent_server/polystrata_preflight.py`、`app/electron/credentials.ts`、`tests/test_provider_models.py`、`tests/test_polystrata_preflight.py` 与 `app/src/credentials.test.ts`。
5. **`PR-5`** 等待 `PR-1`、`PR-3` 与 `PR-4` 全部合入后切出分支。因替换右侧主对话栏并在 **设置** 页新增模型配置交互，**合入前须经操作员人工评审**。允许修改文件为 `app/electron/main.ts`、`app/electron/ipc/contract.ts`、`app/electron/ipc/register.ts`、`app/electron/preload.ts`、`app/src/bridge.ts`、`app/src/components/Shell.tsx`、`app/src/components/Workspace.tsx`、`app/src/components/FoundryCommandPalette.tsx`、`app/src/components/boardui/foundations/native-cover.ts` 与 `app/src/views/Settings.tsx`。允许新增文件为 `app/electron/agent/host.ts`、`app/electron/agent/client.ts`、`app/src/views/conversation/ConversationPane.tsx`、`app/src/views/conversation/ConversationPane.css`、`app/src/views/conversation/ConversationComposer.tsx`、`app/src/views/conversation/MessageRow.tsx`、`app/src/views/conversation/ToolStepGroup.tsx`、`app/src/views/conversation/AnswerCard.tsx`、`app/src/views/conversation/AskUserQuestionCard.tsx`、`app/src/views/conversation/SubagentTabs.tsx` 与 `app/src/views/conversation/conversation.test.tsx`。
6. **`PR-6`** 等待 `PR-5` 经人工评审合入后切出分支，完成评测脚本切换与旧代码清退，无需额外交互门禁。允许新增文件为 `tools/verify_finance_evals_agent.py`、`tools/verify_method_skill_session_agent.py` 与 `app/electron/formulator-pane.ts`。允许修改文件为 `tools/verify_finance_evals.py`、`tools/verify_method_skill_session.py`、`tools/verify_desktop_sessions.cjs`、`tools/verify_desktop_workbench.cjs`、`tools/verify_finance_professional_app.cjs`、`tools/verify_native_workspace.cjs`、`tools/verify_standalone_bundle.cjs`、`app/electron-builder.yml`、`app/package.json`、`app/scripts/check-packaged-bundle.cjs`、`app/electron/formulator.ts`、`.github/workflows/ci.yml` 与 `tests/test_app.py`。允许删除路径为 `dsh-plugin/`、`app/harness-client/`、`app/electron/harness/`、`app/scripts/fetch-harness.mjs`、`app/scripts/adapt-harness-client.mjs`、`tools/verify_finance_evals.mjs`、`tools/verify_method_skill_session.mjs`、`tests/finance_deterministic_terminal_delivery_sdk.mjs`、`tests/test_harness.py`、`tests/test_harness_dependency_pins.py`、`tests/test_harness_pin.py`、`tests/test_harness_readonly_presets.py`、`tests/test_plugin.py` 与 `tests/test_real_load.py`。

---

## PR-1 用原生工作簿预览替换 `dsh-univer-office` 网关

### 依赖与门禁

- [ ] 直接从 `main` 提交 `ec2fe5e` 切出独立分支，不等待其他 PR。
- [ ] **人工评审门禁。** 本 PR 改变工作簿只读预览的交互形态，自动化检查全部通过后须交操作员在桌面窗口实机确认，批准后方可合入。

### 变更文件

- [ ] 修改 `foundry/workbook_preview.py` 与 `foundry/finance_files.py`，新增整表元数据、合并单元格跨度与分页窗口读取能力。
- [ ] 修改 `app/electron/reads.ts`、`app/electron/source-locator.ts`、`app/electron/ipc/contract.ts`、`app/electron/ipc/register.ts`、`app/electron/preload.ts`、`app/electron/main.ts` 与 `app/src/bridge.ts`，将 `previewOpen` 由启动外部 Univer HTTP 网关改为基于 `task` 与 `sha256` 摘要授权的进程内数据读取，保持渲染进程零宿主机路径暴露。
- [ ] 删除 `app/electron/univer.ts`，修改 `app/src/views/Preview.tsx` 与 `app/src/components/Workspace.tsx`，新增 `app/src/views/WorkbookPreviewPane.tsx` 与 `app/src/views/WorkbookPreviewPane.css`。
- [ ] 修改 `dsh-plugin/package.json`、`app/scripts/fetch-harness.mjs`、`app/scripts/check-packaged-bundle.cjs`、`tools/verify_standalone_bundle.cjs` 与 `tests/test_harness_dependency_pins.py`，移除 `dsh-univer-office@0.1.0-alpha.4`，新增 `tests/test_workbook_sheet_preview.py`。

### 构建的单一变更

- [ ] 在 `foundry/workbook_preview.py` 中新增 `preview_workbook_sheet`，返回工作簿全部工作表名称列表 `sheets`、当前工作表总行列边界 `sheet_bounds`、包含 `min_row`、`min_col`、`row_span` 与 `col_span` 的合并单元格跨度数组 `merged_spans`，以及当前分页窗口的 `WorkbookCellPreview` 数组。传入 `focus_range` 如 `D12:F18` 时自动将分页窗口居中包裹目标区域。
- [ ] 在主进程读取层按不可变 `sha256` 维护容量上限为 `4` 本工作簿的内存缓存，不向磁盘写入 `.univer` 容器，不启动任何额外监听端口。
- [ ] 使用 BoardUI `Tabs`、语义 `<table>`、`IBM Plex Mono` 等宽对齐数字样式与单元格公式检查栏构建 `<WorkbookPreviewPane />`，完整展示单元格的 `display`、`cached_value`、`formula` 与 `exact` XML 十进制原值，支持点击数字溯源定位器自动滚入并高亮目标 `excel_range`，并从 `app/src/components/Workspace.tsx` 移除 `preview` 屏幕的原生视图挖空逻辑。
- [ ] 从 `dsh-plugin/package.json` 删除 `dsh-univer-office` 依赖，彻底消除 `246.70 MiB` 打包体积与 `2026-11-15` 试用许可证到期水印隐患。

### 可见结果

- [ ] 用户在报告、看板或数字溯源弹窗中点击任意 Excel 单元格引用时，主区立即在同一个 React 窗口内打开只读表格视图。顶部栏保留 **关闭预览** 按钮、任务名称与资料 `sha256` 摘要，工作表标签可切换全部工作表，被引用单元格区域带主题强调色高亮框，选中公式单元格时公式栏同时显示公式文本与 Excel 归档缓存值。打开 `⌘K` 命令面板时底层表格不再闪烁消失，系统 `lsof` 中不再出现 `dsh-univer-gateway` 端口。

### 验证门禁

- [ ] **单元测试。** 运行 `uv run pytest tests/test_workbook_sheet_preview.py tests/test_workbook_bindings.py tests/test_harness_dependency_pins.py -v` 与 `npm --prefix app test`。断言合并单元格 `row_span` 与 `col_span` 计算准确、无缓存值公式返回原公式且不抛异常、`sha256` 不匹配或越界路径被拒绝、渲染器返回载荷不含任何宿主机绝对路径。
- [ ] **实机验证。** 重新执行 `npm --prefix app run harness`、`npm --prefix app run foundry` 与 `npm --prefix app run package`，运行 `node tools/verify_standalone_bundle.cjs` 及 Playwright 用例打开华宸物业 2026 年 8 月示例任务，从 `FigureSource` 点击跳转 `04·合并利润表!C8:E14`。通过标准为页面在无外网环境下渲染出全部 `14` 个工作表标签、`C8:E14` 处于视口内并带高亮态、公式栏显示原公式与缓存值、打开 `⌘K` 面板时表格 DOM 保持可见，且运行期 `lsof -nP -iTCP -sTCP:LISTEN` 不存在 `univer` 监听进程。
- [ ] **性能验证。** 指标一为 `华宸物业_2026年08月_月结财务套表_GL-AP-AR-CF.xlsx` 的 `04·合并利润表` 首次打开完整预览耗时，探针为 7 轮冷缓存交替计时脚本。主干 Univer 容器打开基线中位数为 `3126.53 ms`，范围 `2332.55 ms` 至 `4122.29 ms`，该基线尚不含网关冷启动 `2660.32 ms`。新实现首次打开失败阈值为中位数超过 `1200 ms`，同一 `sha256` 二次切表失败阈值为超过 `80 ms`。指标二为打包产物 `Resources/dsh` 目录体积，主干基线为 `343.38 MiB`，失败阈值为超过 `110 MiB`，必须至少削减 `233 MiB`。

---

## PR-2 抽离语言无关的 85 项工具契约并移植 Python 精确数值投影器

### 依赖与门禁

- [ ] 直接从 `main` 提交 `ec2fe5e` 切出独立分支，可与 `PR-1` 并行推进。
- [ ] 本 PR 不改变用户可见交互，自动化门禁全绿即可合入。

### 变更文件

- [ ] 新增 `foundry/resources/tool_contracts/period_tools.json`、`foundry/resources/tool_contracts/f3_tools.json`、`foundry/resources/tool_contracts/analysis_tools.json`、`foundry/resources/tool_contracts/finance_tools.json`、`foundry/resources/tool_contracts/seat_rosters.json` 与 `foundry/resources/tool_contracts/shortcuts.json`。
- [ ] 新增 `foundry/tool_contracts.py` 与 `foundry/model_result.py`。
- [ ] 修改 `dsh-plugin/index.js`、`dsh-plugin/analysis.js` 与 `dsh-plugin/finance-tools.js`，使其直接从 `foundry/resources/tool_contracts/` 读取 Schema、席位白名单与快捷指令定义，消除双份手写 Schema。
- [ ] 新增跨语言一致性测试 `tests/test_tool_contracts_and_model_result_parity.py`。

### 构建的单一变更

- [ ] 将 `period` 席位 `11` 项工具、`f3` 席位 `1` 项工具、`analysis` 席位 `73` 项工具加 `8` 项内置协作工具、`author` 席位工具、`childTools` 子智能体 `46` 项只读与计算工具白名单，以及 `22` 项 `/` `FINANCE_SHORTCUTS` 统一固化为版本化 JSON Schema 资源，并在 `seat_rosters.json` 中显式登记 `master-map-confirm`、`detail-confirm` 与 `workbook-rollforward-apply` 等仅限经理窗口 IPC 调用的禁止暴露命令。
- [ ] 在 `foundry/model_result.py` 中完整移植 `dsh-plugin/model-result.js` 的三项契约函数，包括使用 `Decimal` 解析 JSON 数值并保留 28 位十进制精度且拒绝二进制浮点降级的 `parse_exact_json`、在 48 KB 预算内采用 `{"$r": [...], "$v": [...]}` 字典驻留无损压缩表格并在超预算时附带精确总行数与稳定截断摘要的 `tabular_result`，以及分离面向模型精简回执与面向前端卡片完整审计载荷的 `save_receipt_result`。

### 可见结果

- [ ] `foundry.tool_contracts` 与运行中的 `dsh-plugin` 共享同一份 JSON Schema 真源。给定任意 `foundry` 财务工具输出 JSON，`foundry.model_result.project_tool_output` 与 `dsh-plugin/model-result.js` 产出逐字节语义一致的模型文本与前端元数据。

### 验证门禁

- [ ] **单元测试。** 运行 `uv run pytest tests/test_tool_contracts_and_model_result_parity.py tests/test_r4_finance_tool_contracts.py tests/test_plugin.py -v` 与 `node --test dsh-plugin/test.mjs`。断言全部 `85` 项工具 Schema 字段、必填项、枚举值与 `childTools` 集合 100% 匹配，经理专属命令零泄漏至任何助手席位，50 组含 28 位高精度金额与超 48 KB 明细表的测试样本在 Python 与 Node 两端投影结果完全一致。
- [ ] **实机验证。** 在真实华宸物业 2026 年 8 月参考任务输出上运行 `uv run python -m foundry.tool_contracts --verify-sample-outputs`，驱动全部财务查询与草稿保存命令通过 `foundry.model_result` 投影。通过标准为退出码 `0`、所有 `Decimal` 金额无二进制浮点尾差、`tabular_result` 字典还原后与原始记录逐单元格相等。
- [ ] **性能验证。** 指标为 10,000 行总账查询结果约 `1.8 MiB` 原始 JSON 经 `foundry.model_result.tabular_result` 执行 28 位精确解析与 48 KB 字典压缩的单次耗时，探针为 7 轮交替对比 Node `dsh-plugin/model-result.js` 与 Python `foundry/model_result.py`。Node 主干基线在同机单核低于 `45 ms`，Python 实现失败阈值为 7 轮中位数超过 `60 ms`。

---

## PR-3 基于 `agentscope==2.0.13` 构建冻结 `foundry agent-serve` 守护进程与财务确定性门禁

### 依赖与门禁

- [ ] 等待 `PR-2` 合入主干后切出分支。
- [ ] 本 PR 不改变桌面前端交互，所有服务端与打包门禁全绿即可合入。

### 变更文件

- [ ] 修改 `pyproject.toml`，新增 `"agentscope==2.0.13"` 依赖。
- [ ] 新增 `foundry/resources/tiktoken_cache/`，预置并校验 `cl100k_base` 与 `o200k_base` 离线词表文件及 SHA-256 清单。
- [ ] 修改 `foundry/cli.py`，新增延迟导入子命令 `foundry agent-serve --host 127.0.0.1 --port 0 --var <path>` 与 `--self-test`。
- [ ] 新增 `foundry/agent_server/__init__.py`、`foundry/agent_server/protocol.py`、`foundry/agent_server/dispatcher.py`、`foundry/agent_server/builtins.py`、`foundry/agent_server/compaction.py`、`foundry/agent_server/middlewares.py`、`foundry/agent_server/agent.py`、`foundry/agent_server/subagents.py` 与 `foundry/agent_server/server.py`。
- [ ] 修改 `app/scripts/build-foundry.mjs` 与 `app/scripts/source-hash.mjs`，加入 `agentscope`、`tiktoken_ext` 与 `grpc` 冻结收集参数、`arm64` Mach-O 架构校验，以及无网络环境下的 `foundry agent-serve --self-test` 构建自检。
- [ ] 新增 `tests/test_agent_server_cold_boot.py`、`tests/test_agent_terminal_delivery.py`、`tests/test_agent_public_stream.py` 与 `tests/test_agent_subagents.py`。

### 构建的单一变更

- [ ] **严格导入隔离与零外联启动。** `foundry/cli.py` 顶层与 `foundry/runner_entry.py` 严禁导入 `agentscope`，仅在执行 `agent-serve` 分支时延迟导入 `foundry.agent_server.server`，确保 `/usr/bin/sandbox-exec` 沙箱脚本不触发 `grpcio` 后台线程崩溃。服务启动时强制注入打包内的 `TIKTOKEN_CACHE_DIR`、设置 `OTEL_SDK_DISABLED=true` 并清空所有 `OTEL_EXPORTER_*` 环境变量，仅绑定 `127.0.0.1` 随机端口并启用每次启动随机生成的 Bearer 令牌鉴权。
- [ ] **进程内线程池工具分发与 DuckDB 句柄生命周期。** `foundry/agent_server/dispatcher.py` 通过 `await asyncio.to_thread(...)` 在工作线程中调用 `TaskStore`、`AnalysisStore`、`FinanceService`、`FinanceFiles`、`MethodStore` 与 `ReportStore`，显式传入 `session_id=agent.state.session_id` 与 `actor="assistant"`，并在每次调用的 `try...finally` 块中关闭文件型 DuckDB 连接，防止阻塞 `asyncio` SSE 事件循环并规避 `foundry/locking.py` 基于线程标识的同线程重入锁冲突。`analysis-script` 与 `analysis-script-start` 继续走外部 `/usr/bin/sandbox-exec` 进程隔离。所有工具返回统一流经 `ModelResultMiddleware`，并向 `Agent` 传入 `offloader=None` 以禁用默认写裸 `.txt` 文件的 `Offloader`。
- [ ] **内置协作工具与上下文压缩对齐。** `foundry/agent_server/builtins.py` 使用 `LocalSkillLoader` 指向打包内置的 `method_root()` 目录，严禁扫描用户宿主机 `~/.agents`。同时注册小写 `skill` 工具名契约、通过 `ExternalToolPending` 挂起会话并等待 `/api/sessions/{id}/answer` 恢复的 `ask_user_question`、`todo_write`、`create_goal`、`update_goal`、`get_goal`，以及配合 `PlanModeMiddleware` 的 `exit_plan_mode`。`foundry/agent_server/compaction.py` 在上下文压缩时强制锚定最新 `WindowFacts`、有效 `caliber_version`、运行 `run_id` 与 `delivery_guard` 摘要。
- [ ] **四层财务确定性门禁与无伪造消息终局收敛。** 具体机制包含以下五部分：
  1. `SeatPermissionMiddleware` 在 `on_check_permission` 按会话席位 `period`、`f3`、`analysis`、`author` 及子智能体 `childTools` 执行静态白名单加动态状态拦截。
  2. `SeatPromptMiddleware` 在每步 `on_reasoning` 动态刷新席位事实提示词。
  3. `CompletionLeaseMiddleware` 管理工具租约截止时间 `deadline_at`，租约耗尽转入收尾合成时强制注入 `ToolChoice(mode="none")` 并在 `on_check_permission` 拒绝越界工具调用。
  4. `PublicStreamGateMiddleware` 必须挂载在 `on_model_call` 而非 `on_reasoning`，因为 `Agent._reasoning_impl` 会在返回 `on_reasoning` 前先把 `completed_response.content` 写入 `self.state.context`。中间件在单步模型流内缓冲文本块，校验 `SteeringQueue` 请求锚点未漂移，调用 `verify_public_text` 与 `verify_delivery` 重写未核实数字或口径表述，并同步覆盖流式分片及 `ChatResponse(is_last=True, metadata={})`，清空供应商原始签名元数据以防多轮重放报错。
  5. `FinanceControlledAgent` 继承 `agentscope.Agent` 并覆写 `_execute_tool_call` 与 `_next_action`。当 `save_explanation_draft` 通过 `delivery_guard`、`request_anchor`、`SteeringQueue` 空队列与 `deadline_at` 同步核验时，将 `ToolResultBlock` 的 `output` 设为 `proof.final_response`、`metadata["final_delivery"]` 设为完整交付凭证，通过单轮标志位在 `on_check_permission` 中拒绝同批次后续并列工具调用，并在 `_next_action` 中直接返回 `Exit(exit_events=[ReplyEndEvent(..., finished_reason=FinishedReason.COMPLETED)])`。全程实现 `0` 次额外大模型调用，且绝不向 `state.context` 注入任何伪造的 `AssistantMsg`。
- [ ] **子智能体 `spawn` 与安全 `fork`。** `foundry/agent_server/subagents.py` 对接 `foundry/analysis_jobs.py` 的 `JobStore`，限制 `max_depth=1` 与 `46` 项 `childTools` 权限。执行 `fork` 克隆父会话 `AgentState.context` 时，显式剔除 `msg.id == parent.state.reply_id` 的当前未完结回复消息，防止子会话启动时触发 `Agent._recover_interrupted_tool_calls()` 误注入中断报错块。

### 可见结果

- [ ] 运行冻结后的 `app/extra/foundry/foundry agent-serve --host 127.0.0.1 --port 0 --var <dir>` 可在无网络、无宿主机 Python 环境下启动本地 HTTP 与 SSE 服务，完整跑通会话创建、工具进程内高速调用、未核实数字流式拦截重写、`save_explanation_draft` 零额外模型调用终局停机，以及 `spawn` 与 `fork` 子任务委派。

### 验证门禁

- [ ] **单元测试。** 运行 `uv run pytest tests/test_agent_terminal_delivery.py tests/test_agent_public_stream.py tests/test_agent_subagents.py tests/test_agent_server_cold_boot.py tests/test_method_skill_contracts.py tests/test_runner.py -v`。其中 `tests/test_agent_terminal_delivery.py` 必须用确定性脚本化 `ChatModelBase` 完整覆盖 `tests/finance_deterministic_terminal_delivery_sdk.mjs` 的全部 `18` 种终局与降级分支，验证保存成功后模型调用次数不再增加、无合成 `assistant` 消息、同轮尾随工具被拒、中途 `SteeringQueue` 插入新指令或超时降级时准确退回常规回复。`tests/test_agent_public_stream.py` 必须完整覆盖 `tests/test_finance_public_stream_runtime.py` 的全部 `6` 种公开流重写与持久化上下文清洗场景。
- [ ] **实机验证。** 执行 `npm --prefix app run foundry` 冻结新二进制，在 `PATH=/usr/bin:/bin`、临时空 `HOME` 且阻断全部外网连接仅保留 `127.0.0.1` 环回 Mock LLM 端点的条件下启动冻结 `app/extra/foundry/foundry agent-serve`，通过真实 HTTP 与 SSE 客户端驱动华宸物业 2026 年 8 月任务完成一次含 `analysis-state`、指标计算、`analysis-script` 沙箱运行、`fork` 子任务与 `save_explanation_draft` 的完整会话。通过标准为全部 SSE 事件序列合法、最终交付凭证落盘、沙箱自检 `--_foundry-runner-self-test` 绿灯、零外网连接尝试，且 `app/extra/foundry` 内所有 Mach-O 二进制均为 `arm64`。
- [ ] **性能验证。** 共校验三项实测指标，均以 7 轮交替采样验证：
  1. 会话内调用 `analysis-state` 的端到端工具分发延迟。主干 CLI 子进程基线中位数为 `1033.42 ms`，范围 `570.89 ms` 至 `2224.41 ms`。冻结 `agent-serve` 进程内分发失败阈值为中位数超过 `80 ms`。
  2. 守护进程冷启动至 `/api/health` 返回 HTTP `200` 耗时。主干 DSH `web` 冷启动基线中位数为 `3033.30 ms`，范围 `2044.76 ms` 至 `5439.88 ms`。冻结 `foundry agent-serve` 冷启动失败阈值为中位数超过 `2200 ms`。
  3. 常规短命令 `app/extra/foundry/foundry --var <dir> task-list` 冷启动回归保护。主干冻结二进制基线中位数为 `1060.43 ms`，范围 `690.20 ms` 至 `1569.76 ms`。引入延迟导入后失败阈值为中位数超过 `1200 ms`，用以确认 `agentscope` 未污染 CLI 顶层导入。

---

## PR-4 接入 Keychain 凭证存储、阿里云 DashScope 与 PolyStrata 本地能力预检

### 依赖与门禁

- [ ] 等待 `PR-3` 合入主干后切出分支。
- [ ] 本 PR 仅交付主进程加密凭证层与后端模型适配器，不改变前端窗口交互，自动化测试全绿即可合入。

### 变更文件

- [ ] 新增 `app/electron/credentials.ts` 与 `app/src/credentials.test.ts`。
- [ ] 修改 `app/electron/ipc/contract.ts`、`app/electron/ipc/register.ts`、`app/electron/preload.ts` 与 `app/src/bridge.ts`，注册 `providersList`、`providerSave`、`providerDelete` 与 `providerPreflight` 四个受控 IPC 通道。
- [ ] 新增 `foundry/agent_server/models.py` 与 `foundry/agent_server/polystrata_preflight.py`，修改 `foundry/agent_server/server.py` 接入运行时模型配置注入。
- [ ] 新增 `tests/test_provider_models.py` 与 `tests/test_polystrata_preflight.py`。

### 构建的单一变更

- [ ] **系统级加密凭证管理。** `app/electron/credentials.ts` 使用 Electron `safeStorage` 对接 macOS Keychain 加密存储各模型供应商 API Key，在文件权限强制为 `0600` 的 `userData/providers.json` 中仅保存 `id`、`kind`、`label`、`baseUrl`、`model`、`contextWindow`、`enabled` 与密文块。渲染进程只能读取 `hasApiKey` 与末尾 4 位掩码脱敏状态，解密后的密钥仅由主进程通过已鉴权的环回内存请求下发给 `foundry agent-serve`，绝不写入明文磁盘或命令行参数。
- [ ] **多供应商 AgentScope 模型路由。** `foundry/agent_server/models.py` 原生封装五类通道，包括使用 `DashScopeChatModel` 支持 `qwen3.5-plus`、`qwen-max` 及百炼托管 `deepseek-v3.2` 流式工具调用与思考块的阿里云百炼 `dashscope`、`deepseek`、`openai`、使用 `AnthropicChatModel` 的 `anthropic`，以及使用 `OpenAIChatModel` 连接默认 `http://127.0.0.1:8080/v1` 或用户显式登记内网推理地址的 `polystrata_local`。
- [ ] **PolyStrata 本地硬件能力预检与 20 秒热槽位亲和调度。** `foundry/agent_server/polystrata_preflight.py` 探测目标端点的 `/v1/models` 与 `/props` 以读取 `n_ctx`、`total_slots`、模型规模及 `--lossless` 标记，并执行三项策略：
  1. 当 `n_ctx < 32768` 时，禁止启动挂载 81 项工具的 `analysis` 席位并返回明确诊断，提示调大 PolyStrata 上下文窗口、改用 `period` 或 `f3` 窄席位，或切换阿里云 DashScope 云端模型。
  2. 当检测到宿主机物理内存低于 `48 GiB` 如 24 GiB 笔记本或本地端点运行有损激进量化模型时，返回分级能力标签 `narrow_only` 并在启用完整 `analysis` 席位前给出精度风险告警。在 `48 GiB` 至 `128 GiB` 以上工作站连接 `--lossless` 35B 或 125B 端点时标记为 `full_analysis_ready`。
  3. 针对 `polystrata_local` 会话，`SubagentJobRuntime` 自动将后台 `analysis-delegate` 并发度限制为 `max(1, total_slots - 1)`，始终为主对话保留 1 个热 KV-cache 槽位以命中 PolyStrata 的 20 秒槽位复用窗口，并为 35B 本地模型提供按 `intake`、`compute`、`delivery` 三阶段将单轮暴露 Schema 控制在 `28` 项以内的工具裁剪开关。

### 可见结果

- [ ] 主进程可通过加密 IPC 存取并校验阿里云 DashScope、DeepSeek、OpenAI、Anthropic 与本地 PolyStrata 配置，磁盘上无任何明文 API Key。调用 `providerPreflight` 时可精准识别本地 `127.0.0.1:8080` PolyStrata 服务的上下文窗口、槽位数与席位适配等级。

### 验证门禁

- [ ] **单元测试。** 运行 `uv run pytest tests/test_provider_models.py tests/test_polystrata_preflight.py -v` 与 `npm --prefix app test`。断言五类供应商的流式 `ToolUseBlock` 与 `ThinkingBlock` 解析一致、`userData/providers.json` 文件权限为 `0600` 且文件字节中搜不到原始密钥明文、`n_ctx=8192` 的本地端点被准确拦截于 `analysis` 席位之外、`total_slots=2` 时后台子任务并发上限被严格锁为 `1`。
- [ ] **实机验证。** 在本地启动模拟 PolyStrata `/v1/models`、`/props` 与 `/v1/chat/completions` 行为的环回测试桩，分别覆盖 `24 GiB` 机器 `n_ctx=16384` 与 `64 GiB` 工作站 `n_ctx=65536, total_slots=2, lossless=true` 两种配置，通过冻结 `foundry agent-serve` 发起预检与完整多步工具调用。通过标准为预检分级结果准确、流式工具调用与 `PublicStreamGateMiddleware` 协同工作无异常，且若环境中配置了 `DASHSCOPE_API_KEY` 或 `DEEPSEEK_API_KEY` 则额外跑通 1 轮真实云端流式工具往返。
- [ ] **性能验证。** 指标为本地环回 `providerPreflight` 探测 `/v1/models` 与 `/props` 并完成能力分级的端到端延迟，探针为 7 轮连续预检计时。主干无本地模型能力预检功能，对标本地环回健康检查低于 `30 ms` 的基准，失败阈值为本地端点可达时 7 轮中位数超过 `50 ms`，或本地端点未启动时连接拒绝超时超过 `500 ms`，严禁阻塞设置界面。

---

## PR-5 用原生 BoardUI React 对话栏替换 DSH `WebContentsView`

### 依赖与门禁

- [ ] 等待 `PR-1`、`PR-3` 与 `PR-4` 全部合入主干后切出分支。
- [ ] **人工评审门禁。** 本 PR 替换用户核心操作区右侧对话栏并在 **设置** 页新增模型与本地 PolyStrata 配置卡片，自动化测试与桌面截图核验通过后，须交操作员在亮色、暗色及 `fa-gold` 与 `blue` 主题色下实机体验确认后方可合入。

### 变更文件

- [ ] 新增 `app/electron/agent/host.ts` 与 `app/electron/agent/client.ts`，在主进程托管 `foundry agent-serve` 生命周期、崩溃自动拉起、会话任务围栏校验及 SSE 到渲染器 IPC 的流式转发。
- [ ] 修改 `app/electron/main.ts`、`app/electron/ipc/contract.ts`、`app/electron/ipc/register.ts`、`app/electron/preload.ts` 与 `app/src/bridge.ts`，保持 `app/electron/csp.ts` 渲染器 `connect-src 'none'` 安全策略不变。
- [ ] 新增 `app/src/views/conversation/ConversationPane.tsx`、`app/src/views/conversation/ConversationPane.css`、`app/src/views/conversation/ConversationComposer.tsx`、`app/src/views/conversation/MessageRow.tsx`、`app/src/views/conversation/ToolStepGroup.tsx`、`app/src/views/conversation/AnswerCard.tsx`、`app/src/views/conversation/AskUserQuestionCard.tsx`、`app/src/views/conversation/SubagentTabs.tsx` 与 `app/src/views/conversation/conversation.test.tsx`。
- [ ] 修改 `app/src/views/Settings.tsx`、`app/src/components/Shell.tsx`、`app/src/components/Workspace.tsx`、`app/src/components/FoundryCommandPalette.tsx` 与 `app/src/components/boardui/foundations/native-cover.ts`。

### 构建的单一变更

- [ ] **原生 BoardUI 对话流与输入器。** `<ConversationPane />` 直接作为 React 弹性分栏挂载在 `app/src/components/Workspace.tsx` 右侧，包含四项子模块：
  1. 输入区 `<ConversationComposer />` 外层包裹 `ec2fe5e` 现有的 `ComposerLoader` 流光组件，键入 `/` 弹出基于 BoardUI `Popover` 的 `22` 项财务快捷指令选择器，键入 `§` 弹出当前草稿修订锚点胶囊如 `基于修订 3`，支持拖拽或选择 `.xlsx`、`.csv`、`.pdf`、`.docx` 附件直接归档入当前任务，并支持在流式生成中途发送补充转向指令或点击 **停止**。
  2. 推理与工具执行态使用 `ec2fe5e` 现有的 `AgentThinking` 与 `ElapsedTimer`，多步工具回执收纳于可展开的 BoardUI `Accordion`。
  3. 财务定制卡片完整对齐并复用主界面组件，其中 `FoundryRow` 渲染归档快照跳转胶囊，`FinanceStageRow` 以 `aria-label="已保存的最终答复"` 渲染经校验的 `final_delivery` 终局结论，`<AnswerCard />` 直接复用 `app/src/components/charts/RankBars.tsx`、`app/src/components/charts/Waterfall.tsx`、`app/src/components/charts/Sparkline.tsx`、`app/src/components/charts/SmallMultiples.tsx`、`app/src/components/Figure.tsx`、`app/src/views/analysis/WhatIfCards.tsx`、`app/src/views/analysis/ScenarioCard.tsx` 与 `app/src/views/analysis/FigureSource.tsx`。所有金额采用 `IBM Plex Mono` 等宽数字排版，点击单元格溯源直接联动打开 `PR-1` 的 `<WorkbookPreviewPane />`。
  4. `<AskUserQuestionCard />` 使用 BoardUI `RadioCard` 与 `CheckboxCard` 承载 `ask_user_question` 挂起问答，`<SubagentTabs />` 使用 BoardUI `Tabs` 实时查看 `spawn` 与 `fork` 子智能体的执行轨迹。
- [ ] **原生模型与本地推理设置面板。** 在 `app/src/views/Settings.tsx` 新增 **模型与推理服务** 分组，支持配置阿里云百炼 DashScope、DeepSeek、OpenAI、Anthropic 与默认地址为 `http://127.0.0.1:8080/v1` 的本地 PolyStrata，提供 **检测连接与本地能力** 按钮并直接展示 `PR-4` 返回的上下文窗口与席位支持等级。
- [ ] **收敛 `useNativeCover`。** 修改 `app/src/components/Workspace.tsx` 与 `app/src/components/boardui/foundations/native-cover.ts`，仅在 `screen === 'formulator'` 时触发原生视图遮罩隐藏逻辑。在月结工作台、经营分析与表格预览界面打开 `⌘K` 命令面板、选择器或模态框时，右侧对话栏全程保持渲染与流式刷新。

### 可见结果

- [ ] 启动桌面应用后，右侧对话栏与左侧工作台共用同一套字体、色彩、圆角与动效体系，切换深浅色或切换 `blue`、`fa-gold` 与自定义主题色时零闪烁同步生效。拖动分栏宽度无原生视图滞后，在对话中输入 `/`、`§`、查看瀑布图回答卡片、点击数字跳入工作簿预览、打开 `⌘K` 命令面板均在同一窗口直接联动。

### 验证门禁

- [ ] **单元测试。** 运行 `npm --prefix app test`、`npm --prefix app run build` 与 `uv run pytest tests/test_finance_terminal_delivery_view.py -v`。`app/src/views/conversation/conversation.test.tsx` 断言 `/` 22 项快捷指令过滤与插入、`§` 修订胶囊绑定、`ask_user_question` 挂起与提交恢复、`FinanceStageRow` 渲染 `final_delivery` 时不生成重复助手消息，以及 `AnswerCard` 内图表与 `FigureSource` 回调触发正常。
- [ ] **实机验证。** 使用 Playwright 驱动 Electron 桌面应用连接本地冻结 `foundry agent-serve` 与确定性环回模型桩，依次在 **设置** 页保存模型配置并运行预检、进入华宸物业 2026 年 8 月任务触发 `/` 快捷指令、流式渲染含 `AnswerCard` 瀑布图与 `save_explanation_draft` 终局答复的完整回合、在流式输出期间按下 `⌘K` 打开命令面板、切换亮暗主题与 `fa-gold` 强调色、点击回答中的数字溯源打开工作簿 `04·合并利润表`。通过标准为全程无控制台报错、`BrowserWindow.getContentView().children` 在 `workbench` 与 `analysis` 界面下原生子视图数量为 `0`、`⌘K` 打开时 `<ConversationPane />` 可见性保持 `visible`、且 CSP `connect-src 'none'` 未被放宽。
- [ ] **性能验证。** 指标一为工作台任务切换至对话栏可输入态耗时，探针为 Playwright 连续 7 次在两个示例任务间切换并计时至输入框 `disabled === false`。主干 DSH `WebContentsView` 会话切换与围栏重绑基线为 `350 ms` 至 `900 ms`，新实现失败阈值为 7 轮中位数超过 `180 ms`。指标二为 120 块流式文本加 6 次工具状态更新期间渲染进程超过 `50 ms` 的长任务次数，探针为 Chromium `PerformanceObserver`，失败阈值为出现任何单帧阻塞超过 `50 ms` 的长任务。

---

## PR-6 迁移 283 槽位评测观察器并彻底清退 `@deepseek-ai/dsh` 与客户端补丁

### 依赖与门禁

- [ ] 等待 `PR-5` 经操作员人工评审合入主干后切出分支。
- [ ] 本 PR 完成评测工具链切换与历史 DSH 代码整波清退，自动化测试、独立包校验与离线打包门禁全绿即可合入。

### 变更文件

- [ ] 新增 `tools/verify_finance_evals_agent.py` 与 `tools/verify_method_skill_session_agent.py`。
- [ ] 修改 `tools/verify_finance_evals.py`、`tools/verify_method_skill_session.py`、`tools/verify_desktop_sessions.cjs`、`tools/verify_desktop_workbench.cjs`、`tools/verify_finance_professional_app.cjs`、`tools/verify_native_workspace.cjs` 与 `tools/verify_standalone_bundle.cjs`。
- [ ] 将 `FormulatorHost` 仍需使用的 `Pane` 与 `bounds` 辅助函数由 `app/electron/harness/pane.ts` 与 `app/electron/harness/bounds.ts` 收敛迁入 `app/electron/formulator-pane.ts` 并更新 `app/electron/formulator.ts`。
- [ ] 删除 `dsh-plugin/` 全部 21 个文件、`app/harness-client/` 全部 3 个文件、`app/electron/harness/` 全部 12 个文件、`app/scripts/fetch-harness.mjs`、`app/scripts/adapt-harness-client.mjs`、`tools/verify_finance_evals.mjs`、`tools/verify_method_skill_session.mjs`、`tests/finance_deterministic_terminal_delivery_sdk.mjs`、`tests/test_harness.py`、`tests/test_harness_dependency_pins.py`、`tests/test_harness_pin.py`、`tests/test_harness_readonly_presets.py`、`tests/test_plugin.py` 与 `tests/test_real_load.py`。
- [ ] 修改 `app/electron-builder.yml`、`app/package.json`、`app/scripts/check-packaged-bundle.cjs`、`.github/workflows/ci.yml` 与 `tests/test_app.py`。

### 构建的单一变更

- [ ] **283 槽位财务专业评测观察器无损移植。** `tools/verify_finance_evals_agent.py` 与 `tools/verify_method_skill_session_agent.py` 直接驱动 `foundry.agent_server` 的 `FinanceControlledAgent` 与全部四层中间件，输出与原 `.mjs` 观察器字段结构完全一致的 `report.json`，完整包含工具调用序列、公开流重写记录、租约事件、技能加载轨迹与终局保存凭证。在 `tools/finance_professional_eval.py` 体系下注册全新候选标识 `candidate_id="agentscope-2.0.13-v1"`，完整保留仓库已冻结的历史 DSH 评测基线产物不做篡改，支持直接与历史冻结基线做逐槽位回归比对。
- [ ] **彻底清退 DSH 运行时、客户端猴子补丁与 CI 6 GB 堆构建步骤。** 从 `app/electron-builder.yml` 移除 `extra/dsh` 与 `dsh-plugin` 资源打包项，从 `app/package.json` 移除 `harness` 与 `harness:check` 脚本，从 `.github/workflows/ci.yml` 移除耗时 8 至 16 分钟且需 `NODE_OPTIONS=--max-old-space-size=6144` 的 `Stage pinned harness` 缓存与安装步骤。在 `app/scripts/check-packaged-bundle.cjs` 与 `tools/verify_standalone_bundle.cjs` 中改为强制断言包内不存在 `Resources/dsh`、`Resources/dsh-plugin`、`x86_64` 二进制、任何 `*_API_KEY*` 文件或外部 CDN URL，并强制验证 `Resources/foundry` 内置的离线 `tiktoken_cache` 完整性。

### 可见结果

- [ ] 仓库源码与打包产物 `FA Foundry.app` 中不再含有任何 `@deepseek-ai/dsh*`、`dsh-univer-office`、`dsh-plugin` 或 `app/harness-client` 代码与文件。CI 构建无需拉取或缓存任何 DSH npm 树，整套 `pytest`、`vitest`、双 `tsc` 类型检查、桌面 Playwright 验收及离线独立包门禁全部通过。

### 验证门禁

- [ ] **单元测试。** 运行完整测试套件 `uv run pytest -v --durations=25` 通过 `tests/test_app.py` 联动跑完 `vitest` 与两个 `tsc` 工程，并运行 `uv run pytest tests/test_verify_finance_evals_observer.py tests/test_finance_professional_eval.py -v`。断言全部测试通过，且源码树检索 `@deepseek-ai/dsh`、`dsh-univer-office`、`adapt-harness-client` 在生产代码中命中数为 `0`。
- [ ] **实机验证。** 完整执行冷构建链路 `npm --prefix app run foundry && npm --prefix app run formulator:check && npm --prefix app run formulator:gate && npm --prefix app run package`，随后运行 `node app/scripts/check-packaged-bundle.cjs "app/release/mac-arm64/FA Foundry.app"`、`node tools/verify_standalone_bundle.cjs`、`node tools/verify_desktop_workbench.cjs`、`node tools/verify_desktop_sessions.cjs` 与 `uv run python tools/verify_finance_evals.py --smoke`。通过标准为打包出的 `FA Foundry.app` 在断网加空 `HOME` 沙箱中冷启动成功、示例任务对话与表格预览闭环绿灯、`tools/verify_finance_evals_agent.py` 产出的 `report.json` 通过 `tools/finance_professional_eval.py` Schema 与槽位评分器核验。
- [ ] **性能验证。** 指标一为已打包 `FA Foundry.app/Contents/Resources` 总磁盘占用，探针为包目录精确字节统计脚本。主干 `/Applications/FA Foundry.app/Contents/Resources` 基线中 `dsh` 占 `343.38 MiB`、`dsh-plugin` 占 `0.43 MiB`、`foundry` 占 `68.38 MiB`，三项合计 `412.19 MiB`。清退 `dsh` 与 `dsh-plugin` 并计入 `agentscope` 冻结增量后，失败阈值为 `Resources/foundry` 超过 `145 MiB`，即三项合计必须净缩减不少于 `265 MiB` 且删除文件数不少于 `12,000` 个。指标二为 CI 冷缓存准备阶段耗时，主干 `npm run harness` 冷安装在 GitHub Runner 上基线为 `8` 至 `16` 分钟，删除后该步骤耗时归零，整条 CI 流水线总时长不得超过 `48` 分钟。

---

## 当前仍未实证的事项

以下三项受限于当前会话权限、外部凭证或本机物理内存容量，尚属未实证状态，须在对应 PR 执行阶段补齐实测证据：

1. **未实证 Apple 公证服务对新增 Python 原生扩展的在线票据签发。** 本地已实证 CPython `3.14.2` arm64 下 `agentscope==2.0.13` 及其传递依赖 `grpcio==1.86.1`、`pydantic-core==2.50.5`、`cryptography==51.0.1` 全部为标准预编译 `macosx_11_0_arm64` 轮子，与现有 `signing/sign-macho-only.cjs` 签名模型一致，但尚未在持有 `CSC_NAME` 开发者证书与 `notarytool` 凭据的发布机上对新冻结包执行真实 `npm --prefix app run package:signed && npm --prefix app run notarize`。该项在 `PR-3` 与 `PR-6` 发布前验证。
2. **未实证 283 槽位线上真实大模型全量评测得分对比。** 新 Python 评测观察器与 `FinanceControlledAgent` 的 `18` 种确定性终局契约可在离线脚本模型上 100% 实证，但以 `candidate_id="agentscope-2.0.13-v1"` 接入真实云端百炼 DashScope 或 DeepSeek API 跑满全部 `283` 个冻结业务槽位的耗时、Token 消耗与通过率分布，须在 `PR-6` 合入后触发完整线上评测集实测对比。
3. **未实证 48 GiB 至 128 GiB 工作站上 PolyStrata `--lossless` 35B 与 125B 模型的实机吞吐与工具调用准确率。** 当前测速机器为 `24 GiB` 内存的 Apple M4，无法在不发生内存交换的前提下装载约需 `23 GB` 至 `38 GB` 权重加 `32K` KV-cache 的无损 `--lossless` 35B 或 125B 权重。`PR-4` 的能力预检器已针对 `24 GiB` 机器在边界处做了拦截与窄席位降级保护，高配 Apple Silicon 工作站或内网推理服务器上的 81 工具长对话实机吞吐须在目标硬件上实测验收。
