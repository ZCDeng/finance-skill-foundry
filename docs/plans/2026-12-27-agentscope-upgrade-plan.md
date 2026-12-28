# 用 AgentScope 2.0、BoardUI 原生视图与多模型路由替换 DSH 的多 PR 升级计划

日期为 2026-12-29。版本为第 2 版，已完整并入三路跨厂商对抗复核与本地独立探针实证的全部 14 项修正。基线为 `origin/main` 提交 `ec2fe5e`，对应 PR #193 合入后的 `0.15.0-beta.1`，该基线已完成 BoardUI MIT 组件栈重构。本文档是可执行的多 PR 核对清单，实施须在操作员确认产品边界并下达启动指令后按序启动。

## 目标与架构变更摘要

本计划的目标是在不回退财务确定性校验、离线零外联打包门禁与 283 槽位专业评测基线的前提下，彻底移除闭源预发布包 `@deepseek-ai/dsh@0.1.1-rc.2` 及其捆绑的 `dsh-univer-office@0.1.0-alpha.4`，切换为内嵌于冻结二进制 `app/extra/foundry/foundry` 的阿里云 `agentscope[model-ollama,model-gemini]==2.0.13` 本地守护进程 `foundry agent-serve`、基于现有 BoardUI 组件栈的原生 React 对话与表格预览界面，以及完整覆盖千问、非千问主流商用大模型与本地及云端开源大模型的多协议模型路由层。

本方案不引入 `simplexai-labs/linger` 运行时。实测代码审计表明 Linger 采用带商业托管限制的 Modified Apache-2.0 许可证，其运行时强绑定 Go 网关、PostgreSQL 17 `pgvector`、桌面 CUA 截屏控制循环与跨会话偏好记忆，同 FA Foundry 的本地无数据库任务目录及零幻觉财务铁律正面冲突。`simplexai-labs/PolyStrata` 采用纯 MIT 许可证且暴露 OpenAI 兼容接口 `http://127.0.0.1:8080/v1`，作为通用本地与内网推理通道的一个可选预设配置接入，不在安装包内捆绑数十 GB 权重或 Xcode Metal 编译链。

### 最新主干 `ec2fe5e` 与复核实证对计划的约束

1. `app/package.json` 已移除 `radix-ui`、`lucide-react`、`cmdk` 与 `react-day-picker`。所有新增前端界面必须直接构建在 `app/src/components/boardui/`、`react-aria-components@^1.23.0`、`@remixicon/react@^4.9.0`、`motion@^15.0.3` 与 `@tanstack/react-table@^9.3.8` 之上，保持零新增前端 npm 包。
2. `ec2fe5e` 已内置 `app/src/components/boardui/application/agent-thinking.tsx` 与 `app/src/components/boardui/application/composer-loader.tsx`，并交付了 `foundry/workbook_preview.py` 与 `app/src/views/analysis/WorkbookBrowser.tsx`。工作簿预览与对话栏迁回主渲染进程后，`workbench`、`analysis` 与 `preview` 三个主界面不再挂载任何 `WebContentsView`。`app/src/components/boardui/foundations/native-cover.ts` 仅对 `formulator` 界面生效，打开 `⌘K` 命令面板或下拉菜单时不再隐藏右侧对话栏。
3. `app/scripts/build-formulator.mjs` 会安装根工程并基于 `app/scripts/source-hash.mjs` 校验 `foundry/` 哈希。为防止 `agentscope` 及其 90 余个依赖包膨胀 `709.50 MiB` 的 `Resources/formulator` 或破坏 `formulator:check`，必须把 `agentscope[model-ollama,model-gemini]==2.0.13` 放入 `pyproject.toml` 的 `[project.optional-dependencies]` `agent` 分组，仅在 `app/scripts/build-foundry.mjs` 与开发测试环境中安装，并在 `source-hash.mjs` 中将 `foundry/agent_server/` 与 `foundry/resources/tiktoken_cache/` 排除在 Formulator 源码哈希之外。
4. 仓库内 `foundry/resources/dsh-plugin/` 存有与顶层 `dsh-plugin/` 完全镜像的 `23` 个受跟踪文件，由 `tests/test_packaged_resources.py` 与 `tests/test_r4_finance_tool_contracts.py` 强制校验一致。在 `PR-6` 彻底删除两处目录前，`PR-1` 与 `PR-2` 对 `dsh-plugin/` 的任何修改必须同步更新镜像目录。

## 原型实证与主干性能基线

所有未知技术分支均已通过隔离原型与线上包实测收口。性能基线采集自 10 核 24 GiB 内存的 Apple M4 机器，被测包为 `ec2fe5e` 构建的 `/Applications/FA Foundry.app`。测试期间系统起始 1、5、15 分钟平均负载为 `33.24, 15.05, 9.34`，结束平均负载为 `25.03, 16.45, 10.45`。所有对比项均执行 7 轮 A 与 B 交替采样，全部 70 次采样错误数为 `0`：

1. **已打包应用体积实测。** `/Applications/FA Foundry.app` 当前包含 `Resources/dsh` 共 `13,204` 个文件、`343.38 MiB`，其中 `dsh-univer-office` 生态占 `246.70 MiB`，`@deepseek-ai/dsh*` 核心与依赖占 `96.68 MiB`。`Resources/dsh-plugin` 占 `0.43 MiB`，`Resources/foundry` 占 `68.38 MiB`，`Resources/formulator` 占 `709.50 MiB`，`Resources/app.asar` 占 `81.84 MiB`。
2. **Python 3.14 arm64 依赖与扩展解析实测。** 在隔离虚拟环境中以 CPython `3.14.2` 安装 `agentscope[model-ollama,model-gemini]==2.0.13`、`duckdb>=1.5.5,<1.6` 与 `openpyxl>=3.1`，完整解析并预编译安装 `agentscope==2.0.13`、`ollama==0.6.5`、`google-genai==3.12.0`、`dashscope==2.1.8`、`openai==3.76.1`、`anthropic==2.25.0`、`pydantic-core==2.50.5`、`grpcio==1.86.1`、`cryptography==51.0.1`、`mcp==2.4.1`、`starlette==1.11.2`、`uvicorn==0.58.0` 与 `tiktoken==0.14.0`，零源码编译冲突。
3. **开源 `@univerjs/*` 依赖审计实测。** 检查 npm 注册表确认 `@univerjs/presets@1.7.0` 传递依赖 `@univerjs/telemetry@1.7.0`、`@univerjs/network@1.7.0` 与 `@univerjs/engine-formula@1.7.0`，既引入遥测外联风险，又会在前端重算公式并覆盖 Excel 归档缓存值，因此直接扩展现有的 `foundry/workbook_preview.py` 与 BoardUI 表格视图。
4. **73 项工具 Schema 容量与 Token 计数实测。** 提取 `dsh-plugin/analysis.js` 真实 `73` 项工具 Schema 实测得原始 UTF-8 为 `175,473` 字节，`agentscope==2.0.13` 默认按 UTF-8 字节除以 4 估算为 `45,858` tokens，从未调用 `tiktoken`，对中文财务文本估算 `880` tokens 而 `tiktoken` `o200k_base` 实为 `1,240` tokens。在 `context_size=32768` 模型上挂载全量 73 项工具后，首条消息前执行上下文检查即抛出 `RuntimeError` 提示系统提示词超出 `26,214.4` tokens 压缩阈值。因此全量 81 工具席位硬性门槛必须定为有效上下文 `>=65536`，`32768` 至 `65535` 开源模型必须启用按序列化 token 预算低于 `12,000` tokens 的动态分组工具集，且必须显式覆写 `count_tokens` 采用离线 `o200k_base`。
5. **非千问与开源模型协议兼容性实测。** 实测确认 `OpenAIChatModel` 在无环境变量且 `api_key=""` 时抛 `OpenAIError`，流式遇到 `tool_call.id=None` 时抛 `ValidationError`，内联 `<think>...</think>` 会留在 `TextBlock`，`OpenAIChatFormatter` 默认把纯文本 `content` 格式化为分块列表且丢弃 `ThinkingBlock`。`DashScopeChatFormatter` 默认 `supports_thinking_input=False` 丢弃百炼托管 DeepSeek、GLM 与 Kimi 的 `reasoning_content`，需显式开启 `application/x-thinking`。`OllamaChatModel` 忽略 `ToolChoice(mode="none")` 仍下发全部工具列表且不传 `options.num_ctx`。Anthropic 与 Gemini 的重放签名分别位于 `ThinkingBlock.model_extra["signature"]` 与 `ToolCallBlock.id` 的 `gemini_ts:` 前缀而非 `ChatResponse.metadata`。所有协议适配均已在 `PR-3` 与 `PR-4` 中逐项定着。
6. **工具分发、工作簿预览与冷启动基线实测。** 在华宸物业 2026 年 8 月示例任务上，主干 CLI 子进程调用 `foundry analysis-state` 的 7 轮中位数为 `1033.42 ms`，范围 `570.89 ms` 至 `2224.41 ms`，常驻 Python 环回线程池进程内调用 `AnalysisStore.state()` 的 7 轮中位数为 `23.52 ms`，范围 `20.98 ms` 至 `163.25 ms`。`04·合并利润表` 预览在主干 Univer 容器构建的 7 轮中位数为 `3126.53 ms`，范围 `2332.55 ms` 至 `4122.29 ms`，另加网关单次冷启动 `2660.32 ms`。常驻 Python 环回调用 `FinanceFiles.range_preview` 的 7 轮中位数为 `762.25 ms`，范围 `534.37 ms` 至 `1717.73 ms`。主干 DSH `web` 冷启动至 HTTP `200` 的 7 轮中位数为 `3033.30 ms`，范围 `2044.76 ms` 至 `5439.88 ms`。主干冻结 `foundry task-list` 冷启动的 7 轮中位数为 `1060.43 ms`，范围 `690.20 ms` 至 `1569.76 ms`。

