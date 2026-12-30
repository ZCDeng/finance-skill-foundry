# 旧版期间流程

入口为「月结工具箱 → 旧版期间流程」。先选任务，创建窗口，导入资料并锁定口径，再登记问题和生成结论稿。后继窗口保留原窗口记录。旧窗口只能读取本任务登记过的表。Web 服务校验任务归属和当前登录身份，文件使用上传句柄。管理人员仍可通过 CLI 调用对应的领域服务。

以下为 CLI 用法。桌面分发、独立图表服务及其进程管理操作已经下线，历史说明保存在 Git 基线 `40e357c`。

## Period loop

```bash
foundry --var VAR create
foundry --var VAR import --coa COA.xlsx --aux AUX.xlsx --map MAP.xlsx --named NAMED.json
# or, after a paperclip drop whose stems are coa/aux/map/units/gl:
foundry --var VAR import --drop-dir .dsh-uploads/SESSION
foundry --var VAR lock
foundry --var VAR record-questions --questions QUESTIONS.json
foundry --var VAR emit-brief
foundry --var VAR workpaper
# after a re-import, the follow-up's workpaper is on the brief's window, not on current
foundry --var VAR workpaper --window WINDOW
foundry --var VAR query-locked --text "..." --tables gl --split-by unit_id --brief-window WINDOW --question-id QUESTION
```

CSV, XLSX/XLSM, and tabular JSON inputs are supported.

`--named` takes JSON inline, or a path to a JSON file, in one of three shapes:

```jsonc
[{"id": "gl", "path": "gl.xlsx"}]                                  // a list of entries
{"gl": "gl.xlsx", "ar": "ar.xlsx"}                                 // an id-to-path map
{"coa": "coa.xlsx", "units": "units.xlsx",                         // an envelope: defaults
 "tables": [{"id": "gl", "path": "gl.xlsx"}]}                      //   plus the table list
```

Anything else is refused by name. A dict carrying `coa`/`aux`/`map`/`units` but no `tables` key is refused as a malformed envelope rather than read as an id-to-path map. Referenced files resolve relative to, and must stay inside, the descriptor's directory. Explicit CLI paths remain available for operator-selected files.

Exit codes: `0` done, `2` argparse usage error, `3` domain refusal. `python -m foundry.probe` uses the same three.

A table id becomes a SQL identifier, so `ar-2024-08.xlsx` is the table `ar_2024_08`. Questions and `query-locked --tables` accept either spelling.

## Method skills

Four close methods ship in `method/`. They are kit files, not `var/skills/`.

```bash
foundry --var VAR method-skills
```

Numbers still come from the locked window. See `method/FOUNDRY.md`.

## Authoring done-gate

`mark-done` requires both authored instructions and a machine-readable capability contract, then runs the bundled period fixture:

```text
SKILL.md
foundry.json  # schema finance-skill-foundry/f2-skill@1
```

The contract must declare the ordered F2 tools (`import`, `lock`, `record-questions`, `emit-brief`, `query-locked`), the locked-window safety policies, and bindings to `FOUNDRY.md` and `CONNECTORS.md`. This keeps per-period questions out of the portable skill.
