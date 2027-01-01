# Web 试用和部署

## 本机试用

在仓库根目录执行以下命令。需要 Python 3 和运行中的 Docker Compose。第一次构建会下载依赖和 Chromium。

```sh
python3 deploy/start.py
python3 deploy/start.py --credential manager
```

在 [本机工作空间](http://127.0.0.1:5273) 输入终端显示的试用凭证。可将 `manager` 换为 `analyst`、`viewer`、`admin`，用不同浏览器配置文件验证角色。首页选择“打开示例”，等待参考任务准备完成。该任务使用单独的示例期间，标记为版本 0。实际期间从版本 1 开始。

多人试用时，在上述两条命令中均加 `--team`，需要与单机试用并存时指定 `--port 5274`。团队模式另起 PostgreSQL、Redis 和[隔离脚本工作容器](sandbox/README.md)，启用数据库行级安全，测试数据卷与单机环境相互独立。停止时执行 `python3 deploy/start.py --stop`，团队实例再加 `--team`。停止不会删除数据卷。

试用密钥在当前用户的 `~/.config/fa-foundry/` 下，文件只有本人可读。已有配置不会被覆盖。不要分享配置文件或把它提交到仓库。脚本只绑定回环地址，未启用真实推理和外部消息。客户端不持久化明文成员凭证。

## 企业部署

在受控环境配置以下参数，直接使用 Compose 文件。试用脚本会清除继承的 FOUNDRY 变量，不用于生产。镜像内 API 以非 root 身份运行，渲染器关闭网络，只通过共享的 Unix 套接字接收任务。HTTPS 入口需保留原始 Host，关闭事件流缓冲。生产地址写入 `FOUNDRY_PUBLIC_ORIGIN`。配置前先在独立工作空间验收。首次部署团队版使用空数据卷。已有文件版数据按迁移步骤单独处理。

| 参数 | 用途 |
|---|---|
| FOUNDRY_ACCOUNTS | JSON 对象，每个独立随机凭证映射到 id、workspace、role。OIDC 成员用非密钥索引并添加 subject，只接受身份提供方返回的相同 sub。组织限制通过 organizations 字符串数组设置 |
| FOUNDRY_OIDC_ISSUER、FOUNDRY_OIDC_CLIENT_ID、FOUNDRY_OIDC_CLIENT_SECRET、FOUNDRY_SESSION_KEY | 企业授权码登录，使用 HTTPS 发现地址。回调路径为 `/api/auth/callback`。未登记的成员不能自动加入 |
| POSTGRES_PASSWORD、FOUNDRY_DB_PASSWORD | 团队部署的数据库初始化和应用凭证。两者应不同，使用随机十六进制值。业务连接使用受行级安全限制的 foundry_app |
| FOUNDRY_DATABASE_URL、FOUNDRY_REDIS_URL | 使用外接服务时在单机 Compose 文件中指定。团队文件自动连接内部服务。Redis 用于会话和任务通知，财务记录存于 PostgreSQL 和文件卷 |
| FOUNDRY_TRANSFER_KEY | 多实例共享的文件签名密钥，至少 32 字节。上传使用用户专属句柄，大文件可用短时签名 URL |
| FOUNDRY_BLOB_URL、FOUNDRY_BLOB_TOKEN | 可选 HTTPS 对象网关。没有网关时使用本地按内容哈希寻址的存储。原始资料、部分状态、临时文件和模板仍依赖文件卷 |
| FOUNDRY_PROFILE_KEY | 服务端使用的 Fernet 密钥。所有 API 实例须使用相同的值。模型目录和凭证加密保存在工作空间的 profiles.enc 中，备份数据卷时另行保管密钥。 |
| FOUNDRY_ALLOWED_MODEL_HOSTS | 仅列出经管理员批准的内网模型主机，以逗号分隔。默认拒绝非公网地址 |
| FOUNDRY_DELIVERY_ENABLED | 默认 0，仅记录站内通知。外部发送还需订阅人选择并由经理批准。邮件使用 FOUNDRY_SMTP_HOST、FOUNDRY_SMTP_FROM，若需要再配 FOUNDRY_SMTP_USER 和 FOUNDRY_SMTP_PASSWORD |
| FOUNDRY_OCR_URL | 可选文稿识别服务。未启用时保留原件并提示无法识别扫描内容 |
| FOUNDRY_BILLING_LOW_MEMORY | 小内存主机设为 1，收费明细使用单线程和 256 MB 的 DuckDB 内存参数，允许在工作目录临时溢写。默认双线程和 1.5 GB。该参数不限制整个服务的内存，需给 API、渲染及其他服务留出余量 |
| FOUNDRY_BILLING_MEMORY_MB | 收费模块每个 DuckDB 连接的内存预算，允许 256 到 1500 MB。未设置时为 1.5 GB。低内存模式优先，固定为 256 MB 和单线程。进程总内存可能高于此预算。 |
| FOUNDRY_BILLING_THREADS | 收费计算每个 DuckDB 连接使用 1 至 4 个线程，默认 2。低内存模式、CSV 读取和年度分片写入保持单线程。 |
| FOUNDRY_BILLING_MAX_JOBS | 同一共享卷上并行导入收费明细、确认分片、计算收缴率和执行收缴工具的总任务数。设置 1 到 64，0 表示不额外限流。繁忙时先等待，120 秒仍无空位时提示重试。API 实例需使用相同的 `FOUNDRY_VAR` 挂载与并发配置，底层文件系统须支持进程间文件锁。 |

```sh
docker compose -f deploy/compose.single.yml -f deploy/compose.team.yml config -q
docker compose -f deploy/compose.single.yml -f deploy/compose.team.yml up -d --build --wait
```

工作空间目录为 `/data/var/workspaces/<workspace>/var`。单机开发模式不配置成员时只允许本机连接，容器里关闭此模式。没有成员配置的容器不会提供默认管理员。本机已用两个 API 容器验证重连、卡片并发、会话续读和权限撤销。企业部署仍需验证共享文件卷、文件锁、故障恢复与反向代理。

### 在浏览器接入模型

组织管理员打开「管理 → 模型与推理服务」。管理员也可以从助手面板或「个人设置」进入「管理模型服务」。财务经理和分析师可以在「个人设置 → 可用模型」查看已启用的模型并检测连接。只读用户查询已认可内容，不调用外部模型。

1. 在「服务商管理」添加 OpenAI、Anthropic、DeepSeek、通义千问或 OpenAI 兼容服务。先核对企业批准的接口地址，再填入密钥。编辑时留空会沿用原密钥，更换地址或服务类型需要重新输入。使用受控内网服务时，由部署人员先核准主机并配置 `FOUNDRY_ALLOWED_MODEL_HOSTS`。
2. 在「模型目录」选择服务商，使用「发现模型」或「手动添加」。按实际服务规格填写上下文窗口、能力和推理强度。输入、输出单价按每百万 Token 的人民币金额填写，免费填 0，未知留空。连接检测读取服务目录。确认「调用测试」后会发出一次固定短请求，不附加业务资料，可能计费。
3. 在「调用策略」保存默认模型，可另选财务分析、文稿生成与备用模型。财务分析、经营分析、专题和看板使用分析策略，文稿和外部报告复核使用文稿策略。其他入口使用默认模型。手动选择优先，未指定模型时请先在对话中选择。备用切换只用于首次请求尚未产生输出时的临时故障。选择跨服务商的备用模型前，应确认该服务商也获准处理相关资料。停用或删除模型前请先解除策略引用。
4. 在「使用情况」按北京时间自然月查看调用、失败、Token、延迟及估算费用。用量记录位于工作空间的 `model-usage.sqlite`，按调用时的价格估算，账单以服务商为准。启用任一额度后，工作空间中的模型请求依次结算，最后一笔可能超出余额，达到上限后拒绝后续调用。用量不全时暂停受额度约束的调用，费用受限时还要求单价完整。多实例必须共享支持文件锁和 SQLite 的工作空间存储。

原有服务器目录仍可读取。操作人员也可在停写时通过标准输入将完整目录交给 `python -m foundry.agent_server.providers --var <工作空间目录>`。该命令会替换整个目录，包括模型分配和额度。日常调整请用管理页保留版本冲突检查和审计记录。

### 管理助手与身份切换

组织管理员打开「助手」，可直接查看默认模型和最近检测结果。仅采用当前配置生效后 24 小时内的有效记录，其他模型的成功调用不会改变默认模型状态。「测试连接」只读服务商目录。「模型调用诊断」可区分目录可达、调用失败和额度问题。

成员、审批、存储及治理检查先在工作空间内完成。治理统计按已有整改记录汇总，不包含未分派的问题。聊天不会直接修改权限或审批数据。选择「模型补充说明」并确认后才会向当时选定的默认模型发送该问题和通用操作说明，可能计费。不会附带本地答案、成员清单或财务资料。请勿在问题中填写敏感信息。管理助手的问答在关闭面板后清空。

要让同一账号承担财务工作，进入「管理 → 成员与角色」，找到本人或目标成员，在「兼任角色」选择财务经理或财务分析师，保存授权，再从身份菜单切换。原有账号不会自动获得兼任授权。本人只能编辑兼任角色，须保留主角色、管理员身份和原组织范围。请先保存修改，切换后同一浏览器的工作空间标签页将重新打开，其他成员的权限变更需要重新登录。

财务助手需要在电脑端选择当前月度资料或专题，经营分析还须确认财务基数。权限只按当前身份生效，组织范围始终保留。财务经理的审批与签发不能以管理员身份完成，同一成员切换身份不能充当第二名复核人。

### 个人账号与首次登录

新部署先在 `FOUNDRY_ACCOUNTS` 登记至少一位独立管理员。密码账号可用非密钥索引并设置 `password_only: true`，这样即使尚未初始化也不能用该索引登录。每位成员使用单独账号，保留原工作空间和成员 ID。管理员在「成员与角色」创建成员、指定角色与可见组织、停用或重置密码。用户名和可选邮箱在同一服务内不区分大小写且不能重复。组织账号仍通过身份提供方管理密码。

首次启用或把已有随机凭证迁移为密码时，先备份数据库、配置及整个数据卷。将下列命令中的工作空间和 Compose 文件替换成实际部署值。在受控目录执行，输出含临时密码，禁止写入日志或提交仓库。

```sh
umask 077
private_dir=$(mktemp -d)
docker compose -f deploy/compose.single.yml -f deploy/compose.team.yml exec -T api \
  python -m foundry.web.bootstrap --workspace foundry > "$private_dir/initial.json"
```

只为尚未迁移的非 OIDC 成员签发临时密码。迁移后原成员凭证及已有会话失效。将临时密码分别交给本人，交付后删除交接文件。管理员也无法登录时，运维人员可在上述命令中追加 `--reset 成员ID` 并使用新的私有输出文件。此操作使该成员所有会话失效。停用的账号需由管理员先启用。

临时密码有效期 24 小时，登录后仅可在 15 分钟内改密或退出。设置 15 至 128 个字符的新密码后，重新签发会话并撤销其他设备。个人设置中的「账号与安全」支持修改密码、查看和退出登录设备。设备按浏览器会话识别。连续失败时按账号和请求来源限流，反向代理后的多个用户可能共用来源额度。管理员可以在审计记录中查看已登记账号的异常登录与重置事件。

所有 API 实例须共享支持原子替换和文件锁的 `FOUNDRY_VAR` 及同一 Redis。受限目录 `FOUNDRY_VAR/.auth` 含口令的独立盐和 scrypt 摘要，必须随成员配置备份并限制访问。迁移完毕后移除配置中的旧密钥，保留带 `password_only` 的成员索引。回退到不识别密码账号的旧程序时，禁止带着非密钥索引启动，先恢复对应的旧版安全配置并清除旧会话。

## DevWorker 发布后轮换

主机按 `/opt/fa-foundry` 的生产目录结构运行。用 root 在已核对的部署文件目录执行 `bash install-rotation.sh`，同目录需有 `rotate.py` 和三个 `fa-foundry-rotate.*` 单元。脚本先预演，保存原有的 `promote`，再为发布切换和轮换写入共用的目录锁。安装不会重启业务容器。依赖主机现有的 Python 3.11+、Docker、systemd、flock、GNU tar 和 zstd。

发布流程仍需生成 `backups/pre-版本号`。成功切换并验收后才写入 `logs/activated-版本号`，使用 UTC 时间 `YYYY-MM-DDTHH:MM:SSZ`。使用自定义切换脚本时，切换期间也应锁定 `releases` 目录。监听器在日志目录发生变化后重新核对成功记录，每天服务器时间 03:35 补检，错过时开机补跑。当前链接与最新成功记录不一致时暂缓操作。

- 保留最新两次成功发布前的原始 `data.tar`。更早的归档先核对 SHA-256，再压缩、回读、核对原始字节和 tar 目录。相同归档用只读硬链接共享，每个恢复点单独保留数据库、原配置和校验清单。不会按天数删除恢复点。硬链接共用磁盘数据，仍需另外保管异机备份。
- 保留当前版和另外两个最近成功版本。其余成功版本须满 24 小时并有备份记录，才处理对应旧发布目录、校验通过的上传包及不再引用的 API 和 Web 标签。保留引导版本、容器挂载和保留版本直接使用的镜像。禁止全局清理 Docker 数据卷。
- 清理前按旧发布目录、上传包和镜像标签定位对应的恢复点。已压缩的恢复点也会核对存储清单、原始清单和解压内容。执行前再次检查文件是否变动。校验失败时查日志，修复后重新预演。执行中若切版或目录锁被占用，后续触发会重试。查看日志里的 `compact`、`remove`、`untag` 确认范围。

```sh
cd /opt/fa-foundry
python3 -I maintenance/rotate.py
systemctl list-timers fa-foundry-rotate.timer
journalctl -u fa-foundry-rotate.service -n 30
# 需要立即执行已预演的轮换时
systemctl start fa-foundry-rotate.service
```

恢复旧归档时先在对应备份目录执行 `sha256sum -c SHA256SUMS`。按同目录 `RESTORE.txt` 在新的私有目录还原 `data.tar` 并与 `SHA256SUMS.original` 核对，使用同一恢复点的数据库和配置。切勿原地改写共享归档。暂停后续触发可执行 `systemctl disable --now fa-foundry-rotate.path fa-foundry-rotate.timer`，已启动的一轮应等待其结束。安装前的发布脚本保存在 `maintenance/promote.before-rotation`，恢复前核对后续发布脚本是否还有其他更改。

## 导入原始目录

1. 停止来源和目标写入，备份数据库和完整目录。保留旧目录中的文件、运行记录、对话和历次文稿。文件版 Web 还要等待排队消息处理完毕，并关闭 SQLite 写入连接。
2. 在空库中执行 [工作空间迁移](../migrations/001_workspace.sql)。已有试用库先备份，再由迁移所有者在事务中应用同一脚本，原有的上传唯一索引会替换成 `foundry_upload_source`。业务刷新按来源和期间去重，即使两个月数字相同也保留各自的批次。为运行角色授予 [初始化脚本](init-db.sh) 中列出的权限。保持行级安全，不给 API 数据库管理员凭证。
3. 将旧版 `var/` 的完整副本放入 `/data/var/workspaces/<工作空间标识>/var`。如需保留附件和对话工作目录，同时复制同级 `workspace/`。新服务仍会读取这些文件。不要在生产目录上原地试导。
4. 在目标 API 容器内或使用相同挂载路径和数据库配置的环境中执行预检。设置 `WORKSPACE_ID` 和 `WORKSPACE_VAR` 为同一工作空间，确保可用 `FOUNDRY_DATABASE_URL` 连接目标库。预检事务会回滚。

```sh
python tools/migrate_var_to_pg.py --var "$WORKSPACE_VAR" --workspace "$WORKSPACE_ID"
```

桌面版历史对话默认转为私有。预检中的 `unassigned_threads` 表示缺少归属信息的对话数。单人旧目录可以指定一个已登记成员的 ID，不能填写登录凭证或工作空间名称。以下命令中 `MEMBER_ID` 是接收该旧目录的成员 ID。

```sh
python tools/migrate_var_to_pg.py --var "$WORKSPACE_VAR" --workspace "$WORKSPACE_ID" --owner "$MEMBER_ID"
python tools/migrate_var_to_pg.py --var "$WORKSPACE_VAR" --workspace "$WORKSPACE_ID" --owner "$MEMBER_ID" --apply
```

多人旧目录改用 `--owners /path/to/owners.json`。文件为 JSON 对象，键取各任务 `sessions.jsonl` 中没有 `parent_session_id` 的根会话编号，值为成员 ID。示例为 `{"session-a":"mei","session-b":"lin"}`。未映射的历史对话会阻止正式导入。当命令可读取 `FOUNDRY_ACCOUNTS` 时，会验证归属成员已登记在目标工作空间、未限定组织并具有经理或分析师角色。文件版 Web 已有的归属和共享标识按原登记保留，迁移前请核对目标账号。桌面版子会话消息保留在原父会话下。

迁移会将登记的桌面工作路径重新定位到目标工作空间。自定义外部路径、旧工作目录中的绝对引用及对象网关权限需独立核查。同一批数据重复导入不重复写入历史事件。遇到同一标识对应不同记录、事件内容冲突、审计校验失败或未完成的消息队列会回滚。

迁移工具也会读取工作副本中的 `windows/<编号>/`。已锁定窗口须有 `lock.json` 和 `catalog.duckdb`，或有摘要及对应的本地对象。若只保留了远端对象，先按原摘要还原到工作副本。试算只读核对任务归属、锁定清单、表名和各表内容。正式导入将锁定底表按摘要写入目标对象库，数据库记录状态和摘要。数据库回滚时，已完成写入的不可变对象可能保留，重试会按同一摘要复用。不要删除共享对象。未锁定窗口仍需共享文件卷。

正式切换前，重启 API，按角色打开历史任务，抽查对话、运行、文稿、工作簿定位和签发记录。回退时恢复同一时间点的数据库和文件快照。

## PostgreSQL 回归

```sh
.venv/bin/python tools/verify_postgres.py --shards 4 --shard 0
.venv/bin/python tools/verify_postgres.py tests/test_migrate_var.py tests/test_pg_repository.py
```

[验证工具](../tools/verify_postgres.py)按测试文件分组。完整后端回归需要运行第 0、1、2、3 组，或省略分组参数一次运行全部。每组新建独立的 PostgreSQL 容器，测试角色不能绕过行级安全。测试临时目录使用 `workspaces/<用例>/var` 结构。命令结束时报告工作空间和记录数量并删除该临时容器。明确验证旧版文件存储的用例仍走文件模式。前端与 Linux 沙箱单独验证。

## 验证

```sh
.venv/bin/python tools/verify_web.py --trial single
.venv/bin/python tools/verify_web.py --trial team --origin http://127.0.0.1:5274
```

仅在隔离试用环境运行。脚本用实际 Web 接口创建或复用示例，核对 83 条控制、79 条相符、4 处差异，检查示例基数，下载并打开报告 PDF。真实企业登录、Excel 宿主和消息渠道需在客户测试环境单独验证。Linux 脚本执行需另备 [nsjail 工作环境](sandbox/README.md)。默认镜像缺少该隔离时拒绝执行脚本。


## 双实例验收

在仓库根目录运行以下命令。需要 Docker Compose、已安装 Web 依赖的 Python 环境和 Playwright Chromium。脚本只绑定两个随机回环端口，运行中会停启第二个测试入口。不要将输出文件指向已存在的文件。

```sh
.venv/bin/python tools/verify_collaboration.py --output /tmp/foundry-collaboration.json
```

工作空间迁移中的 `foundry_dashboard_head` 索引按工作空间、任务和序号选取最新看板。运行账号仍使用原有行级安全策略。在多个 API 实例间保持相同的登录配置、数据库、Redis、共享卷路径和传输签名密钥。反向代理需要关闭事件流缓冲。