## 合入顺序与 PR 依赖图

整套升级拆分为 6 个独立可验证的 PR，按 `PR-1`、`PR-2`、`PR-3`、`PR-4`、`PR-5`、`PR-6` 顺序合入主干：

```mermaid
flowchart LR
	MAIN["main ec2fe5e"] --> PR1["PR-1 原生工作簿预览替换 Univer 需人工评审交互"]
	MAIN --> PR2["PR-2 语言无关工具契约与 Python 数值投影器"]
	PR2 --> PR3["PR-3 冻结 foundry agent-serve 与财务确定性门禁"]
	PR3 --> PR4["PR-4 Keychain 凭证与全生态多模型及开源引擎路由"]
	PR1 --> PR5["PR-5 BoardUI 原生对话栏与多模型设置页替换 DSH 需人工评审交互"]
	PR3 --> PR5
	PR4 --> PR5
	PR5 --> PR6["PR-6 迁移多模型 283 槽位评测控制器并清退全部 DSH 资产"]
```

### 分支拓扑、人工评审门禁与文件归属边界

各 PR 的分支基线、合入门禁与独占文件范围如下：

1. **`PR-1`** 直接自 `main` 提交 `ec2fe5e` 切出独立分支，不依赖其他 PR。因改变工作簿预览交互界面，**合入前须经操作员人工评审**。允许修改文件为 `foundry/workbook_preview.py`、`foundry/finance_files.py`、`foundry/finance_cli.py`、`app/electron/reads.ts`、`app/electron/source-locator.ts`、`app/electron/ipc/contract.ts`、`app/electron/ipc/register.ts`、`app/electron/preload.ts`、`app/electron/main.ts`、`app/src/bridge.ts`、`app/src/App.tsx`、`app/src/views/Preview.tsx`、`app/src/components/Workspace.tsx`、`dsh-plugin/package.json`、`foundry/resources/dsh-plugin/package.json`、`app/scripts/fetch-harness.mjs`、`app/scripts/check-packaged-bundle.cjs`、`tools/verify_standalone_bundle.cjs`、`app/tests/source-locator.test.ts`、`app/tests/source-locator-ipc.test.ts`、`app/tests/harness.test.ts`、`app/tests/packaged-bundle.test.ts`、`tests/test_packaged_resources.py` 与 `tests/test_harness_dependency_pins.py`。允许新增文件为 `app/src/views/WorkbookPreviewPane.tsx`、`app/src/views/WorkbookPreviewPane.css` 与 `tests/test_workbook_sheet_preview.py`。允许删除文件为 `app/electron/univer.ts`。
2. **`PR-2`** 直接自 `main` 提交 `ec2fe5e` 切出独立分支，可与 `PR-1` 并行开发且文件集合完全正交。不改变用户界面，无需人工交互门禁。允许新增路径为 `foundry/resources/tool_contracts/` 目录、`foundry/tool_contracts.py`、`foundry/model_result.py` 与 `tests/test_tool_contracts_and_model_result_parity.py`。允许修改文件为 `dsh-plugin/index.js`、`dsh-plugin/analysis.js`、`dsh-plugin/finance-tools.js`、`foundry/resources/dsh-plugin/index.js`、`foundry/resources/dsh-plugin/analysis.js` 与 `foundry/resources/dsh-plugin/finance-tools.js`。
3. **`PR-3`** 等待 `PR-2` 合入后切出分支，不改变前端交互，无需人工交互门禁。允许修改文件为 `pyproject.toml`、`foundry/cli.py`、`app/scripts/build-foundry.mjs`、`app/scripts/build-formulator.mjs`、`app/scripts/source-hash.mjs` 与 `.github/workflows/ci.yml`。允许新增路径为 `foundry/resources/tiktoken_cache/`、`foundry/agent_server/__init__.py`、`foundry/agent_server/agent.py`、`foundry/agent_server/builtins.py`、`foundry/agent_server/compaction.py`、`foundry/agent_server/dispatcher.py`、`foundry/agent_server/middlewares.py`、`foundry/agent_server/protocol.py`、`foundry/agent_server/server.py`、`foundry/agent_server/subagents.py`、`foundry/agent_server/token_counter.py`、`tests/test_agent_server_cold_boot.py`、`tests/test_agent_terminal_delivery.py`、`tests/test_agent_public_stream.py` 与 `tests/test_agent_subagents.py`。
4. **`PR-4`** 等待 `PR-3` 合入后切出分支，不改变现有页面交互，无需人工交互门禁。允许修改文件为 `foundry/agent_server/server.py`、`foundry/agent_server/subagents.py`、`foundry/agent_server/middlewares.py`、`app/electron/ipc/contract.ts`、`app/electron/ipc/register.ts`、`app/electron/preload.ts` 与 `app/src/bridge.ts`。允许新增文件为 `foundry/agent_server/models.py`、`foundry/agent_server/openai_compat.py`、`foundry/agent_server/endpoint_preflight.py`、`foundry/agent_server/tool_groups.py`、`app/electron/credentials.ts`、`tests/test_provider_models.py`、`tests/test_openai_compat_wire.py`、`tests/test_endpoint_preflight.py` 与 `app/tests/credentials.test.ts`。
5. **`PR-5`** 等待 `PR-1`、`PR-3` 与 `PR-4` 全部合入后切出分支。因替换右侧主对话栏并在 **设置** 页新增多模型与开源引擎配置交互，**合入前须经操作员人工评审**。允许修改文件为 `app/electron/main.ts`、`app/electron/ipc/contract.ts`、`app/electron/ipc/register.ts`、`app/electron/preload.ts`、`app/src/bridge.ts`、`app/src/App.tsx`、`app/src/components/Shell.tsx`、`app/src/components/Workspace.tsx`、`app/src/components/FoundryCommandPalette.tsx`、`app/src/components/boardui/foundations/native-cover.ts`、`app/src/views/Settings.tsx` 与 `tests/test_finance_terminal_delivery_view.py`。允许新增文件为 `app/electron/agent/host.ts`、`app/electron/agent/client.ts`、`app/electron/agent/workspace.ts`、`app/src/views/conversation/ConversationPane.tsx`、`app/src/views/conversation/ConversationPane.css`、`app/src/views/conversation/ConversationComposer.tsx`、`app/src/views/conversation/MessageRow.tsx`、`app/src/views/conversation/ToolStepGroup.tsx`、`app/src/views/conversation/AnswerCard.tsx`、`app/src/views/conversation/AskUserQuestionCard.tsx`、`app/src/views/conversation/SubagentTabs.tsx` 与 `app/tests/conversation.test.tsx`。
6. **`PR-6`** 等待 `PR-5` 经人工评审合入后切出分支，完成多模型评测工具链切换与历史 DSH 资产整波清退，无需额外交互门禁。允许新增文件为 `tools/verify_finance_evals_agent.py`、`tools/verify_method_skill_session_agent.py` 与 `app/electron/formulator-pane.ts`。允许修改路径为 `foundry/cli.py`、`foundry/harness.py`、`foundry/host_profile.py`、`tools/finance_professional_eval.py`、`tools/finance_supplement_eval.py`、`tools/report_finance_professional_release.py`、`tools/verify_finance_mutation_pipeline.py`、`tools/verify_finance_evals.py`、`tools/verify_method_skill_session.py`、`tools/verify_desktop_sessions.cjs`、`tools/verify_desktop_workbench.cjs`、`tools/verify_finance_professional_app.cjs`、`tools/verify_native_workspace.cjs`、`tools/verify_standalone_bundle.cjs`、`app/electron-builder.yml`、`app/package.json`、`app/scripts/check-packaged-bundle.cjs`、`app/scripts/check-packaged-font.cjs`、`app/electron/formulator.ts`、`.github/workflows/ci.yml`、`tests/test_app.py`、`app/tests/` 下保留的桌面行为测试与 `tests/` 下保留的财务运行时行为测试。允许删除路径为 `dsh-plugin/` 全部 23 个文件、`foundry/resources/dsh-plugin/` 全部 23 个文件、`app/harness-client/` 全部 3 个文件、`app/electron/harness/` 全部 12 个文件、`app/scripts/fetch-harness.mjs`、`app/scripts/adapt-harness-client.mjs`、`tools/verify_finance_evals.mjs`、`tools/verify_method_skill_session.mjs`、`tests/finance_deterministic_terminal_delivery_sdk.mjs`、`tests/finance_method_read_order_sdk.mjs`、`tests/finance_public_stream_runtime.mjs`、`tests/finance_public_stream_sdk.mjs`、`tests/finance_terminal_delivery_view.mjs`、`tests/test_harness.py`、`tests/test_harness_dependency_pins.py`、`tests/test_harness_pin.py`、`tests/test_harness_readonly_presets.py`、`tests/test_plugin.py`、`tests/test_real_load.py`、`app/tests/client-adapter.test.ts`、`app/tests/embedded-client.test.ts`、`app/tests/embedded-layout.test.ts`、`app/tests/skin.test.ts` 与 `app/tests/wiring.test.ts`。

