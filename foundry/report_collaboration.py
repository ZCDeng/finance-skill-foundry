"""Working chapters are mutable. Revisions and the manager's publication are immutable."""
from __future__ import annotations

from contextlib import contextmanager
import secrets
import time
import uuid

from foundry.analysis import AnalysisStore, _assert_id
from foundry.analysis_visibility import PrivateAnalysis
from foundry.errors import FoundryError, WindowBusy
from foundry.fsutil import write_json_atomic
from foundry.period_result import read_json
from foundry.locking import exclusive
from foundry.report_documents import (
    migrate_report_document, report_document_markdown, validate_report_document,
)
from foundry.report_projection import _draft_document, _node_text, _strip_generated_appendix_suffix, _trusted_appendix
from foundry.task import now_iso

LEASE_SECONDS = 60


def _path(store, folder, draft_id):
    return store._inside(store.root / folder / (_assert_id(draft_id) + ".json"))


def publication(store: AnalysisStore, draft: dict) -> dict | None:
    path = _path(store, "report_publications", draft["id"])
    db = store.task.store.db
    if db and db.get(store.task.id, "report_publications", draft["id"]) is None:
        return None
    if not db and not path.is_file():
        return None
    record = store._read(path)
    if record["draft_id"] != draft["id"] or record["content_hash"] != draft["content_hash"]:
        raise FoundryError("签发记录与修订不一致。")
    return record


def publications(task) -> list[dict]:
    store = AnalysisStore(task)
    folder = store._inside(store.root / "report_publications")
    rows = []
    for path in store._paths(folder):
        try:
            draft = store.get_draft(path.stem)
        except PrivateAnalysis:
            continue
        rows.append(publication(store, draft))
    return sorted(rows, key=lambda r: r["seq"], reverse=True)


def projection_identity(store, draft):
    signed = publication(store, draft)
    if signed:
        return {**draft, "archive_status": draft["publication_status"], "publication_status": "published",
                "review_status": "accepted", "published_by": signed["published_by"], "published_at": signed["published_at"]}
    return {**draft, "signature_required": True}


def assert_current(store, draft_id):
    """Called under the same task lock as the immutable write at commit time."""
    # Use the same private-thread filtering as the revision picker.
    for draft in store._list("drafts"):
        if draft.get("parent_id") == draft_id:
            raise WindowBusy("此修订已有新版，请切换到最新修订。")


def _sections(document):
    sections = []
    for block in document["content"]:
        if not sections or block["type"] == "heading":
            title = _node_text(block).strip() if block["type"] == "heading" else "正文"
            sections.append({"id": block["block_id"], "title": title or "未命名章节", "content": []})
        sections[-1]["content"].append(block)
    return sections


def _document(draft):
    doc = _draft_document(draft)
    appendix = draft.get("evidence_appendix") or ""
    if _trusted_appendix(draft, appendix):
        doc = _strip_generated_appendix_suffix(doc, appendix)
    return migrate_report_document(doc)


def _matching(draft, digest):
    if not digest or draft["content_hash"] != digest:
        raise WindowBusy("修订内容已变化，请刷新后重试。")


