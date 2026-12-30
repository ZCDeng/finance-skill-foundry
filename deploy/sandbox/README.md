# Linux 分析脚本与后台作业

## 启动和验证

团队试用命令 `python3 deploy/start.py --team` 会启动独立的脚本工作容器。单节点试用可加 `--sandbox`。宿主机不能创建所需 Linux 命名空间时，工作容器拒绝就绪。使用 `--no-sandbox` 可以只启动其他功能，脚本会返回不可用。

```sh
python3 deploy/sandbox/verify.py
```

启用 AppArmor 的 Ubuntu 主机上，Docker 默认策略可能拒绝 nsjail 在私有挂载命名空间内初始化。先用 `docker info --format '{{json .SecurityOptions}}'` 核对 Docker 实际启用的策略。若包含 `name=apparmor`，使用与 DevWorker 一致的[脚本容器专用策略](worker.apparmor)。已有同名策略时先核对内容，避免替换正在使用的策略。

```sh
sudo apparmor_parser -a deploy/sandbox/worker.apparmor
python3 deploy/sandbox/verify.py --apparmor
```

在长期部署中，加载该策略后，在 `compose.sandbox.yml` 后追加 `-f deploy/sandbox/apparmor.yml`。仅脚本容器选择该策略，仍使用原有 seccomp 过滤、非 root 身份、只读根目录、断网和空能力集。CI 的临时主机在验证结束后卸载本次加载的策略。验证失败时先输出脚本容器日志，再清理测试项目。

此命令创建隔离的 Compose 测试项目，运行后只删除该项目。验证包括空脚本启动、输入只读、网络和子进程拒绝、写入超限、取消、超时、账龄脚本归档与签名下载。企业部署先运行 `python3 deploy/sandbox/prepare.py`，然后在原有 Compose 文件列表后加入 `-f deploy/compose.sandbox.yml`。各条命令从仓库根目录运行。

## 工作进程

- [构建准备](prepare.py)固定 [nsjail](https://github.com/google/nsjail/tree/f78475530b46d0186111a9096b30725f816b55fe)、[Kafel](https://github.com/google/kafel/tree/76d0f41bf3eb5c4008713d64b9767b461a9129a3) 和 [Moby 默认策略](https://github.com/moby/profiles/blob/8c7b0d245fcc96dcb12ded02e1c2a976933cda90/seccomp/default.json) 的提交和 SHA-256。首次构建需下载依赖。缓存位于 `build/sandbox/`。
- [工作容器](../compose.sandbox.yml)只持有 Unix 套接字目录，断网、非 root、只读根目录、无容器能力，不挂载应用数据、凭证或 Docker 套接字。仅工作容器的系统调用策略额外允许同时创建用户、进程、网络和挂载命名空间，以及建立沙箱文件系统所需的操作。API 使用原有容器策略。
- [传输协议](../../foundry/compute/script_worker.py)按清单流式传输本次输入，双方检查路径、大小和内容摘要。每个工作容器串行运行。输入合计限 512 MiB，使用临时内存盘。脚本地址空间为 512 MiB，输出目录使用 16 MiB 的独立内存盘。临时目录随请求清理，只有成功完成的脚本才会交付文件。
- [运行自检](../../foundry/runner_entry.py)在用户代码运行前核对有效权限、独立 PID、非 root 身份、附加的内核过滤器和地址空间限制。在沙箱内只读挂载当前子进程的状态文件。宿主内核策略、CPU 架构或安装路径不匹配时停止执行。已在 Docker Desktop Linux arm64 实测，客户 Linux 环境需独立验证。

## 作业租约

执行中的脚本和本机子会话每 5 秒续租，租约为 20 秒。过期后不能复活或用迟到结果覆盖失败状态。Web 服务每 5 秒按已登记工作空间清理，包括已归档任务。也可以用下列命令手工清理，传入与应用相同的数据库环境。命令可重复执行，不会重跑旧脚本。

```sh
python -m foundry.analysis_jobs --reap --var /data/var
```

多工作空间使用各自的 `/data/var/workspaces/<workspace>/var`，可附加 `--task <task_id>` 限定单一任务。无定时清理时，作业列表和状态刷新也会处理过期租约。清理不会向可能已被复用的 PID 发信号。

## 文件与计算

Web 工作空间创建 `period_results` 后启用对象存储和独立计算进程。桌面历史任务保留本机快照兼容路径。以下配置均为服务端环境变量，脚本不继承。

- `FOUNDRY_BLOB_ROOT` 指定已挂载对象目录。默认使用工作空间的 `objects` 目录。
- `FOUNDRY_BLOB_URL` 指定 HTTPS 对象网关前缀，优先于挂载目录。网关须支持 `PUT/GET <前缀>/<工作空间路径的 SHA-256>/<内容 SHA-256>`，对 `If-None-Match: *` 重复写入返回 412。可通过 `FOUNDRY_BLOB_TOKEN` 配置服务端 Bearer 令牌。各副本须使用相同的工作空间绝对路径。该接口需要支持上述约定的网关，不能直接填写 S3 存储桶网址。
- `FOUNDRY_TRANSFER_KEY` 为多副本共享的高熵签名密钥，至少 32 字节。未配置时单进程临时生成，服务重启会使原签名失效。
- 已登录的客户端以 CSRF 保护的 POST 请求访问 `/api/blobs/presign`，查询参数为 `method=PUT&name=<文件名>` 或 `method=GET&name=<已授权下载句柄>`。返回的同源地址限当前工作空间、用户、方法和文件，5 分钟有效。PUT 请求体直接发送文件字节并传 CSRF 头。下载不能通过原始对象摘要寻址。
- SQL 计算的 DuckDB 内存上限为 256 MB，最多运行 60 秒。收费明细采用 1.5 GB，年度分片与收缴率计算各最多运行 120 秒。监督进程对计算子进程另设 2.5 GB 峰值限制。上传原件与本地历史快照仍需保留。