---

## PR-1 用原生工作簿预览替换 `dsh-univer-office` 网关

### 依赖与门禁

- [ ] 直接从 `main` 提交 `ec2fe5e` 切出独立分支，不等待其他 PR。
- [ ] **人工评审门禁。** 本 PR 改变工作簿只读预览的交互形态，自动化检查全部通过后须交操作员在桌面窗口实机确认，批准后方可合入。

### 变更文件

- [ ] 修改 `foundry/workbook_preview.py`、`foundry/finance_files.py` 与 `foundry/finance_cli.py`，新增整表元数据、合并单元格跨度与目标区域居中分页读取能力。
- [ ] 修改 `app/electron/reads.ts`、`app/electron/source-locator.ts`、`app/electron/ipc/contract.ts`、`app/electron/ipc/register.ts`、`app/electron/preload.ts`、`app/electron/main.ts`、`app/src/bridge.ts` 与 `app/src/App.tsx`，将 `previewOpen` 由启动外部 Univer HTTP 网关改为基于 `task` 与 `sha256` 摘要授权的进程内数据读取，保持渲染进程零宿主机路径暴露。
- [ ] 删除 `app/electron/univer.ts`，修改 `app/src/views/Preview.tsx` 与 `app/src/components/Workspace.tsx`，新增 `app/src/views/WorkbookPreviewPane.tsx` 与 `app/src/views/WorkbookPreviewPane.css`。
- [ ] 同步修改 `dsh-plugin/package.json` 与镜像文件 `foundry/resources/dsh-plugin/package.json`，并更新 `app/scripts/fetch-harness.mjs`、`app/scripts/check-packaged-bundle.cjs`、`tools/verify_standalone_bundle.cjs`、`app/tests/source-locator.test.ts`、`app/tests/source-locator-ipc.test.ts`、`app/tests/harness.test.ts`、`app/tests/packaged-bundle.test.ts`、`tests/test_packaged_resources.py` 与 `tests/test_harness_dependency_pins.py`，新增 `tests/test_workbook_sheet_preview.py`。

### 构建的单一变更

- [ ] 在 `foundry/workbook_preview.py` 中新增 `preview_workbook_sheet`，返回工作簿全部工作表名称列表 `sheets`、当前工作表总行列边界 `sheet_bounds`、包含 `min_row`、`min_col`、`row_span` 与 `col_span` 的合并单元格跨度数组 `merged_spans`，以及当前分页窗口的 `WorkbookCellPreview` 数组。传入 `focus_range` 如 `D12:F18` 时自动将分页窗口居中包裹目标区域。
- [ ] 在主进程读取层按不可变 `sha256` 维护容量上限为 `4` 本工作簿的内存缓存，不向磁盘写入 `.univer` 容器，不启动任何额外监听端口。
- [ ] 使用 BoardUI `Tabs`、语义 `<table>`、`IBM Plex Mono` 等宽对齐数字样式与单元格公式检查栏构建 `<WorkbookPreviewPane />`，完整展示单元格的 `display`、`cached_value`、`formula` 与 `exact` XML 十进制原值，支持点击数字溯源定位器自动滚入并高亮目标 `excel_range`，并从 `app/src/components/Workspace.tsx` 移除 `preview` 屏幕的原生视图挖空逻辑。
- [ ] 从 `dsh-plugin/package.json` 与 `foundry/resources/dsh-plugin/package.json` 同步删除 `dsh-univer-office` 依赖，彻底消除 `246.70 MiB` 打包体积与 `2026-11-15` 试用许可证到期水印隐患。

### 可见结果

- [ ] 用户在报告、看板或数字溯源弹窗中点击任意 Excel 单元格引用时，主区立即在同一个 React 窗口内打开只读表格视图。顶部栏保留 **关闭预览** 按钮、任务名称与资料 `sha256` 摘要，工作表标签可切换全部工作表，被引用单元格区域带主题强调色高亮框，选中公式单元格时公式栏同时显示公式文本与 Excel 归档缓存值。打开 `⌘K` 命令面板时底层表格不再闪烁消失，系统 `lsof` 中不再出现 `dsh-univer-gateway` 端口。

### 验证门禁

- [ ] **单元测试。** 运行 `uv run pytest tests/test_workbook_sheet_preview.py tests/test_workbook_bindings.py tests/test_packaged_resources.py tests/test_harness_dependency_pins.py -v` 与 `npm --prefix app test`。断言合并单元格 `row_span` 与 `col_span` 计算准确、无缓存值公式返回原公式且不抛异常、`sha256` 不匹配或越界路径被拒绝、渲染器返回载荷不含任何宿主机绝对路径，且镜像资源一致性测试全绿。
- [ ] **实机验证。** 重新执行 `npm --prefix app run harness`、`npm --prefix app run foundry`、`npm --prefix app run formulator` 与 `npm --prefix app run package`，运行 `node tools/verify_standalone_bundle.cjs` 及 Playwright 用例打开华宸物业 2026 年 8 月示例任务，从 `FigureSource` 点击跳转 `04·合并利润表!C8:E14`。通过标准为页面在无外网环境下渲染出全部 `14` 个工作表标签、`C8:E14` 处于视口内并带高亮态、公式栏显示原公式与缓存值、打开 `⌘K` 面板时表格 DOM 保持可见，且运行期 `lsof -nP -iTCP -sTCP:LISTEN` 不存在 `univer` 监听进程。
- [ ] **性能验证。** 指标一为 `华宸物业_2026年08月_月结财务套表_GL-AP-AR-CF.xlsx` 的 `04·合并利润表` 首次打开完整预览耗时，探针为 7 轮冷缓存交替计时脚本。主干 Univer 容器打开基线中位数为 `3126.53 ms`，范围 `2332.55 ms` 至 `4122.29 ms`，该基线尚不含网关冷启动 `2660.32 ms`。新实现首次打开失败阈值为中位数超过 `1200 ms`，同一 `sha256` 二次切表失败阈值为超过 `80 ms`。指标二为打包产物 `Resources/dsh` 目录体积，主干基线为 `343.38 MiB`，失败阈值为超过 `110 MiB`，必须至少削减 `233 MiB`。

---

## PR-2 抽离语言无关的 85 项工具契约并移植 Python 精确数值投影器

### 依赖与门禁

- [ ] 直接从 `main` 提交 `ec2fe5e` 切出独立分支，可与 `PR-1` 并行推进。
- [ ] 本 PR 不改变用户可见交互，自动化门禁全绿即可合入。

### 变更文件

- [ ] 新增 `foundry/resources/tool_contracts/period_tools.json`、`foundry/resources/tool_contracts/f3_tools.json`、`foundry/resources/tool_contracts/analysis_tools.json`、`foundry/resources/tool_contracts/finance_tools.json`、`foundry/resources/tool_contracts/seat_rosters.json` 与 `foundry/resources/tool_contracts/shortcuts.json`。
- [ ] 新增 `foundry/tool_contracts.py` 与 `foundry/model_result.py`。
- [ ] 同步修改 `dsh-plugin/index.js`、`dsh-plugin/analysis.js`、`dsh-plugin/finance-tools.js` 及其镜像文件 `foundry/resources/dsh-plugin/index.js`、`foundry/resources/dsh-plugin/analysis.js` 与 `foundry/resources/dsh-plugin/finance-tools.js`，使其统一从 `foundry/resources/tool_contracts/` 读取 Schema、席位白名单与快捷指令定义。
- [ ] 新增跨语言一致性测试 `tests/test_tool_contracts_and_model_result_parity.py`。

### 构建的单一变更