class WorkingCopy:
    def __init__(self, store: AnalysisStore, draft_id: str, owner: str):
        self.store = store
        self.draft = store.get_draft(draft_id)
        self.owner = owner
        self.document = _document(self.draft)
        self.sections = {s["id"]: s for s in _sections(self.document)}
        self.path = _path(store, "report_work", draft_id)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)

    @contextmanager
    def _state(self, digest=None, *, write=True):
        if write:
            _matching(self.draft, digest)
        db = self.store.task.store.db
        task, key = self.store.task.id, self.draft["id"]
        with db.lock(f"{task}/report_work/{key}") if db else exclusive(self.path.with_suffix(".lock"), timeout=10):
            default = {"content_hash": self.draft["content_hash"], "changes": {},
                       "leases": {}, "comments": [], "reviews": []}
            state = db.get(task, "report_work", key, default) if db else read_json(self.path, default)
            _matching(self.draft, state["content_hash"])
            state["leases"] = {k: v for k, v in state["leases"].items() if v["expires"] > time.time()}
            yield state
            if write and db:
                db.put(task, "report_work", key, state)
            elif write:
                write_json_atomic(self.path, state)

    def view(self):
        with self._state(write=False) as state:
            result = []
            for key, section in self.sections.items():
                change = state["changes"].get(key, {})
                lease = state["leases"].get(key, {})
                result.append({**section, "content": change.get("content", section["content"]),
                               "edited_by": change.get("actor"), "version": change.get("version", 0),
                               "owner": lease.get("owner"), "expires": lease.get("expires")})
            return {"draft_id": self.draft["id"], "content_hash": self.draft["content_hash"],
                    "sections": result, "comments": state["comments"], "reviews": state["reviews"],
                    "successor_id": state.get("successor_id"),
                    "publication": publication(self.store, self.draft)}

    def _section(self, key):
        if not isinstance(key, str) or key not in self.sections:
            raise FoundryError("请选择该修订中的章节。")
        return self.sections[key]

    def _open(self, state):
        if state.get("successor_id"):
            raise WindowBusy("此修订已有新版，请切换到最新修订。")
        assert_current(self.store, self.draft["id"])

    def _ready(self, state, *, merging=False):
        # A saved checkpoint does not mean the browser has flushed its last keystrokes.
        # Check under the same working-copy lock as lease grants and chapter saves.
        self._open(state)
        if state["leases"]:
            raise WindowBusy("仍有章节正在编辑，请等待编辑者保存并退出章节。")
        if state["changes"] and not merging:
            raise WindowBusy("还有已保存的章节修改，请先生成修订版再复核或签发。")

    def _held(self, state, key, token):
        lease = state["leases"].get(key)
        if not lease or lease["owner"] != self.owner or not token or lease["token"] != token:
            raise WindowBusy("章节租约失效或已被他人领取，请重新进入编辑。")
        return lease

    def lease(self, key, digest, token=None, *, release=False):
        section = self._section(key)
        with self._state(digest) as state:
            if release:
                self._held(state, key, token)
                del state["leases"][key]
                return {"released": True}
            self._open(state)
            if token or key in state["leases"]:
                current = self._held(state, key, token)
            else:
                current = {"owner": self.owner, "token": secrets.token_urlsafe(32)}
            current["expires"] = time.time() + LEASE_SECONDS
            state["leases"][key] = current
            change = state["changes"].get(key, {})
            return {**current, "version": change.get("version", 0), "content": change.get("content", section["content"])}

    def save(self, key, digest, token, version, content):
        section = self._section(key)
        with self._state(digest) as state:
            self._open(state)
            self._held(state, key, token)
            old = state["changes"].get(key, {})
            if version != old.get("version", 0):
                raise WindowBusy("此章节已有新的工作稿，请重新进入编辑。")
            if not isinstance(content, list) or not content:
                raise FoundryError("章节不能为空。")
            blocks = []
            allowed = {n["block_id"] for n in old.get("content", section["content"])}
            for i, block in enumerate(content):
                if not isinstance(block, dict):
                    raise FoundryError("章节内容无效。")
                identity = block.get("block_id")
                if identity is not None and (not isinstance(identity, str) or identity not in allowed):
                    raise FoundryError("不能移动其他章节的内容块。")
                if i == 0:
                    identity = key
                blocks.append({**block, "block_id": identity or uuid.uuid4().hex})
            clean = validate_report_document({**self.document, "content": blocks},
                                             registered_source_ids=self.store._registered_report_source_ids())
            change = {"actor": self.owner, "content": clean["content"], "version": version + 1}
            state["changes"][key] = change
            self._merge(state)  # Enforce limits and identity uniqueness across the entire document.
            return change

    def _merge(self, state):
        blocks = [block for key, section in self.sections.items()
                  for block in state["changes"].get(key, section)["content"]]
        return validate_report_document({**self.document, "content": blocks})

    def revise(self, digest, parent_id, actor):
        if parent_id != self.draft["id"]:
            raise WindowBusy("上一版与当前修订不一致。")
        with self._state(digest) as state:
            self._ready(state, merging=True)
            if not state["changes"]:
                raise FoundryError("尚无已保存的章节修改。")
            document = self._merge(state)
            spec = {"parent_id": parent_id, "document": document}
            # Fact substitution and evidence appendices stay in the finance service.
            if "{{fact:" in report_document_markdown(document) or self.draft.get("evidence_appendix"):
                from foundry.finance_service import FinanceStore
                saved = FinanceStore(self.store.task, actor=actor).save_explanation_draft(spec)
            else:
                saved = self.store.save_draft(spec)
            state["successor_id"] = saved["id"]
            return saved

    def comment(self, digest, text, section_id=None):
        if section_id is not None:
            self._section(section_id)
        with self._state(digest) as state:
            value = {"id": uuid.uuid4().hex, "author": self.owner, "text": text,
                     "section_id": section_id, "at": now_iso(), "content_hash": digest}
            state["comments"].append(value)
            return value

    def review(self, digest, accepted):
        with self._state(digest) as state:
            if accepted:
                self._ready(state)
            else:
                self._open(state)
            if publication(self.store, self.draft):
                raise WindowBusy("此修订已签发。")
            item = {"reviewed_by": self.owner, "reviewed_at": now_iso(),
                    "accepted": accepted, "content_hash": digest}
            state["reviews"].append(item)
            return item

    def publish(self, digest):
        with self._state(digest) as state, exclusive(self.store.task.lock_path, timeout=10):
            self._ready(state)
            # The editor may have been open across a period change. Read the saved
            # revision under the task lock, with the publishing principal's access.
            draft = self.store.get_draft(self.draft["id"])
            _matching(draft, digest)
            if publication(self.store, draft):
                raise WindowBusy("此修订已签发。")
            review = state["reviews"][-1] if state["reviews"] else {}
            if not review.get("accepted") or review["content_hash"] != digest:
                raise FoundryError("请先复核并通过此修订。")
            from foundry.report_evidence import check_publication
            check_publication(self.store, draft)
            record = {k: draft[k] for k in ("id", "task_id", "title", "claims", "fact_ids", "run_ids", "content_hash")}
            now = now_iso()
            record.update(draft_id=draft["id"], created_at=now, published_at=now, published_by=self.owner,
                          reviewed_by=review["reviewed_by"], reviewed_at=review["reviewed_at"])
            return self.store._write_locked(_path(self.store, "report_publications", draft["id"]), record)
