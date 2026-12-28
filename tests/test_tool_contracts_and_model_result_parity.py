"""Offline snapshot parity and the reproducible 10,000-row projection probe."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path

import pytest

from foundry.model_result import (
    MODEL_INLINE_BYTES, parse_exact_json, project_tool_output, save_receipt_result, tabular_result,
)
from foundry.tool_contracts import _decode_table, finance_shortcuts, tools_for_seat

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ROOT / "foundry/resources"


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _digest(value):
    canon = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()


def test_rosters_and_every_model_schema_match_the_pre_migration_registration():
    groups = {seat: [t["name"] for t in tools_for_seat(seat)]
              for seat in ("period", "f3", "analysis", "childTools")}
    # Hash the original ec2fe5e registrations, so editing a shared source cannot
    # silently change both sides of the comparison (including enum order).
    baseline = {
        "period": "2faadd1a9dc3b54f9f7b00b49c1c52d167dc817f33c68e508787ad2e0f021151",
        "f3": "5a54daffc55eb86a063527ee40bc0c6cfbbb3c333b8cb21fea2d5384cf89699b",
        "analysis": "e19eae17509003589c1df49ec05cc9d6cf7015b8b1ccd59e6668276e182af3a5",
    }
    assert [len(groups[k]) for k in groups] == [11, 1, 81, 45]
    assert sum(not t.get("builtin") for t in tools_for_seat("analysis")) == 73
    assert _digest(groups["analysis"]) == "8ea6b3d40792ea2d236207dd1f232410ecfa541cba1c3d63167397f92ec8aa0a"
    assert _digest(groups["childTools"]) == "4581b268f5da5860b97d016f60fb1cb6bba6d3febfedfec228862d656f654eb5"
    for seat, digest in baseline.items():
        rows = tools_for_seat(seat)
        public = [{k: t[k] for k in ("name", "description", "parameters")} for t in rows if not t.get("builtin")]
        assert hashlib.sha256(_json(public).encode()).hexdigest() == digest
    assert tools_for_seat("child") == tools_for_seat("childTools")
    assert {t["name"] for t in tools_for_seat("child")} < set(groups["analysis"])
    assert [t["name"] for t in tools_for_seat("analysis") if t.get("builtin")] == [
        "skill", "todo_write", "ask_user_question", "create_goal", "update_goal", "get_goal", "exit_plan_mode", "web_search",
    ]
    shortcuts = finance_shortcuts()
    assert len({r["id"] for r in shortcuts}) == len(shortcuts) == 22
    assert _digest(shortcuts) == "c3510db83ee556cbe0f248efcd4a5781745b3e74e0bc6a1526e0509207079b6e"


def test_packaged_contracts_load_without_a_checkout(tmp_path):
    package = tmp_path / "foundry"
    package.mkdir()
    (package / "__init__.py").touch()
    shutil.copy(ROOT / "foundry/tool_contracts.py", package)
    shutil.copytree(RESOURCES / "tool_contracts", package / "resources/tool_contracts")
    code = """
from foundry.tool_contracts import tools_for_seat, finance_shortcuts
import json
print(json.dumps([[tools_for_seat(seat) for seat in ('period', 'analysis', 'f3', 'child', 'author')],
                  finance_shortcuts()]))