- [ ] 将 `period` 席位 `11` 项工具、`f3` 席位 `1` 项工具、`analysis` 席位 `73` 项领域工具加 `skill`、`todo_write`、`ask_user_question`、`create_goal`、`update_goal`、`get_goal`、`exit_plan_mode` 与 `web_search` 共 `8` 项内置协作工具、受任务工作区围栏约束的 `author` 席位工具、`childTools` 子智能体精确 `45` 项工具白名单、以及 `22` 项 `/` `FINANCE_SHORTCUTS` 统一固化为版本化 JSON Schema 资源。在 `seat_rosters.json` 中显式登记 `master-map-confirm`、`detail-confirm` 与 `workbook-rollforward-apply` 等仅限经理窗口 IPC 调用的禁止暴露命令，同时预标每项工具的序列化字节数、`intake` 或 `compute` 或 `delivery` 阶段分组标记，以及状态变更互斥标记 `mutates_state`。
- [ ] 在 `foundry/model_result.py` 中完整移植 `dsh-plugin/model-result.js` 的三项契约函数，包括使用 `Decimal` 解析 JSON 数值并保留 28 位十进制精度且拒绝二进制浮点降级的 `parse_exact_json`、在 48 KB 预算内采用 `{"$r": [...], "$v": [...]}` 字典驻留无损压缩表格并在超预算时附带精确总行数与稳定截断摘要的 `tabular_result`，以及分离面向模型精简回执与面向前端卡片完整审计载荷的 `save_receipt_result`。

### 可见结果

- [ ] `foundry.tool_contracts`、顶层 `dsh-plugin/` 与镜像 `foundry/resources/dsh-plugin/` 共享同一份 JSON Schema 真源。给定任意 `foundry` 财务工具输出 JSON，`foundry.model_result.project_tool_output` 与 `dsh-plugin/model-result.js` 产出逐字节语义一致的模型文本与前端元数据。

### 验证门禁

- [ ] **单元测试。** 运行 `uv run pytest tests/test_tool_contracts_and_model_result_parity.py tests/test_r4_finance_tool_contracts.py tests/test_packaged_resources.py tests/test_analysis_plugin.py tests/test_plugin.py -v` 与 `node --test dsh-plugin/test.mjs`。断言全部工具 Schema 字段、必填项、枚举值与 `45` 项 `childTools` 集合 100% 匹配，顶层与 `foundry/resources/dsh-plugin/` 镜像完全一致，经理专属命令零泄漏至任何助手席位，50 组含 28 位高精度金额与超 48 KB 明细表的测试样本在 Python 与 Node 两端投影结果完全一致。
- [ ] **实机验证。** 在真实华宸物业 2026 年 8 月参考任务输出上运行 `uv run python -m foundry.tool_contracts --verify-sample-outputs`，驱动全部财务查询与草稿保存命令通过 `foundry.model_result` 投影。通过标准为退出码 `0`、所有 `Decimal` 金额无二进制浮点尾差、`tabular_result` 字典还原后与原始记录逐单元格相等。
- [ ] **性能验证。** 指标为 10,000 行总账查询结果约 `1.8 MiB` 原始 JSON 经 `foundry.model_result.tabular_result` 执行 28 位精确解析与 48 KB 字典压缩的单次耗时，探针为 7 轮交替对比 Node `dsh-plugin/model-result.js` 与 Python `foundry/model_result.py`。Node 主干基线在同机单核低于 `45 ms`，Python 实现失败阈值为 7 轮中位数超过 `60 ms`。

---

## PR-3 基于 `agentscope` 2.0.13 构建冻结 `foundry agent-serve` 守护进程与财务确定性门禁

### 依赖与门禁

- [ ] 等待 `PR-2` 合入主干后切出分支。
- [ ] 本 PR 不改变桌面前端交互，所有服务端与打包门禁全绿即可合入。

### 变更文件

- [ ] 修改 `pyproject.toml`，在 `[project.optional-dependencies]` 下新增 `agent = ["agentscope[model-ollama,model-gemini]==2.0.13"]` 并将其并入 `dev` 组，保持核心 `[project].dependencies` 不污染 `Resources/formulator`。
- [ ] 新增 `foundry/resources/tiktoken_cache/`，预置并校验 `cl100k_base` 与 `o200k_base` 离线词表文件及 SHA-256 清单。
- [ ] 修改 `foundry/cli.py`，新增延迟导入子命令 `foundry agent-serve --host 127.0.0.1 --port 0 --var <path>` 与 `--self-test`。
- [ ] 新增 `foundry/agent_server/__init__.py`、`foundry/agent_server/protocol.py`、`foundry/agent_server/token_counter.py`、`foundry/agent_server/dispatcher.py`、`foundry/agent_server/builtins.py`、`foundry/agent_server/compaction.py`、`foundry/agent_server/middlewares.py`、`foundry/agent_server/agent.py`、`foundry/agent_server/subagents.py` 与 `foundry/agent_server/server.py`。
- [ ] 修改 `app/scripts/build-foundry.mjs`、`app/scripts/build-formulator.mjs`、`app/scripts/source-hash.mjs` 与 `.github/workflows/ci.yml`。在 `build-foundry.mjs` 中安装 `${KIT}[agent]` 并收集 `agentscope`、`ollama`、`google.genai`、`tiktoken_ext` 与 `grpc` 资源及 `arm64` Mach-O 校验。在 `source-hash.mjs` 中拆分 `foundrySourceHash` 与 `formulatorSourceHash`，将 `foundry/agent_server/` 与 `foundry/resources/tiktoken_cache/` 排除出 Formulator 哈希与收集范围。
- [ ] 新增 `tests/test_agent_server_cold_boot.py`、`tests/test_agent_terminal_delivery.py`、`tests/test_agent_public_stream.py` 与 `tests/test_agent_subagents.py`。

### 构建的单一变更

- [ ] **严格导入隔离、精确离线 Token 计数与零外联启动。** `foundry/cli.py` 顶层与 `foundry/runner_entry.py` 严禁导入 `agentscope`，确保 `/usr/bin/sandbox-exec` 沙箱脚本不触发 `grpcio` 后台线程崩溃。服务启动时强制注入打包内的 `TIKTOKEN_CACHE_DIR`、设置 `OTEL_SDK_DISABLED=true` 并清空所有 `OTEL_EXPORTER_*` 环境变量。`token_counter.py` 使用离线 `tiktoken.get_encoding("o200k_base")` 统一覆写模型的 `count_tokens` 方法，禁止调用对非 OpenAI 与开源模型名必抛 `KeyError` 的 `encoding_for_model`，消除 AgentScope 默认按 UTF-8 字节除以 4 对中文财务文本低估三成的问题。服务仅绑定 `127.0.0.1` 随机端口并启用每次启动随机生成的 Bearer 令牌鉴权。
- [ ] **完整 `CallContext` 会话快照授权、互斥工具标记与 DuckDB 生命周期。** `dispatcher.py` 在每次工具分发前调用 `foundry.context.resolve_context` 解析该会话登记的完整 `CallContext`，将不可变 `snapshot_ids`、`session_id`、`context_revision` 与 `actor="assistant"` 一并传入 `TaskStore`、`AnalysisStore`、`FinanceStore` 与 `FinanceFiles` 等领域存储，严禁传入 `snapshot_ids=None` 绕过跨会话快照隔离。所有进程内调用通过 `await asyncio.to_thread(...)` 在工作线程执行，并在 `try...finally` 块中关闭文件型 DuckDB 连接。根据 `PR-2` 的 `mutates_state` 标记，将 `save_explanation_draft` 及全部写状态工具显式注册为 `FunctionTool(..., is_concurrency_safe=False)`，强制 `Agent._batch_tool_calls` 串行执行写工具，消除并列尾随工具在终局标志位生效前抢跑的竞态。`analysis-script` 与 `analysis-script-start` 继续走外部 `/usr/bin/sandbox-exec` 隔离，向 `agentscope.agent.Agent` 传入 `offloader=None`。
- [ ] **对齐真实 `agentscope==2.0.13` API 的内置协作工具与无命名函数依赖的压缩兜底。** `builtins.py` 使用 `LocalSkillLoader(str(method_root()), scan_subdir=True)` 扫描内置 8 项财务方法，严禁扫描宿主机 `~/.agents`，并包装注册小写工具名 `skill(name: str)` 以精确兼容仓库评测契约，替代内置大写 `Skill(skill=...)`。`ask_user_question` 基于 `ToolBase.is_external_tool = True` 触发 `RequireExternalExecutionEvent` 挂起会话并由 `/api/sessions/{id}/answer` 提交 `ExternalExecutionResultEvent` 恢复。自建 `FoundryPlanModeMiddleware` 配合 `exit_plan_mode` 拦截规划态写操作，补齐 `todo_write`、`create_goal`、`update_goal`、`get_goal`、默认关闭且仅在显式配置搜索源时启用的只读 `web_search`、以及路径严格限制在 `userData/workspace/<taskId>` 目录内的 `author` 席位文件读写工具。`compaction.py` 在 `on_compress_context` 中提供不依赖强制命名 `tool_choice={"type": "function", ...}` 的纯文本结构化摘要压缩器，并在任何回退路径下强制重注 `WindowFacts`、有效 `caliber_version`、`run_id` 与 `delivery_guard`。
- [ ] **四层财务确定性门禁、块级签名保留与无伪造消息终局收敛。** 具体机制包含五部分：
  1. `SeatPermissionMiddleware` 在 `on_check_permission` 按席位 `period`、`f3`、`analysis`、`author` 及子智能体 `45` 项 `childTools` 执行静态白名单与终局后动态拒绝。
  2. `SeatPromptMiddleware` 在每步 `on_reasoning` 动态刷新席位事实提示词并替换 `{{model}}` 模板变量。
  3. `CompletionLeaseMiddleware` 管理工具租约截止时间 `deadline_at`。租约耗尽进入收尾合成时，在 `on_model_call` 中直接将下发给模型的 `tools` 与 `tool_choice` 同时置为 `None`，不依赖被 `OllamaChatModel` 忽略的 `ToolChoice(mode="none")` 或被百炼降级的 `mode="required"`，并在 `on_check_permission` 拒绝任何残余工具调用。
  4. `PublicStreamGateMiddleware` 挂载在 `on_model_call`，在单步模型流内先拆分前置流式 `<think>...</think>` 标签至 `ThinkingBlock`，再缓冲公开文本块、核验 `SteeringQueue` 请求锚点并执行 `verify_public_text` 与 `verify_delivery`。重写时仅原地替换 `TextBlock.text`，完整保留原始 `ThinkingBlock` 中的 `model_extra["signature"]` 与 `encrypted_content`，并完整保留原始 `ToolCallBlock.id` 中的 `gemini_ts:` 签名前缀，保证同供应商多轮工具回放 100% 合法。仅当会话中途切换至另一供应商时由跨模型历史清洗器剥离异构签名。
  5. `FinanceControlledAgent` 继承 `agentscope.agent.Agent` 并覆写 `_execute_tool_call` 与 `_next_action`。当串行执行的 `save_explanation_draft` 通过 `delivery_guard`、`request_anchor`、`SteeringQueue` 空队列与 `deadline_at` 同步核验时，将 `ToolResultBlock` 的 `output` 设为 `proof.final_response`、`metadata["final_delivery"]` 设为完整交付凭证，并在 `_next_action` 中构造合法的 `Exit(exit_msg=current_reply_msg, exit_events=[ReplyEndEvent(..., finished_reason=FinishedReason.COMPLETED)])` 直接退出。全程实现 `0` 次额外大模型调用，不向 `state.context` 追加任何伪造的后续 `AssistantMsg`，且同批次任何尾随工具调用均因串行顺序在 `on_check_permission` 被确定性拦截。
