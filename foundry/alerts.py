"""Thresholds follow a signed indicator and its organization across version changes."""
from __future__ import annotations

import uuid

from foundry.certified import figures
from foundry.errors import FoundryError
from foundry.finance_basis import numeric
from foundry.notifications import change, notify, settings
from foundry.task import now_iso


def create(user, spec):
    user.require("manager")
    rows = figures(user.var, spec["period"], spec.get("version"), organizations=getattr(user, "organizations", ()))
    found = next((f for f in rows if f["source_id"] == spec["source_id"] and f["kind"] == "card"), None)
    if not found or spec.get("operator") not in ("lt", "gt"):
        raise FoundryError("请为已认可的看板指标选择低于或高于")
    rule = dict(id=uuid.uuid4().hex, metric=found["metric"], organization=found["organization"], unit=found["unit"],
                threshold=str(numeric(spec["threshold"])), operator=spec["operator"], owner=user.id, created_at=now_iso())
    with change(user.var) as state:
        state["alerts"].append(rule)
    return rule


def evaluate(var, window):
    rules = settings(var)["alerts"]
    if not rules:
        return
    rows = figures(var, window["period"], window["version"])
    for rule in rules:
        for figure in rows:
            if figure["kind"] != "card" or any(rule[k] != figure[k] for k in ("metric", "organization", "unit")):
                continue
            value, threshold = numeric(figure["value"]), numeric(rule["threshold"])
            if (value < threshold if rule["operator"] == "lt" else value > threshold):
                notify(var, "alert", rule["id"] + figure["source_id"], period=window["period"],
                       figure=figure, owner=rule["owner"])
