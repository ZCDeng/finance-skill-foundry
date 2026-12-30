"""A title edit cannot replace a source or widen a session's snapshot ceiling."""

import json

from foundry.analysis import AnalysisStore
from foundry.cli import main
from foundry.task import TaskStore


def test_display_title_cli_keeps_source_run_and_history(tmp_path, capsys):
    var = tmp_path / "var"
    task = TaskStore(var).create(title="title metadata")
    store = AnalysisStore(task)
    source = tmp_path / "notes.json"
    source.write_text('[{"amount":"70"}]')
    dataset = store.add_dataset(source, name="notes")
    run = store.run_analysis(store.save_analysis({
        "question": "amount", "sql": "SELECT amount FROM notes",
        "bindings": {"notes": dataset["id"]},
    })["id"])
    before = {p: p.read_bytes() for p in store.root.rglob("*") if p.is_file()}
    args = ["--var", str(var), "--task", task.id]
    for name in ["meeting-notes", "meeting-notes-final"]:
        assert main([*args, "dataset-display-rename", "--dataset", dataset["id"], "--name", name]) == 0
        result = json.loads(capsys.readouterr().out)
        assert result["display_name"] == name
        for key in ("name", "source_name", "source_hash", "data_hash", "id"):
            assert result[key] == dataset[key]
    assert all(p.read_bytes() == data for p, data in before.items() if p.name != "sequence.json")
    records = store._list("dataset_display_names")
    assert len(records) == 2 and records[1]["parent_id"] == records[0]["id"]
    state = store.state()
    assert not state["superseded_datasets"]
    assert state["datasets"][0]["display_name"] == "meeting-notes-final"
    assert state["runs"][0]["input_hashes"] == run["input_hashes"]


def test_display_title_cannot_escape_session_or_accept_empty_name(tmp_path, capsys):
    var = tmp_path / "var"
    task = TaskStore(var).create(title="scope")
    store = AnalysisStore(task)
    source = tmp_path / "notes.txt"
    source.write_text("meeting")
    visible = store.add_dataset(source, name="notes")
    task.record_session("reader", role="analysis")
    source.write_text("secret")
    hidden = store.add_dataset(source, name="hidden")
    args = ["--var", str(var), "--session", "reader", "dataset-display-rename"]
    for dataset, name in [(hidden, "attempt"), (visible, " "), (visible, "x" * 201)]:
        assert main([*args, "--dataset", dataset["id"], "--name", name]) == 3
        capsys.readouterr()
    assert store._list("dataset_display_names") == []
    assert main([*args, "--dataset", visible["id"], "--name", "meeting-notes"]) == 0
    assert json.loads(capsys.readouterr().out)["display_name"] == "meeting-notes"


def test_snapshot_list_resolves_all_current_titles_with_one_scoped_read(tmp_path, monkeypatch):
    store = AnalysisStore(TaskStore(tmp_path / "var").create(title="多表名称"))
    source = tmp_path / "input.csv"
    for i in range(3):
        source.write_text(f"amount\n{i}\n")
        dataset = store.add_dataset(source, name=f"来源{i}")
        store.rename_dataset_display(dataset["id"], f"显示{i}")
    original = AnalysisStore._list
    reads = []

    def read(self, kind, *args, **kwargs):
        if kind == "dataset_display_names":
            reads.append(kind)
        return original(self, kind, *args, **kwargs)

    monkeypatch.setattr(AnalysisStore, "_list", read)
    assert [row["display_name"] for row in store.state()["datasets"]] == ["显示0", "显示1", "显示2"]
    assert len(reads) == 1
    store.rename_dataset_display(dataset["id"], "最后修改")
    assert store.state()["datasets"][-1]["display_name"] == "最后修改"