- [ ] **子智能体 `spawn` 与安全 `fork`。** `subagents.py` 对接 `foundry/analysis_jobs.py` 的 `JobStore`，限制 `max_depth=1` 与精确 `45` 项 `childTools` 权限。执行 `fork` 克隆父会话 `AgentState.context` 时，过滤当前未完结 `parent.state.reply_id` 对应的悬空 `ToolCallBlock`，对齐 `Agent._interrupted_tool_events` 真实恢复逻辑，防止向子会话误注入中断错误事件。

### 可见结果

- [ ] 运行冻结后的 `app/extra/foundry/foundry agent-serve --host 127.0.0.1 --port 0 --var <dir>` 可在无网络、无宿主机 Python 环境下启动本地 HTTP 与 SSE 服务，完整跑通跨会话快照隔离校验、工具进程内高速调用、未核实数字流式拦截重写、`save_explanation_draft` 零竞态零额外模型调用终局停机，以及 `spawn` 与 `fork` 子任务委派，同时 `Resources/formulator` 体积与 `formulator:check` 哈希保持零变动。

### 验证门禁

- [ ] **单元测试。** 运行 `uv run pytest tests/test_agent_terminal_delivery.py tests/test_agent_public_stream.py tests/test_agent_subagents.py tests/test_agent_server_cold_boot.py tests/test_method_skill_contracts.py tests/test_runner.py -v`。其中 `tests/test_agent_terminal_delivery.py` 必须覆盖全部 `18` 种终局与降级分支外加慢速保存加并列尾随工具的并发竞态断言。`tests/test_agent_public_stream.py` 必须覆盖全部 `6` 种公开流重写场景外加 Anthropic 签名 `ThinkingBlock` 与 Gemini `gemini_ts:` `ToolCallBlock` 下一轮格式化回放无损断言。同时新增双会话异构 `snapshot_ids` 越权访问被 `FinanceStore` 拒绝的回归用例。
- [ ] **实机验证。** 执行 `npm --prefix app run foundry` 与 `npm --prefix app run formulator:check` 以验证 Formulator 未被重编或污染，在 `PATH=/usr/bin:/bin`、临时空 `HOME` 且阻断全部外网连接仅保留 `127.0.0.1` 环回 Mock LLM 端点的条件下启动冻结 `app/extra/foundry/foundry agent-serve`，通过真实 HTTP 与 SSE 客户端跑通含 `skill(name="variance-analysis")`、`analysis-state`、`analysis-script` 沙箱运行、`fork` 子任务与 `save_explanation_draft` 的完整会话。通过标准为全部 SSE 事件序列合法、最终交付凭证落盘、沙箱自检绿灯、零外网连接尝试，且 `app/extra/foundry` 内所有 Mach-O 二进制均为 `arm64`。
- [ ] **性能验证。** 共校验三项实测指标，均以 7 轮交替采样验证：
  1. 会话内调用 `analysis-state` 的端到端工具分发延迟。主干 CLI 子进程基线中位数为 `1033.42 ms`，范围 `570.89 ms` 至 `2224.41 ms`。冻结 `agent-serve` 进程内分发失败阈值为中位数超过 `80 ms`。
  2. 守护进程冷启动至 `/api/health` 返回 HTTP `200` 耗时。主干 DSH `web` 冷启动基线中位数为 `3033.30 ms`，范围 `2044.76 ms` 至 `5439.88 ms`。冻结 `foundry agent-serve` 冷启动失败阈值为中位数超过 `2200 ms`。
  3. 常规短命令 `app/extra/foundry/foundry --var <dir> task-list` 冷启动回归保护。主干冻结二进制基线中位数为 `1060.43 ms`，范围 `690.20 ms` 至 `1569.76 ms`。引入延迟导入后失败阈值为中位数超过 `1200 ms`。

---

## PR-4 接入 Keychain 凭证存储与全生态多模型及开源推理引擎路由

### 依赖与门禁

- [ ] 等待 `PR-3` 合入主干后切出分支。
- [ ] 本 PR 仅交付主进程加密凭证与迁移层及后端全协议模型路由器，不改变前端窗口交互，自动化测试全绿即可合入。

### 变更文件

- [ ] 新增 `app/electron/credentials.ts` 与 `app/tests/credentials.test.ts`。
- [ ] 修改 `app/electron/ipc/contract.ts`、`app/electron/ipc/register.ts`、`app/electron/preload.ts` 与 `app/src/bridge.ts`，注册 `providersList`、`providerSave`、`providerDelete`、`providerDiscoverModels` 与 `providerPreflight` 五个受控 IPC 通道。
- [ ] 新增 `foundry/agent_server/models.py`、`foundry/agent_server/openai_compat.py`、`foundry/agent_server/endpoint_preflight.py` 与 `foundry/agent_server/tool_groups.py`，修改 `foundry/agent_server/server.py`、`foundry/agent_server/subagents.py` 与 `foundry/agent_server/middlewares.py` 接入运行时模型路由、动态工具集裁剪与槽位调度。
- [ ] 新增 `tests/test_provider_models.py`、`tests/test_openai_compat_wire.py` 与 `tests/test_endpoint_preflight.py`。

### 构建的单一变更

