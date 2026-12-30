from argparse import Namespace
import json

from fastapi import APIRouter, Depends, HTTPException

from foundry import analysis_cli
from foundry.web.deps import Principal, principal
from .files import resolve_file
from .tasks import active

router = APIRouter()
COMMANDS = {
    "analysisState": "analysis-state", "analysisReadDataset": "dataset-read",
    "analysisSave": "analysis-save", "analysisRun": "analysis-run", "analysisDraft": "analysis-draft",
    "analysisMethodSave": "analysis-method-save", "analysisMethodApply": "analysis-method-apply",
}


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False)


def args_for(user, task_id, command, **kwargs):
    return Namespace(var=user.var, task=task_id, session=None, actor=user.actor, cmd=command, **kwargs)


def call(user, method, task_id, value=None, extra=None, parameters=None):
    active(user, task_id, write=method not in {"analysisState", "analysisReadDataset"})
    if method in ("analysisSave", "analysisDraft"):
        if not isinstance(value, dict):
            raise HTTPException(422, "缺少分析定义")
        if method == "analysisDraft" and (value.get("review_status", "unreviewed") != "unreviewed"
                                          or value.get("publication_status", "draft") == "published"):
            user.require("manager")
    return analysis_cli.execute(args_for(
        user, task_id, COMMANDS[method], spec=encode(value), dataset=value,
        analysis=value, method=value, bindings=encode(extra), name=extra, question=None,
        parameters=encode(parameters if parameters is not None else []),
    ))


def add(user, task_id, paths):
    task = active(user, task_id, write=True)
    if not isinstance(paths, list) or not paths:
        raise HTTPException(422, "请选择文件")
    sources = [resolve_file(user, handle) for handle in paths]
    results = []
    for source in sources:
        receipt = analysis_cli.execute(args_for(user, task_id, "dataset-add", path=str(source),
                                                name=source.name, meta="{}"))
        if not receipt.get("duplicate_of"):
            from foundry.data_issues import import_workbook
            import_workbook(task, source, actor=user.actor)
        results.append(receipt)
    return results


@router.get("/tasks/{task_id}/analysis-state")
def state(task_id: str, user: Principal = Depends(principal)):
    return call(user, "analysisState", task_id)


@router.post("/tasks/{task_id}/datasets")
def upload_dataset(task_id: str, paths: list[str], user: Principal = Depends(principal)):
    return add(user, task_id, paths)


@router.post("/tasks/{task_id}/analyses")
def save(task_id: str, spec: dict, user: Principal = Depends(principal)):
    return call(user, "analysisSave", task_id, spec)


@router.post("/tasks/{task_id}/analyses/{analysis_id}/run")
def run(task_id: str, analysis_id: str, user: Principal = Depends(principal)):
    return call(user, "analysisRun", task_id, analysis_id)
