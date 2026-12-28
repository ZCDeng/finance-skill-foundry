"""Method evidence must come from bundled bytes and a completed read in the same session."""
import asyncio
from copy import deepcopy
import json

import pytest

from foundry.method_skills import bundled_skill_manifest, read_method_resource
from tools import verify_method_skill_session as verifier
from tools import verify_method_skill_session_agent as observer


def test_sdk_catalog_and_explicit_bodies_bind_to_bundled_manifest():
    manifest = bundled_skill_manifest()
    paths = asyncio.run(observer.catalog())
    assert set(manifest["ids"]) <= set(paths)

    class FixtureTools:
        async def call(self, tool, **args):
            if tool == "skill":
                return (paths[args["name"]] / "SKILL.md").read_text().split("---", 2)[2].strip()
            assert tool == "method-resource"
            return read_method_resource(args["skill"], args["resource"])

    loads = asyncio.run(observer.AnalysisTools.explicit_loads(FixtureTools(), manifest["ids"]))
    verifier.verify_loaded_resources({"explicit_loads": loads}, manifest)
    altered = deepcopy(loads)
    altered[0]["resources"][0]["content"] += "modified"
    with pytest.raises(AssertionError, match="canonical bytes"):
        verifier.verify_loaded_resources({"explicit_loads": altered}, manifest)


def test_method_session_uses_dispatch_order_and_preserves_frozen_order():
    case = {"id": "G1", "expected_skill": ["variance-analysis"]}
    skill = {"name": "skill", "arguments": {"name": "variance-analysis"}, "isError": False}
    calc = {"name": "analysis-run", "isError": False}
    historical = {"calls": [skill, calc]}
    assert verifier.verify_skill_order(historical, case) == {"variance-analysis"}
    read = {**skill, "session_id": "s1", "phase": "end"}
    start = {**calc, "session_id": "s1", "phase": "start"}
    for events in ([start, read], [{**read, "session_id": "other"}, start], [{**read, "is_error": True}, start]):
        with pytest.raises(AssertionError, match="before calculation"):
            verifier.verify_skill_order({**historical, "session_id": "s1", "tool_events": events}, case)
    with pytest.raises(AssertionError, match="no calculation"):
        verifier.verify_skill_order({"calls": [skill]}, case)


def test_offline_resume_never_launches_model_or_writes_into_source(tmp_path, monkeypatch):
    source = tmp_path / "source"
    (source / "var").mkdir(parents=True)
    (source / "var/data").write_text("unchanged")
    (source / "session.json").write_text(json.dumps({"status": "completed", "model": {"provider": "archived"},
                                                   "cases": [], "explicit_loads": []}))

    def copied_cli(foundry, var, *args, **kwargs):
        assert not var.is_relative_to(source)
        (var / "data").write_text("copy only")
        return bundled_skill_manifest()

    monkeypatch.setattr(verifier.finance, "_call", copied_cli)
    monkeypatch.setattr(verifier.finance, "run_observer", lambda *_: pytest.fail("unexpected model run"))
    monkeypatch.setattr(verifier.finance, "read_model_config", lambda *_: pytest.fail("unexpected credential read"))
    monkeypatch.setattr("sys.argv", ["verify", "--resume-observation", str(source), "--output", str(tmp_path / "out")])
    assert verifier.main() == 1  # An incomplete archive is not accepted.
    assert (source / "var/data").read_text() == "unchanged"
    assert (tmp_path / "out/source-session.json").read_bytes() == (source / "session.json").read_bytes()
