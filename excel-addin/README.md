# FA Foundry Excel 加载项

管理员将 FOUNDRY_PUBLIC_ORIGIN 设为实际部署的 HTTPS 站点。在该站点下载 `/excel/manifest.xml` 后导入 Excel。仓库内的 XML 是占位模板。打开任务窗格后使用同一站点的登录会话，选择任务并连接。每位用户在每个任务中有独立的工作簿会话。应用输出要求经理权限。

## Reusable real-host verification workbook

Root integration also provides `tools/verify_excel_host.py` for repeatable Mac Excel host acceptance. The tool builds a synthetic `.xlsx` fixture with the Office developer registry reference used by Microsoft Office-Addin-Scripts templates, so opening the workbook can auto-load this taskpane without relying on the add-ins picker UI. A typical root-run command is:

```bash
python tools/verify_excel_host.py \
  --fixture build/excel-host/host.xlsx \
  --manifest /path/to/downloaded/manifest.xml
```

The expected host acceptance proof is workbook-level, not just bridge API health: input/import/run/preview/apply should leave `B2=130`, `D2=40`, `G2=40`, `H2=80`, preserve the notes/formula/chart areas, and record host telemetry.

## API contract used by `taskpane.js`

The taskpane maps each path below to `/api/tasks/{task_id}/excel/{command}` and sends the session CSRF token. Every POST body includes `workbook_id`; the workbook id is created and persisted by Office document settings in the host workbook. Each session keeps its own record of a workbook: a session that opens a workbook another session used sees none of that session's bindings, imports, previews or telemetry, and its imports never join the other session's context. A record saved before records were kept per session gives each session only the imports it filed there, with their input bindings; output areas are bound and previews made again.

- `GET /api/context` returns the task/session context, this session's workbook buckets and recent host telemetry, finance datasets/contexts, and authorized successful finance runs for the current session snapshots.
- `POST /api/register-workbook` records workbook identity and host/API support telemetry metadata. Workbook URL is stored only as a hash.
- `POST /api/telemetry` records bounded host operation events, the latest 500 per session, such as ready, register, import, run, preview, apply, recalc, and save.
- `POST /api/register-bindings` registers real Office.js binding metadata and server-computed baseline hashes from the current cells. Output bindings marked `dedicated_area` become preauthorized write areas. The manager-facing management template adapts to the selected table headers, so a normal two-column `management_account`/`amount` range imports with organization, period, currency, unit, and scenario supplied by scope fields.
- `POST /api/import-binding` imports only an input binding matrix into a new immutable snapshot. It preserves existing session snapshots and the latest distinct input bindings this session imported into the workbook for its finance context. Child sessions cannot import new Excel snapshots.
- `POST /api/run-metric` delegates to the existing `FinanceStore` metrics path with the current session context.
- `POST /api/preview-output` accepts selected output writes and current cell snapshots. The bridge ignores caller-supplied baselines, uses the registered baseline including formulas, and returns conflicts plus exact typed cell values.
- `POST /api/apply-output` requires the same workbook, binding, range, preview id, current cell hashes, and explicit conflict resolutions. It returns only selected cells to write; Office.js applies them one cell at a time so nonselected formulas, styles, charts, and manual cells remain untouched.
- `POST /api/ack-output` is called only after Office.js `context.sync()` succeeds. It accepts the preview id plus actual snapshots for applied cells, verifies the addresses and values match the authorized writes, and then advances baseline hashes for those cells only.

## Office.js host APIs

The taskpane checks `Office.context.requirements.isSetSupported("ExcelApi", "1.1")` before using `Excel.Binding.getRange()`. Full workbook recalculation uses `context.application.calculate(Excel.CalculationType.full)`. Workbook save checks ExcelApi 1.11 before calling `context.workbook.save(Excel.SaveBehavior.save)`.

Microsoft references:

- Excel add-ins and workbook APIs: <https://learn.microsoft.com/en-us/office/dev/add-ins/excel/excel-add-ins-workbooks>
- ExcelApi 1.11 requirement set, including `Workbook.save`: <https://learn.microsoft.com/en-us/javascript/api/requirement-sets/excel/excel-api-1-11-requirement-set>