- [ ] **支持免密钥模式、多模型列表与旧版 DSH 路由一次性迁移的加密凭证层。** `app/electron/credentials.ts` 支持 `authMode: "none" | "api_key"`，对于有密钥的通道使用 Electron `safeStorage` 对接 macOS Keychain 加密 API Key，在权限强制 `0600` 的 `userData/providers.json` 中保存供应商配置、自定义请求头 `headers`、协议兼容开关 `compat` 以及包含 `modelId`、`label`、`contextWindow` 与 `supportsThinking` 的单供应商多模型列表。首次初始化时若检测到旧版 `userData/harness/settings.yaml`，自动单向导入既有供应商路由与 `agent-default-model` 选择，确保用户现有的 DeepSeek、Kimi、MiniMax 或自定义网关配置平滑延续。
- [ ] **完整支持千问以外商用模型与各类开源大模型的十通道模型路由。** `foundry/agent_server/models.py` 显式将每项模型的 `contextWindow` 传入 `context_size`，并按协议精确分发：
  1. `dashscope` 使用 `DashScopeChatModel` 支持千问全系及百炼托管的 DeepSeek、GLM 与 Kimi 等模型。当目标模型启用推理时自动挂载 `DashScopeChatFormatter(input_types=["text/plain", "application/x-thinking"])` 以保留多轮工具调用中的 `reasoning_content`。
  2. `deepseek` 使用原生 `DeepSeekChatModel` 与 `DeepSeekChatFormatter`，绝不混用会丢弃 `reasoning_content` 的默认 `OpenAIChatModel`。
  3. `openai` 使用 `OpenAIChatModel` 或 `OpenAIResponseModel`。
  4. `anthropic` 使用 `AnthropicChatModel` 与 `AnthropicChatFormatter`。
  5. `gemini` 使用 `GeminiChatModel` 与 `GeminiChatFormatter`。
  6. `zhipu`、`moonshot` 与 `minimax` 分别使用 AgentScope 原生的 `ZhipuChatModel`、`MoonshotChatModel` 与 `MiniMaxChatModel` 对接智谱 GLM、月之暗面 Kimi 与 MiniMax。
  7. `ollama` 使用原生 `OllamaChatModel` 与 `OllamaCredential(host=...)`，支持免密钥直连并通过请求参数显式下发 `options={"num_ctx": contextWindow}`。
  8. `openai_compatible` 及预设 `polystrata_local` 使用位于 `openai_compat.py` 的定制 `OpenAICompatChatModel` 与 `ReasoningOpenAICompatFormatter`，一等支持 `vLLM`、`SGLang`、`llama.cpp`、`LM Studio`、`PolyStrata`、`Xinference` 等本地与内网开源引擎以及 `OpenRouter`、`SiliconFlow`、`Together`、火山方舟与 `xAI` 等云端兼容网关。当 `authMode === "none"` 时在内存客户端自动填入非空占位密钥并由自定义 `httpx` 请求钩子按需移除空 `Authorization` 头。默认将纯文本消息 `content` 序列化为普通字符串并省略 `name` 字段以兼容各类开源 Jinja 聊天模板，支持开关控制 `reasoning_content` 回传、`max_tokens` 与 `max_completion_tokens` 字段切换、`stream_options` 开关及省略 `reasoning_effort="none"`。流式解析时若开源服务端省略 `tool_call.id` 则自动合成确定性 `call_<step>_<index>`，延迟至函数名到达后再派发工具开始事件，并将内联 `<think>...</think>` 增量拆入 `ThinkingBlock`。
- [ ] **引擎无关能力预检、Token 预算动态工具裁剪与单槽位前台优先队列。** `endpoint_preflight.py` 与 `tool_groups.py` 实现三项通用机制：
  1. 预检按引擎解耦。优先请求 `/v1/models` 读取 `vLLM` 与 `SGLang` 返回的 `max_model_len` 并支持拉取可用模型列表，或请求 Ollama 的 `/api/show`，仅对本地或内网兼容端点尝试探测可选的 `/props` 以识别 `llama.cpp` 与 `PolyStrata` 的 `n_ctx` 及 `total_slots`。当 `/props` 返回 `404` 时正常回退使用模型条目登记的 `contextWindow`，绝不因非 `llama.cpp` 引擎无 `/props` 而误拦 `analysis` 席位。
  2. 基于实测 Schema Token 预算分级席位。有效上下文 `>=65536` 时开放全量 81 项工具。有效上下文处于 `32768` 至 `65535` 之间的开源或轻量模型进入 `analysis` 席位时，自动启用 `tool_groups.py` 动态阶段工具集，按 `intake`、`compute`、`delivery` 分组并挂载 `switch_tool_group` 切换工具，每步激活工具 Schema 严格控制在 `12,000` `o200k_base` tokens 以内。有效上下文低于 `32768` 时禁止启动 `analysis` 席位并引导使用 11 项工具的 `period` 或 1 项工具的 `f3` 窄席位。
  3. 修正槽位并发保护。当探测到静态槽位引擎 `total_slots == 1` 或本地单卡 `ollama` 时，`subagents.py` 将后台 `analysis-delegate` 设为前台优先排队模式，前台回合活跃期间后台并发数为 `0`，前台空闲时开放 `1` 个后台槽位。当 `total_slots >= 2` 时后台并发上限为 `total_slots - 1`，确保主对话始终保有至少 1 个热 KV-cache 槽位。

### 可见结果

- [ ] 主进程与 `foundry agent-serve` 可在有密钥或免密钥条件下稳定路由千问、DeepSeek、OpenAI、Claude、Gemini、GLM、Kimi、MiniMax 以及运行在 `Ollama`、`vLLM`、`SGLang`、`llama.cpp`、`LM Studio`、`PolyStrata`、`OpenRouter` 或 `SiliconFlow` 上的任意开源大模型，磁盘零明文密钥且历史 DSH 模型设置自动平滑迁入。

### 验证门禁

- [ ] **单元测试。** 运行 `uv run pytest tests/test_provider_models.py tests/test_openai_compat_wire.py tests/test_endpoint_preflight.py -v` 与 `npm --prefix app test`。断言免密钥 `authMode="none"` 不抛 `OpenAIError` 且不发非法认证头，断言 `deepseek`、开启思考的 `dashscope` 与 `openai_compatible` 在多轮工具回放中完整保留 `reasoning_content`，断言 `OpenAICompatChatModel` 发送纯字符串 `content`、兼容 `tool_call.id=None` 流式分片、准确将 `<think>草算9999</think>核实100` 拆分为 `ThinkingBlock` 与 `TextBlock` 且在网关拒绝 `stream_options` 时可正常关闭，断言 `/props` 返回 `404` 的 `vLLM` 模拟端点正确采用 `/v1/models` 的 `max_model_len` 或配置 `contextWindow`，断言 `32K` 模型激活分组工具后单步 Schema 严格低于 `12,000` tokens，断言 `total_slots=1` 时前台活跃期后台并发为 `0`，断言旧版 `settings.yaml` 迁移幂等且 `providers.json` 权限为 `0600`。
- [ ] **实机验证。** 在本地启动三组环回模拟服务端，分别模拟免密钥 `Ollama` 的 `/api/show` 加 `/api/chat`、免密钥 `vLLM` 的 `/v1/models` 带 `max_model_len=32768` 且 `/props` 返回 `404` 加流式返回 `tool_call.id=None` 与内联 `<think>`、以及 `64K` 双槽位 `PolyStrata` 带 `/props`，通过冻结 `foundry agent-serve` 逐一完成预检、模型发现与多步工具调用闭环。若环境存在云端测试密钥则额外验证 1 轮真实云端非千问模型流式工具往返。
- [ ] **性能验证。** 指标为本地环回 `providerPreflight` 的端到端延迟，探针为 7 轮连续预检计时。失败阈值为本地端点可达且含 `/props` 返回 `404` 回退路径时 7 轮中位数超过 `50 ms`，或本地端点未启动连接拒绝时超时超过 `500 ms`。

---

## PR-5 用原生 BoardUI React 对话栏与多模型设置页替换 DSH `WebContentsView`

### 依赖与门禁

- [ ] 等待 `PR-1`、`PR-3` 与 `PR-4` 全部合入主干后切出分支。
- [ ] **人工评审门禁。** 本 PR 替换用户核心操作区右侧对话栏并在 **设置** 页交付多模型与开源引擎配置界面，自动化测试与桌面截图核验通过后，须交操作员在亮色、暗色及 `fa-gold` 与 `blue` 主题色下实机体验确认后方可合入。

### 变更文件

- [ ] 新增 `app/electron/agent/host.ts`、`app/electron/agent/client.ts` 与 `app/electron/agent/workspace.ts`，接管原 `harness/workspace.ts` 与 `harness/boot.ts` 中的 `PRESET_BY_INTENT` 及 `ROLE_BY_INTENT` 任务会话围栏契约。
- [ ] 修改 `app/electron/main.ts`、`app/electron/ipc/contract.ts`、`app/electron/ipc/register.ts`、`app/electron/preload.ts`、`app/src/bridge.ts` 与 `app/src/App.tsx`，保持 `app/electron/csp.ts` 渲染器 `default-src 'none'` 与 `connect-src 'none'` 安全策略不变。
- [ ] 新增 `app/src/views/conversation/ConversationPane.tsx`、`app/src/views/conversation/ConversationPane.css`、`app/src/views/conversation/ConversationComposer.tsx`、`app/src/views/conversation/MessageRow.tsx`、`app/src/views/conversation/ToolStepGroup.tsx`、`app/src/views/conversation/AnswerCard.tsx`、`app/src/views/conversation/AskUserQuestionCard.tsx`、`app/src/views/conversation/SubagentTabs.tsx` 与 `app/tests/conversation.test.tsx`。
- [ ] 修改 `app/src/views/Settings.tsx`、`app/src/components/Shell.tsx`、`app/src/components/Workspace.tsx`、`app/src/components/FoundryCommandPalette.tsx`、`app/src/components/boardui/foundations/native-cover.ts` 与 `tests/test_finance_terminal_delivery_view.py`。

