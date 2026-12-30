# 导入通道与可信数字

管理员在“集成”中创建通道并分配负责人。服务令牌只显示一次。请将它存入客户侧的密钥管理器，仅通过 HTTPS 请求的 Authorization 头传递。上传令牌和只读令牌按工作空间独立签发，可单独撤销。网页使用登录会话和 CSRF 校验。

## 拉取可信数字

`GET /api/integrations/{workspace}/certified?period=2026-08&version=1&format=json`

```sh
curl -fsS -H "Authorization: Bearer $READ_TOKEN" \
  "$ORIGIN/api/integrations/$WORKSPACE/certified?period=2026-08&version=1&format=csv" \
  -o figures.csv
```

期间用 YYYY-MM。版本号从 1 起，省略时读最新正式版本。请求 `version=0` 只读已完成的内置参考示例。没有这个版本返回 422。令牌失效、跨工作空间或用途不符返回 403。

JSON 响应包含 `workspace` 和 `figures`。CSV 第一行是字段名。数值用十进制文本表达，按原始单位输出。同一签发记录不变时，重复请求的顺序和出处编号稳定。重新确认基数、认可看板和签发报告会改变同一期间版本下的可见内容。

| 字段 | 含义 |
|---|---|
| period, version | 期间与月结版本 |
| kind | basis 为已确认财务基数，card 为已认可看板数字，report 为已签发报告引用的运行数字 |
| metric, organization | 指标和组织。限定组织的令牌只返回精确匹配的行，不返回无所属组织的合计 |
| value, unit | 结果值与单位，比例保留原始精度 |
| evidence_label | 数字的证据标签，快报标注初步，估算单列 |
| confirmed_by, confirmed_at | 确认人或签发人和时间 |
| source_id, link | 出处编号和应用内相对链接。以实际应用域名打开 link，按登录成员权限查看原始单元格 |

空结果表示当前没有符合授权和确认条件的数字。来源链接不传递服务令牌。接口不返回房产或账单明细。请按 `(workspace, period, version, source_id)` 存储，并在重新拉取时同步撤回的数字。

## 推送月结结果包

```sh
curl -fsS -H "Authorization: Bearer $PUSH_TOKEN" \
  -F period=2026-08 -F as_of=2026-08-31 -F currency=CNY -F unit=万元 \
  -F close_status=external_closed -F source_system=ERP \
  -F 'files=@月结套表.xlsx' -F 'files=@预算.xlsx' \
  "$ORIGIN/api/integrations/$WORKSPACE/push"
```

请求为 multipart/form-data，可重复提供 files。close_status 可选 external_closed、post_close_adjusted、preliminary_closed。借贷未定时提供 direction，取 debit_positive 或 credit_positive。已确认列角色按工作表和 Excel 列名指定，例 `column_roles={"利润表":{"A":"account_name","B":"actual","C":"budget"}}`。同一工作空间、期间和用途下内容相同的文件包返回原结果及 `duplicate=true`。受阻的结果包不会生成可用版本。

默认 kind 为 period。已有月度分析后，可使用 template 上传单份标准模板，或用 property、receivable、receipt 分别上传房产主数据、应收、实收。导入后需在应用中复核字段映射和数据问题。服务令牌不能确认财务基数和计提政策。

## 对象存储与通知

将工作空间专用对象目录挂载到该工作空间的 `var/integrations/incoming/{通道ID}`。每批建独立目录，先写文件，最后写 manifest.json。每 30 秒扫描，也可以在集成页主动扫描。清单示例为 `{"period":"2026-08","as_of":"2026-08-31","currency":"CNY","unit":"元","close_status":"external_closed","files":["月结.xlsx"]}`。只读取清单目录中的文件，禁止符号链接。

默认只有站内通知。启用外部推送需要接收人订阅、管理员配置地址、经理确认按事件发送，以及部署方配置 `FOUNDRY_DELIVERY_ENABLED=1` 与 `FOUNDRY_PUBLIC_URL`（HTTPS）。邮件另需 `FOUNDRY_SMTP_HOST`、`FOUNDRY_SMTP_FROM`，或按需配置 `FOUNDRY_SMTP_USER` 与 `FOUNDRY_SMTP_PASSWORD`。机器人支持企业微信、钉钉、飞书官方地址。推送前应确认目标群成员均有相应组织权限。应用不能校验群内实际人员。更改订阅或渠道后需要重新确认。
