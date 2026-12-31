# 财务助手的 AffectUI 适配

参考 [AffectUI 的 MIT 开源仓库](https://github.com/flohoeller/affectui/tree/c4ca5e1f70da04c2f360736ca4cae92480dca983)，保留其 [MIT 许可证](LICENSE)。使用现有的 BoardUI 控件、Remix Icon 和应用的明暗主题变量，无额外运行时依赖。

- [Layer Stack](https://github.com/flohoeller/affectui/blob/c4ca5e1f70da04c2f360736ca4cae92480dca983/illustrations/layer-stack.tsx) 的等距投影和抬升交互在 `layer-stack.tsx` 中缩成三层。悬停或聚焦建议时切换层，尊重减少动效设置。建议列表借鉴 Empty State 和 Smart Recommendation 的标题、解释与操作层级。
- `tool-call-card-clean.tsx` 结合 Tool Call Card 与 Progress Tracker，按已出现的调用显示成功数和总数，保留运行中、需处理、停止和未完成。计数随新调用更新，不预测剩余时间。工具名称来自公开标识的中文映射，不使用输入参数、原始输出或推理内容。
- `thinking-loader-clean.tsx` 保留八射线动效，标签由真实会话事件驱动。`message-actions-clean.tsx` 只接收已通过任务、会话和摘要核对的最终答复。复制状态来自实际剪贴板操作。
- `thread-list.tsx` 是本项目的对话索引。专注视图仅搜索当前任务已授权的对话名称。侧栏和专注视图共用同一个消息区和输入区。
- `affectui.css` 和 `workspace.css` 负责消息与面板的局部表现。业务图表、数字出处与问答提交继续使用原有的财务组件和后端协议。

在仓库根目录执行 `npm --prefix app run build`，再执行 `.venv/bin/python app/tests/check_web_agent_ui.py`。浏览器验收使用隔离任务、真实 HTTP 与 SSE，以及合成的模型事件和利润桥。设置 `FOUNDRY_AGENT_SCREENSHOTS` 为已有目录可以保存分阶段截图。