### 构建的单一变更

- [ ] **原生 BoardUI 对话流与输入器。** `<ConversationPane />` 直接作为 React 弹性分栏挂载在 `app/src/components/Workspace.tsx` 右侧，包含四项子模块：
  1. 输入区 `<ConversationComposer />` 外层包裹 `ec2fe5e` 现有的 `ComposerLoader` 流光组件，顶部提供快速切换已启用模型的选择器，键入 `/` 弹出基于 BoardUI `Popover` 的 `22` 项财务快捷指令选择器，键入 `§` 弹出当前草稿修订锚点胶囊如 `基于修订 3`，支持拖拽或选择 `.xlsx`、`.csv`、`.pdf`、`.docx` 附件直接归档入当前任务，并支持在流式生成中途发送补充转向指令或点击 **停止**。
  2. 推理与工具执行态使用 `ec2fe5e` 现有的 `AgentThinking` 与 `ElapsedTimer` 展示模型 `ThinkingBlock` 摘要与耗时，多步工具回执收纳于可展开的 BoardUI `Accordion`。
  3. 财务定制卡片完整对齐并复用主界面组件，其中 `FoundryRow` 渲染归档快照跳转胶囊，`FinanceStageRow` 以 `aria-label="已保存的最终答复"` 渲染经校验的 `final_delivery` 终局结论，`<AnswerCard />` 直接复用 `app/src/components/charts/RankBars.tsx`、`app/src/components/charts/Waterfall.tsx`、`app/src/components/charts/Sparkline.tsx`、`app/src/components/charts/SmallMultiples.tsx`、`app/src/components/Figure.tsx`、`app/src/views/analysis/WhatIfCards.tsx`、`app/src/views/analysis/ScenarioCard.tsx` 与 `app/src/views/analysis/FigureSource.tsx`。所有金额采用 `IBM Plex Mono` 等宽数字排版，点击单元格溯源直接联动打开 `PR-1` 的 `<WorkbookPreviewPane />`。
  4. `<AskUserQuestionCard />` 使用 BoardUI `RadioCard` 与 `CheckboxCard` 承载 `ask_user_question` 挂起问答，`<SubagentTabs />` 使用 BoardUI `Tabs` 实时查看 `spawn` 与 `fork` 子智能体的执行轨迹。
- [ ] **全生态商用与开源大模型设置面板。** 在 `app/src/views/Settings.tsx` 将原跳转工作区的「助手」分组升级为完整的 **模型与推理服务** 面板，支持添加与编辑阿里云百炼 DashScope、DeepSeek、OpenAI、Anthropic、Gemini、智谱 GLM、月之暗面 Kimi、MiniMax、本地 `Ollama`、本地 `PolyStrata`，以及适配 `vLLM`、`SGLang`、`llama.cpp`、`LM Studio`、`OpenRouter` 与 `SiliconFlow` 的通用 **OpenAI 兼容接口**。界面支持免密钥开关、手填任意 `Base URL` 与任意自定义模型 ID、点击 **拉取模型列表** 从 `/v1/models` 或 Ollama 自动发现模型、配置单模型上下文窗口与协议兼容高级选项、以及点击 **检测连接与席位能力** 查看全量模式或 `32K` 动态分组工具集适配状态。
- [ ] **收敛 `useNativeCover`。** 修改 `app/src/components/Workspace.tsx` 与 `app/src/components/boardui/foundations/native-cover.ts`，仅在 `screen === 'formulator'` 时触发原生视图遮罩隐藏逻辑。在月结工作台、经营分析与表格预览界面打开 `⌘K` 命令面板、选择器或模态框时，右侧对话栏全程保持渲染与流式刷新。

### 可见结果

- [ ] 启动桌面应用后，用户可在 **设置** 页直接接入任意云端商用模型或免密钥本地开源推理服务并一键检测能力。右侧对话栏与左侧工作台共用同一套字体、色彩、圆角与动效体系，切换深浅色或切换 `blue`、`fa-gold` 与自定义主题色时零闪烁同步生效。拖动分栏宽度无原生视图滞后，输入 `/`、`§`、查看瀑布图卡片、点击数字跳入工作簿预览、打开 `⌘K` 命令面板均在同一窗口直接联动。

### 验证门禁

- [ ] **单元测试。** 运行 `npm --prefix app test`、`npm --prefix app run build` 与迁入新视图断言后的 `uv run pytest tests/test_finance_terminal_delivery_view.py -v`。`app/tests/conversation.test.tsx` 断言 `/` 22 项快捷指令过滤与插入、`§` 修订胶囊绑定、`ask_user_question` 挂起与提交恢复、`FinanceStageRow` 渲染 `final_delivery` 时不生成重复助手消息、`AnswerCard` 内图表与 `FigureSource` 回调正常，以及 `Settings.tsx` 支持免密钥保存自定义 `openai_compatible` 与 `ollama` 开源模型条目。
- [ ] **实机验证。** 使用 Playwright 驱动 Electron 桌面应用连接本地冻结 `foundry agent-serve` 与免密钥环回开源模型测试桩，依次在 **设置** 页新建免密钥通用 OpenAI 兼容端点、拉取模型列表并运行预检、进入华宸物业 2026 年 8 月任务触发 `/` 快捷指令、流式渲染含 `ThinkingBlock`、`AnswerCard` 瀑布图与 `save_explanation_draft` 终局答复的完整回合、在流式输出期间按下 `⌘K` 打开命令面板、切换亮暗主题与 `fa-gold` 强调色、点击回答中的数字溯源打开工作簿 `04·合并利润表`。通过标准为全程无控制台报错、`BrowserWindow.getContentView().children` 在 `workbench` 与 `analysis` 界面下原生子视图数量为 `0`、`⌘K` 打开时 `<ConversationPane />` 可见性保持 `visible`、且 CSP `default-src 'none'` 与 `connect-src 'none'` 未被放宽。
- [ ] **性能验证。** 指标一为工作台任务切换至对话栏可输入态耗时，探针为 Playwright 连续 7 次在两个示例任务间切换并计时至输入框 `disabled === false`。主干 DSH `WebContentsView` 会话切换与围栏重绑基线为 `350 ms` 至 `900 ms`，新实现失败阈值为 7 轮中位数超过 `180 ms`。指标二为 120 块流式文本加 6 次工具状态更新期间渲染进程超过 `50 ms` 的长任务次数，探针为 Chromium `PerformanceObserver`，失败阈值为出现任何单帧阻塞超过 `50 ms` 的长任务。

---

## PR-6 迁移多模型 283 槽位评测控制器并彻底清退 `@deepseek-ai/dsh` 与镜像资产

### 依赖与门禁

- [ ] 等待 `PR-5` 经操作员人工评审合入主干后切出分支。
- [ ] 本 PR 完成全套多模型评测控制器切换与历史 DSH 代码及镜像资源整波清退，自动化测试、独立包校验与离线打包门禁全绿即可合入。

### 变更文件

- [ ] 新增 `tools/verify_finance_evals_agent.py`、`tools/verify_method_skill_session_agent.py` 与 `app/electron/formulator-pane.ts`，收敛承接 `FormulatorHost` 唯一仍需使用的 `Pane` 与 `bounds` 几何辅助逻辑。
- [ ] 修改全部评测与门禁控制器 `tools/finance_professional_eval.py`、`tools/finance_supplement_eval.py`、`tools/report_finance_professional_release.py`、`tools/verify_finance_mutation_pipeline.py`、`tools/verify_finance_evals.py`、`tools/verify_method_skill_session.py`、`tools/verify_desktop_sessions.cjs`、`tools/verify_desktop_workbench.cjs`、`tools/verify_finance_professional_app.cjs`、`tools/verify_native_workspace.cjs` 与 `tools/verify_standalone_bundle.cjs`。
- [ ] 修改 `foundry/cli.py`、`foundry/harness.py`、`foundry/host_profile.py`、`app/electron/formulator.ts`、`app/electron-builder.yml`、`app/package.json`、`app/scripts/check-packaged-bundle.cjs`、`app/scripts/check-packaged-font.cjs`、`.github/workflows/ci.yml` 与 `tests/test_app.py`。
- [ ] 迁移 `app/tests/` 与 `tests/` 中测试业务与界面契约的用例，包括 `app/tests/analysis-ipc.test.ts`、`app/tests/boardui-accent.test.ts`、`app/tests/card-action.test.ts`、`app/tests/fence.test.ts`、`app/tests/guide-ask.test.tsx`、`app/tests/harness.test.ts`、`app/tests/host-exit.test.ts`、`app/tests/host-recovery.test.ts`、`app/tests/host-workspace.test.ts`、`app/tests/packaged-bundle.test.ts`、`app/tests/packaging.test.ts`、`app/tests/pane-lifecycle.test.ts`、`app/tests/source-locator-ipc.test.ts`、`app/tests/stylesheet-cascade.test.ts` 以及 `tests/` 下引用 `dsh-plugin` 的财务运行时行为测试，使其统一断言 `foundry.agent_server`、`AgentServerHost` 与 `foundry.tool_contracts`。
- [ ] 删除 `dsh-plugin/` 全部 23 个文件、镜像目录 `foundry/resources/dsh-plugin/` 全部 23 个文件、`app/harness-client/` 全部 3 个文件、`app/electron/harness/` 全部 12 个文件、`app/scripts/fetch-harness.mjs`、`app/scripts/adapt-harness-client.mjs`、`tools/verify_finance_evals.mjs`、`tools/verify_method_skill_session.mjs`、`tests/finance_deterministic_terminal_delivery_sdk.mjs`、`tests/finance_method_read_order_sdk.mjs`、`tests/finance_public_stream_runtime.mjs`、`tests/finance_public_stream_sdk.mjs`、`tests/finance_terminal_delivery_view.mjs`、`tests/test_harness.py`、`tests/test_harness_dependency_pins.py`、`tests/test_harness_pin.py`、`tests/test_harness_readonly_presets.py`、`tests/test_plugin.py`、`tests/test_real_load.py`、`app/tests/client-adapter.test.ts`、`app/tests/embedded-client.test.ts`、`app/tests/embedded-layout.test.ts`、`app/tests/skin.test.ts` 与 `app/tests/wiring.test.ts`。