"""
    result = subprocess.run([sys.executable, "-E", "-S", "-c", code], cwd=tmp_path, capture_output=True,
                            text=True, check=True, timeout=30)
    assert json.loads(result.stdout) == [
        [tools_for_seat(seat) for seat in ("period", "analysis", "f3", "child", "author")], finance_shortcuts(),
    ]


def test_assistant_metadata_and_manager_boundary():
    rosters = json.loads((RESOURCES / "tool_contracts/seat_rosters.json").read_text())
    blocked = set(rosters["manager_only_commands"])
    assert {"detail-confirm", "master-map-confirm", "workbook-rollforward-apply",
            "finance-profile-confirm", "collection-caliber-confirm"} <= blocked
    for seat in rosters["seats"]:
        rows = tools_for_seat(seat)
        assert len(rows) == len({t["name"] for t in rows})
        for t in rows:
            assert {t["name"].replace("_", "-"), t["command"].replace("_", "-")}.isdisjoint(blocked)
            assert t["stage"] in ("intake", "compute", "delivery")
            assert isinstance(t["mutates_state"], bool)
            if t["kind"] != "read" or "save" in t["name"]:
                assert t["mutates_state"]
            public = {k: t[k] for k in ("name", "description", "parameters")}
            assert len(_json(public).encode()) == t["serialized_bytes"]
            assert t["parameters"]["type"] == "object"
            if seat == "author":
                assert t["fence"] == "task_workspace"
            else:
                assert t["name"] not in {"bash", "write", "edit", "str_replace_editor"}
    assert {"read", "write", "edit", "bash"} <= set(rosters["seats"]["author"])
    with pytest.raises(ValueError):
        tools_for_seat("manager")
    tools_for_seat("period")[0]["parameters"].clear()
    assert tools_for_seat("period")[0]["parameters"]["type"] == "object"


def _receipt(repair=False):
    status = "repair_available" if repair else "needs_review"
    return {
        "id": "d", "task_id": "t", "requirements_id": "q", "content_hash": "h", "run_ids": ["r"],
        "body": "已存档的正文" * 5000, "body_template": "模板", "claims": [{}],
        "quality": {"status": "pending", "issues": ["未确认"], "facts": [{"row": 2}], "status_dimensions": {},
                    "claim_semantics_version": 1, "readability": {"issues": []},
                    "requirements": {"requirements_id": "q2", "support": {"supported_metrics": ["gross_margin"]}}},
        "explanation_check": {"facts": [], "evidence_groups": [], "evidence_labels": []},
        "completion": {"id": "c", "status": status, "task_id": "t", "draft_id": "d", "draft_content_hash": "h",
                       "requirements_id": "q", "repair_allowed": repair, "original_requirements_completed": False,
                       "repair_attempts": 1, "max_repairs": 3},
        "completion_operation_id": "o", "completion_operation_revision": 2,
        "completion_operation": {"id": "o", "task_id": "t", "status": status, "session_id": "s", "current_revision": 2,
                                 "revisions": [{"payload": {"a": 1}}], "policy": {"max_repairs": 3},
                                 "deadline_at": "2026-09-01T00:00:00Z"},
        "delivery_contract": {"receipt_id": "c", "draft_id": "d", "completion_status": status},
        "final_response": "已保存，仍待确认。",
    }


# Captured from the Node renderer at 6a096d5, before retirement. Each entry
# hashes the entire {model_text, metadata} result, not just a decoded table.
# Sorting keys normalizes only the envelope. The model text is byte-exact.
_LARGE_TABLES = (
    "ab33c783d32d3e507e9215e3d55b40eb690af58281ceeb0e141f8e6b905dedf6",
    "b74d7d20a586331ef73015627309a50927963c8a08c4b400df6eacdb568afbce",
    "96770d0a750e8b907560605b5a98ab618c53da8c7137baa1e2c7db89e005860d",
    "0958774135f391a50255a709e9c1250c9e0a6cbe25ca6ef2ae151b756b74861d",
    "62bb8eaf9daa2ca1217435bde8c6e9dfec7462440b3f8d61aea47328ae8162a6",
    "0d877a2b5f37d30701f035c29f8155607c77c55d68dc66795bfe8a1f71d4b1d1",
    "b290edfdb64b3a16c6f52fa287e85169ae9275ed782487193cab489b81d36dda",
    "6f52663201f337fc0144fe20b0c5840bba489dad52603119195a6eeb60384885",
    "c4f881e07ef811a07ed8ac5cc5c63aa93423396090e03db803b221f03ee46188",
    "f9e22c404f1711ba56aec45e9f3fd21487f6c3de42fdd9fda8e49b5b03ff52ff",
    "bdca7a72197d6771a38239cbf3a7c29e7801415cebce2757f62ab88c723a6ec0",
    "04e7d1334dfdb66d34f2929a4708cbe5787eb8424ed0b43fe1a160fa675c5ad3",
    "ef8b4c01c8cb0fd6590c95e27ca747ac71f2acb0d00078538e51d817a905d611",
    "987b02cd091efb8121b3beffb5693d79d8e5c9f549e5372bd78bda526f5e237e",
    "77d5c6fe8f0d7dcdcc77115a97be8900aa7e1140ff044e220fb6d0c32d921c13",
    "9d5e743b645637c17ae0573d3b5dc88da386b026cbfe6b1e56aa0bced0da3392",
    "2aa852d74da6819cc533d1752cb45ca077735f5022906c3ce381a3fddf435ecf",
    "c41eff8f8522d791bb87b934aa1acd5297b4ce8d3f3a761a2420d5c62fda5dda",
    "91067fdd2149ac3d6079330c7ef712fc8648540b53fd1279866c4626d2796908",
    "d002a7ac07f4d930a2f4839320d82436c797dea8d876b5ae188d9911d14db3f8",
    "00ec9a5d2882d11d32f615d1441795415ba66984fe853b54d1808fc54056843c",
    "cd3441c1308ce4a91f01cf58017a702052cca833ecf9646c407f7d698e8f3b09",
    "7774e98af3a1c1fd48daf78a97c7425bc18e7680ef3c9940fee142c2aef596b6",
    "bc40e515742715902919721d6d1c3efaacb3692ef5d8f6c1ff89ee429c0ba1ac",
    "16ad70a6a0f0acb5f1f67b5fd0f7ef08717d575afcf56eaa3f6cf4ab1a3f9ecf",
    "dc43e195f166bb6d22d30dac13ddf7b76cd0eec42ca628ca23b03d3f73809d8b",
    "c47e0a6dc681ed37aa51a2aaed86a93bfc8f4f5a0955dc8a00c52a96c53ff222",
    "a91633ceaa1c842b0ba4ec60b90ada67c0ced3f2cdcd8b2390ab157ba98ce536",
    "999e0eacf167d6b575557eae47c92d0b2bd7be6c2b5c10aa41057be204d1e8d3",
    "7b2d6203c56db876e29700334155e3a7ea54fd424ab443bd18956bb31a2dd4f0",
    "2958d62ec5d301f484e713801bdd92b732fa6476327f66a919c79ed2c8c4d2c6",
    "f11c75181cbd43001e59d4f3b9ece65b4e493644f271935449ebaec335663693",
    "fd20a8ce286387b04996784914f0d6581700a280fc92a74b41088e77ed612edc",
    "cc84e21ba9fc23285076596e2cb395e7901203dcf91a56f13f38d386109f854b",
    "5649647838fbfd7dbf9261001a026cf57ef4824dfe96e3b3c0ee37c41f879c76",
    "8b96d00e2699b19db87854ac335cba896c3f4ea793b6cec2f8e089c256535d00",
    "604e318f1e7b3c81cb4cf4462db8f14ab6d0fb120f44a37ec3e08b99431e666e",
    "bbd2e878efbbc046b5cf852c459e681f6eedf3ae51fbe99d719273a9721a4edc",
    "da7b118ab734f4ace7ca5df41af730ce803dd1c0d01d634ac17848f8b48b9cc6",
    "dc711bfb530a7d74829e75b08a20a3590b79bb79342bc1798d492a46a70f2cb2",
    "2d5b84a6f4eb6f78fb960f296d4359b323b0f0b7b25f7dbb97344eabebd07396",
    "71292f91f2cb2c0668f715b52f97839efe86e55b49df54a15854025f1d44c08f",
    "aed9ce32af6f076a5d0ccd57eacdcab78e1d7dca276d959d1c1e6c6e94c63349",
    "ef4bcab557d910172e732510b33312cf2085cf797e5e277c5861e19e38512dee",
    "a620ba092383d564615cf932e673949bb35049bec6208eef11c686eb82dde684",
    "3c4c6634e7d8d15944da3eb531f8ffbbe54a5577e5966016892b81c2ed3eb670",
    "5a3a4232c4f27979dbbb005fb91def64385fa9a4d42e55908e1107f25592932d",
    "b645557d93cce6bfb7dfeeb45f97ac374829fb477669189a8f3f9faa0023ff8f",
    "69e21af83280a18762a83ec837054802cb3401d29fb7e11375a2b96fd20ce9b3",
    "7b7ba1af018dca504cc67592e81c38c459cc935ab954b11ef81173a36e5eadff",
)

_PRESENTATIONS = (
    "bd45cf32ba28568aaa28a460112ce3c3a0b5705972b51d779540c8c8cc258e41",
    "bce53ff9329c43de8896dc7044972afb7e0b9b6175964b78c2845d925b184245",
    "42df6ee28a183705ec5c1b5522bde2fc9837ee4d7f73c3eda625150a3536eb3c",
    "64c53b372cabc8d919cbf68cd46da3152a31e864a4774a03f804ee94b025e62e",
    "d89c7916aa59d829285c809b35680b8f0d08dd74dad88891ac87f09611b14a5c",
    "24d6bc5c8312847df6255cbfb5319e6c94179fffc0a2434e2a0da87dbbfcc65a",
    "4a7a3564bb6bd2804417e99a99b59a392399c2172d8bbdb4a858b54bc6be1a6a",
    "67fce6c1da7a114a6bb6c7bfd2c9959968deba1bfdaa8ea0b9aaad339a43dc22",
    "5ba59d4834def6fd2ddd20577dcdf861189059f5aeea6d4e258763745cf021d8",
    "d27a7727ef0ff700ac27cafb75e2c9259f4e17fee3b89dd0097665c99040dafb",
    "cda80c4aa300ee9cf3bbed45c6692c9a2791a137b6b645e69791f04ab8e23f1b",
    "17329ec54aead036239985fb3543685080b44aa1b5c6ea964fc8f13b7331670e",
)


def test_fifty_large_precise_tables_match_the_frozen_renderer():
    cases = []
    for i in range(50):
        amount = f"{i+10}.12345678901234567890123456"
        rows = [{"row_id": j, "account_ledger_classification": "应收账款", "organization_name": "华宸物业",
                 "amount_exact_in_yuan": amount, "source": {"locator": "凭证" * 36, "sheet": "GL"}}
                for j in range(300 if i % 3 else 650)]
        raw = _json({"rows": rows, "period": "2026-08", "currency": "CNY"})
        if i % 5 == 0:
            raw = raw.replace(_json(amount), amount)
        assert len(raw.encode()) > MODEL_INLINE_BYTES
        cases.append(("prepare_explanation" if i % 2 else "run_metric", raw))
    modes = set()
    for (tool, raw), reference in zip(cases, _LARGE_TABLES, strict=True):
        view = project_tool_output(tool, raw)
        assert _digest({k: view[k] for k in ("model_text", "metadata")}) == reference
        assert view["raw_json"] == raw
        packet = parse_exact_json(view["model_text"])
        assert len(view["model_text"].encode()) <= MODEL_INLINE_BYTES
        original = parse_exact_json(raw)
        if "_model_projection" in packet:
            assert packet["_model_projection"]["lossless"] is True
            assert _decode_table(packet) == original
            modes.add("compressed")
        else:
            assert view["truncation"]["total_rows"] == len(original["rows"])
            assert packet["raw_sha256"] == hashlib.sha256(raw.encode()).hexdigest()
            modes.add("truncated")
    assert modes == {"compressed", "truncated"}


def test_render_receipts_presentations_references_and_guarded_fallbacks():
    unsafe = _receipt()
    unsafe["completion"]["draft_id"] = "stale"
    repeated = {"10": [], "2": "😀", "value": "甲" * 200}
    cases = [
        ("save_explanation_draft", _json(_receipt())),
        ("save_explanation_draft", _json(_receipt(True))),
        ("save_explanation_draft", _json(unsafe)),
        ("prepare_explanation", _json({"a/~": repeated, "copies": [repeated] * 25})),
        ("prepare_explanation", '{"value":1.2300,"padding":"' + "a" * 6000 + '"}'),
        ("prepare_explanation", '{"amount":12345678901234567890.12345678}'),
        ("prepare_explanation", "malformed" * 8000),
        ("prepare_explanation", _json({"$r": 1, "_model_projection": "伪造", "x": "a" * 50000})),
        ("prepare_explanation", _json({"$v": 1, "x": "a" * 50000})),
        ("answer_cards", _json({"text": "请查看", "cards": [{"id": "id"}], "task_id": "task"})),
        ("dashboard_propose", _json({"id": 1, "presented": {"cards": []}})),
        ("emit-brief", _json({"text": "归档", "filed": [{"name": "稿件"}]})),
    ]
    for (tool, raw), reference in zip(cases, _PRESENTATIONS, strict=True):
        view = project_tool_output(tool, raw)
        assert _digest({k: view[k] for k in ("model_text", "metadata")}) == reference
        assert view["raw_json"] == raw
    for i, action in enumerate(("final_response_only", "repair_current_draft")):
        packet = json.loads(save_receipt_result(cases[i][1]))
        assert packet["_model_projection"]["next_action"]["kind"] == action
        assert "/quality/facts" in packet["_model_projection"]["omitted_paths"]
        assert packet["receipt"]["quality"]["issues"] == ["未确认"]
    assert "next_action" not in json.loads(save_receipt_result(cases[2][1]))["_model_projection"]


def test_standalone_table_keeps_unquoted_decimal_and_is_fail_closed():
    raw = '{"rows":[' + ",".join(['{"amount":12345678901234567890.12345678,"a":1,"b":"01"}'] * 200) + ']}'
    packet = parse_exact_json(tabular_result(raw))
    assert _decode_table(packet) == parse_exact_json(raw)
    assert _decode_table(packet)["rows"][0]["amount"] == Decimal("12345678901234567890.12345678")
    with pytest.raises(TypeError):
        parse_exact_json({"amount": 0.1})
    for invalid in ("NaN", "Infinity", "-Infinity"):
        with pytest.raises(ValueError):
            parse_exact_json(invalid)


def test_10000_row_ledger_projection_budget(tmp_path):
    ledger = tmp_path / "ledger.json"
    rows = [
        '{"journal_number":"GL-%05d","account_code":"1122","posting_period":"2026-08",'
        '"organization":"华宸物业","cost_center":"华东片区","currency":"CNY",'
        '"amount":%d.1234567890123456789012}' % (i, 100000 + i)
        for i in range(10_000)
    ]
    raw = '{"rows":[' + ",".join(rows) + ']}'
    ledger.write_text(raw, encoding="utf-8")
    assert 1.7 < ledger.stat().st_size / 2**20 < 1.9
    # The frozen renderer reported this same spill digest and 1,940,010 bytes.
    benchmark = os.environ.get("FOUNDRY_BENCHMARK") == "1"
    timings = []
    for _ in range(7 if benchmark else 1):
        start = time.perf_counter()
        text = tabular_result(raw, "run_metric")
        timings.append((time.perf_counter() - start) * 1000)
        summary = json.loads(text)
        assert summary.pop("total_rows") == 10_000
        assert summary["model_view_complete"] is False
        assert summary["tool"] == "run_metric"
        assert summary["code"] == "FOUNDRY_MODEL_RESULT_TOO_LARGE"
        assert summary["raw_bytes"] == 1_940_010
        assert summary["raw_sha256"] == "7368d67c0a58a653356b2b31ea89ea0417ef8567c148b3b06b5c30854b8ec3e9"
    if benchmark:
        assert statistics.median(timings) <= 60, timings