### 构建的单一变更

- [ ] **供应商无关的 283 槽位财务专业评测控制器与观察器移植。** `tools/verify_finance_evals_agent.py` 与 `tools/verify_method_skill_session_agent.py` 直接驱动 `foundry.agent_server` 的 `FinanceControlledAgent` 与全部四层中间件，输出与历史观察器 Schema 完全兼容的 `report.json`。同步改造 `tools/finance_professional_eval.py`、`tools/finance_supplement_eval.py`、`tools/report_finance_professional_release.py`、`tools/verify_finance_evals.py` 与 `tools/verify_method_skill_session.py`，解除对 DSH `settings.yaml`、`deepseek-official` 与 `DEEPSEEK_API_KEY` 的硬编码绑定，改为接受阿里云百炼、DeepSeek、OpenAI、Anthropic、Gemini、GLM、Kimi、MiniMax、本地免密钥 `Ollama` 与通用 `openai_compatible` 开源推理端点等任意 `PR-4` 供应商配置，将运行环境指纹中的 `observer` 与运行时标识切换为 `verify_finance_evals_agent.py` 与 `agentscope` 版本锁定信息，同时完整保留历史已冻结 DSH 基线报告的只读评分与回归对比能力。
- [ ] **彻底清退 DSH 运行时、镜像资源、`check-packaged-font.cjs` 旧路径与 CI 6 GB 堆步骤。** 同步删除顶层 `dsh-plugin/` 与 `foundry/resources/dsh-plugin/`，防止旧插件被 `build-foundry.mjs` 继续打进冻结二进制。更新 `app/scripts/check-packaged-font.cjs` 移除已废弃的 `Contents/Resources/dsh/assets/fonts/NotoSansSC-variable.woff2` 断言，保留报告与数字等宽字体完整性校验。从 `app/electron-builder.yml` 移除 `extra/dsh` 资源项，从 `app/package.json` 移除 `harness` 与 `harness:check`，从 `.github/workflows/ci.yml` 移除耗时 8 至 16 分钟且需 `NODE_OPTIONS=--max-old-space-size=6144` 的 `Stage pinned harness` 步骤。在 `app/scripts/check-packaged-bundle.cjs` 与 `tools/verify_standalone_bundle.cjs` 中强制断言包内不存在 `Resources/dsh`、`Resources/dsh-plugin`、`foundry/resources/dsh-plugin`、`x86_64` 二进制、任何 `*_API_KEY*` 文件或外部 CDN URL，并校验内置 `tiktoken_cache` SHA-256。

### 可见结果

- [ ] 仓库源码、冻结 `foundry` 内部资源与打包产物 `FA Foundry.app` 中不再含有任何 `@deepseek-ai/dsh*`、`dsh-univer-office`、`dsh-plugin` 或 `app/harness-client` 代码与文件。283 槽位专业评测集可直接对任意商用模型或免密钥开源模型发起评测，整套 `pytest`、`vitest`、双 `tsc` 类型检查、桌面 Playwright 验收及离线独立包门禁全部绿灯。

### 验证门禁

- [ ] **单元测试。** 运行完整测试套件 `uv run pytest -v --durations=25` 通过 `tests/test_app.py` 联动跑完 `vitest` 与两个 `tsc` 工程，并运行 `uv run pytest tests/test_verify_finance_evals_observer.py tests/test_finance_professional_eval.py tests/test_packaged_resources.py -v`。断言全部测试通过，且除历史冻结评测档案与历史计划文档外，生产源码与测试树中检索 `@deepseek-ai/dsh`、`dsh-univer-office`、`adapt-harness-client` 与 `resources/dsh-plugin` 命中数为 `0`。
- [ ] **实机验证。** 完整执行冷构建链路 `npm --prefix app run foundry && npm --prefix app run formulator:check && npm --prefix app run formulator:gate && npm --prefix app run package`，随后运行 `node app/scripts/check-packaged-bundle.cjs "app/release/mac-arm64/FA Foundry.app"`、`node app/scripts/check-packaged-font.cjs "app/release/mac-arm64/FA Foundry.app"`、`node tools/verify_standalone_bundle.cjs`、`node tools/verify_desktop_workbench.cjs`、`node tools/verify_desktop_sessions.cjs`、`uv run python tools/verify_finance_evals.py --validate-fixture-only --output /tmp/fa-eval-fixture-check` 以及连接免密钥环回开源模型桩运行 `uv run python tools/verify_finance_evals.py --cases-limit 1 --live --output /tmp/fa-eval-live-smoke`。通过标准为全部退出码为 `0`、`FA Foundry.app` 在断网加空 `HOME` 沙箱中冷启动成功、生成的评测 `report.json` 通过 `tools/finance_professional_eval.py` 评分器核验。
- [ ] **性能验证。** 指标一为已打包 `FA Foundry.app/Contents/Resources` 磁盘占用，探针为包目录精确字节统计脚本。主干 `/Applications/FA Foundry.app/Contents/Resources` 基线中 `dsh` 占 `343.38 MiB`、`dsh-plugin` 占 `0.43 MiB`、`foundry` 占 `68.38 MiB`，三项合计 `412.19 MiB`，同时 `formulator` 占 `709.50 MiB`。清退 `dsh` 与 `dsh-plugin` 并计入 `agentscope[model-ollama,model-gemini]` 冻结增量后，失败阈值为 `Resources/foundry` 超过 `155 MiB` 或 `Resources/formulator` 相比基线增长超过 `5 MiB`，三项合计必须净缩减不少于 `255 MiB` 且删除文件数不少于 `12,000` 个。指标二为 CI 冷缓存准备阶段耗时，主干 `npm run harness` 冷安装基线为 `8` 至 `16` 分钟，删除后该步骤耗时归零，整条 CI 流水线总时长不得超过 `48` 分钟。

---

## 当前仍未实证的事项

以下三项受限于外部发布证书、线上模型计费评测或高内存硬件，须在对应 PR 执行阶段补齐实测证据：

1. **未实证 Apple 公证服务对新增 Python 原生扩展的在线票据签发。** 本地已实证 CPython `3.14.2` arm64 下 `agentscope[model-ollama,model-gemini]==2.0.13` 全部原生依赖均为预编译 `macosx_11_0_arm64` 轮子，但尚未在持有 `CSC_NAME` 证书与 `notarytool` 凭据的发布机上执行真实 `npm --prefix app run package:signed && npm --prefix app run notarize`。该项在 `PR-3` 与 `PR-6` 发布前验证。
2. **未实证不同商用与开源大模型在 283 槽位线上真实评测中的准确率分布。** 协议连通性、推理块回放、流式 `<think>` 拆分与 `32K` 动态工具分组均可通过离线模拟服务端 100% 实证，但千问、DeepSeek、Claude、GPT、Gemini 及开源 `Qwen3-32B`、`DeepSeek-R1`、`Llama-3.3` 在全部 `283` 个冻结业务槽位上的真实准确率对比，须在 `PR-6` 合入后连接对应真实推理服务实测。
3. **未实证 48 GiB 至 128 GiB 工作站运行本地无损 35B 与 125B 开源模型的实机吞吐。** 当前测速机器为 `24 GiB` 内存的 Apple M4，无法在不发生内存交换的前提下装载 `64K` 上下文无损 35B 或 125B 权重，高配 Apple Silicon 工作站或内网 `vLLM`、`SGLang`、`PolyStrata` 推理节点上的全量 81 工具实机吞吐须在目标硬件上实测验收。
