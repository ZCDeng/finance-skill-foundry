"""Collaboration tools and the author seat's descriptor-relative text editor."""
from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import os
import shlex
import stat
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.skill import LocalSkillLoader
from agentscope.tool import ToolBase

from foundry.context import CallContext
from foundry.errors import FoundryError
from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.method_skills import METHOD_ENTRY_IDS, method_root

AUTHOR_TOOLS = {"read", "write", "glob", "grep", "edit", "str_replace_editor", "bash"}
COLLABORATION = {"skill", "todo_write", "create_goal", "get_goal", "update_goal",
                 "ask_user_question", "exit_plan_mode", "web_search"}
MAX_TEXT = 2 * 1024 * 1024


class AskUserQuestion(ToolBase):
    """AgentScope parks the reply until ExternalExecutionResultEvent arrives."""

    name = "ask_user_question"
    is_external_tool = True
    is_concurrency_safe = False
    is_read_only = True

    def __init__(self, contract: dict, authorize: Callable):
        super().__init__()
        self.description = contract["description"]
        self.input_schema = contract["parameters"]
        self.authorize = authorize

    async def check_permissions(self, tool_input, context):
        try:
            await asyncio.to_thread(self.authorize)
        except FoundryError as exc:
            return PermissionDecision(PermissionBehavior.DENY, str(exc))
        return PermissionDecision(PermissionBehavior.ALLOW, "User answers via the session")


async def load_skill(name: str) -> str:
    if name not in METHOD_ENTRY_IDS:
        raise FoundryError("unknown bundled finance skill")
    loader = LocalSkillLoader(str(method_root()), scan_subdir=True)
    for skill in await loader.list_skills():
        if skill.name == name and Path(skill.dir) == method_root() / name:
            return skill.markdown
    raise FoundryError(f"missing bundled skill {name}")


async def invoke(callback, *args):
    if inspect.iscoroutinefunction(callback):
        return await callback(*args)
    result = await asyncio.to_thread(callback, *args)
    return await result if inspect.isawaitable(result) else result


def _goal(goal, name, args):
    if name == "get_goal":
        return goal
    if "max_goal_rounds" in args:
        limit = args["max_goal_rounds"]
        if type(limit) is not int or not 0 < limit < 2**53:
            raise FoundryError("max_goal_rounds must be a positive safe integer")
    if "objective" in args and not args["objective"].strip():
        raise FoundryError("objective is empty")
    if name == "create_goal":
        if goal and goal["phase"] not in ("completed", "blocked"):
            raise FoundryError("an unfinished goal already exists")
        return {"goal_id": uuid.uuid4().hex, "revision": 1, "phase": "active",
                "objective": args["objective"], "max_goal_rounds": args.get("max_goal_rounds"),
                "completed_rounds": 0, "continuation_armed": False}
    if not goal or (goal["goal_id"], goal["revision"]) != (args["goal_id"], args["revision"]):
        raise FoundryError("unknown goal or stale revision")
    action = args["action"]
    if goal["phase"] in ("completed", "blocked") or (
        action == "pause" and goal["phase"] != "active"
    ) or (action == "resume" and goal["phase"] != "paused"):
        raise FoundryError("invalid goal phase transition")
    edits = {k: args[k] for k in ("objective", "max_goal_rounds") if k in args}
    if bool(edits) != (action == "edit"):
        raise FoundryError("only edit may change objective or round limit")
    if action == "blocked":
        if not args.get("blocked_reason", "").strip():
            raise FoundryError("a blocker reason is required")
        goal["blocked_reason"] = args["blocked_reason"]
    elif "blocked_reason" in args:
        raise FoundryError("blocked_reason requires blocked")
    goal.update(edits)
    goal["phase"] = {"edit": goal["phase"], "pause": "paused", "resume": "active",
                     "complete": "completed", "blocked": "blocked"}[action]
    goal["revision"] += 1
    return goal


def collaboration(context: CallContext, name: str, args: dict):
    # Keep runtime-owned state out of model-writable files. Session IDs may
    # contain characters unsuitable for paths.
    key = hashlib.sha256(context.session_id.encode()).hexdigest()
    path = context.task.root / "agent" / f"{key}.json"
    with exclusive(path.with_suffix(".lock")):
        data = json.loads(path.read_text()) if path.exists() else {}
        if name == "get_goal":
            return {"goal": data.get("goal")}
        if name == "todo_write":
            result = {"todos": args["todos"]}
        elif name == "exit_plan_mode":
            if not args["plan"].strip():
                raise FoundryError("plan is empty")
            result = {"plan": args["plan"], "exit_plan_mode": True}
        else:
            result = {"goal": _goal(data.get("goal"), name, args)}
        write_json_atomic(path, {**data, **result})
        return result


@contextmanager
def _directory(root: Path, path: Path, *, create=False):
    """Pin each ancestor, including the workspace itself. Never follow a link."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root.parent, flags)
    try:
        for component in (root.name, *path.parts):
            if create:
                try:
                    os.mkdir(component, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            before, fd = fd, os.open(component, flags, dir_fd=fd)
            os.close(before)
        yield fd
    finally:
        os.close(fd)


def _read(fd, filename):
    source = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(source, "rb") as stream:
        info = os.fstat(source)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_TEXT:
            raise FoundryError("expected a private regular text file up to 2 MiB")
        return stream.read(MAX_TEXT).decode("utf-8")


def _write(fd, filename, text, *, create_only=False):
    payload = text.encode()
    if len(payload) > MAX_TEXT:
        raise FoundryError("text exceeds 2 MiB")
    try:
        info = os.stat(filename, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        if create_only or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise FoundryError("invalid or occupied file destination")
    temp = f".{uuid.uuid4().hex}.tmp"
    out = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
    try:
        with os.fdopen(out, "wb") as stream:
            stream.write(payload)
        if create_only:
            os.link(temp, filename, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        else:
            os.replace(temp, filename, src_dir_fd=fd, dst_dir_fd=fd)
    finally:
        try:
            os.unlink(temp, dir_fd=fd)
        except FileNotFoundError:
            pass
    return {"bytes": len(payload)}


def _search_files(fd, path, name, args):
    # regex ships with tiktoken. Bound untrusted patterns even on long lines.
    import regex

    pattern = args["pattern"] if name == "glob" else args.get("include", "*")
    if Path(pattern).is_absolute() or ".." in Path(pattern).parts:
        raise FoundryError("pattern escapes workspace")
    expression = regex.compile(args["pattern"]) if name == "grep" else None
    found = []
    for folder, dirs, files, current in os.fwalk(".", dir_fd=fd, follow_symlinks=False):
        dirs[:] = [d for d in dirs if d not in (".git", ".hg", ".svn")]
        for filename in files:
            rel = Path(folder) / filename
            if not rel.match(pattern) and not (pattern.startswith("**/") and rel.match(pattern[3:])):
                continue
            info = os.stat(filename, dir_fd=current, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                continue
            if expression is None:
                found.append((info.st_mtime_ns, str(path / rel)))
            elif info.st_size <= MAX_TEXT:
                try:
                    lines = _read(current, filename).splitlines()
                except UnicodeDecodeError:
                    continue
                for number, line in enumerate(lines, 1):
                    if expression.search(line, timeout=0.05):
                        found.append(f"{path / rel}:{number}:{line[:1000]}")
                        if len(found) > 100:
                            return {"matches": found[:100], "truncated": True}
    if expression is None:
        found = [file for _, file in sorted(found, reverse=True)]
    return {"matches": found[:100], "truncated": len(found) > 100}


def author(context: CallContext, workspace: Path, name: str, args: dict):
    root = workspace.absolute()
    expected = context.task.store.var_root.parent.resolve() / "workspace" / context.task_id
    if (root.resolve(strict=True) != expected or expected != context.workspace_path
            or root.is_symlink() or root.parent.is_symlink()):
        raise FoundryError("author requires the registered task workspace")
    if args.get("sandbox_permissions") == "danger-full-access":
        raise FoundryError("workspace access cannot be escalated")

    def relative(value):
        path = Path(value)
        if ".." in path.parts or (path.is_absolute() and not path.is_relative_to(root)):
            raise FoundryError("path escapes workspace")
        return path.relative_to(root) if path.is_absolute() else path

    if name == "bash":
        # No shell, expansion, subprocess, redirections or arbitrary programs.
        wd = relative(args.get("workdir", "."))
        words = shlex.split(args["command"])
        if args.get("run_in_background") or not words or len(words) > 2:
            raise FoundryError("only foreground pwd, ls, cat and mkdir are supported")
        target = wd / relative(words[1]) if len(words) == 2 else wd
        if words == ["pwd"]:
            with _directory(root, wd):
                return str(wd)
        if words[0] in ("ls", "mkdir"):
            with _directory(root, target, create=words[0] == "mkdir") as fd:
                return sorted(os.listdir(fd)) if words[0] == "ls" else str(target)
        if words[0] != "cat" or len(words) != 2:
            raise FoundryError("only pwd, ls, cat and mkdir are supported")
        name, args = "read", {"file_path": str(target)}
    if name in ("glob", "grep"):
        path = relative(args.get("path", "."))
        with _directory(root, path) as fd:
            return _search_files(fd, path, name, args)
    path = relative(args.get("file_path") or args["path"])
    op = args["command"] if name == "str_replace_editor" else name
    with _directory(root, path.parent, create=op in ("create", "write")) as fd:
        if op in ("write", "create"):
            return _write(fd, path.name, args["content" if op == "write" else "file_text"],
                          create_only=op == "create")
        text = _read(fd, path.name)
        if op in ("read", "view"):
            start = args.get("offset", 1)
            end = start + args.get("limit", 2000) - 1
            if "view_range" in args:
                start, end = args["view_range"]
            if start < 1 or (end != -1 and end < start):
                raise FoundryError("invalid line range")
            lines = text.splitlines()[start - 1:None if end == -1 else end]
            return "\n".join(f"{i}\t{line}" for i, line in enumerate(lines, start))
        if op == "insert":
            lines = text.splitlines(keepends=True)
            index = args["insert_line"]
            if not 0 <= index <= len(lines):
                raise FoundryError("invalid insert line")
            lines.insert(index, args["new_str"].rstrip("\n") + "\n")
            text = "".join(lines)
        else:
            old, new = ((args["old_string"], args["new_string"]) if op == "edit"
                        else (args["old_str"], args.get("new_str", "")))
            if not old or old not in text or (not args.get("replace_all") and text.count(old) != 1):
                raise FoundryError("old text must match uniquely unless replace_all is set")
            text = text.replace(old, new)
        return _write(fd, path.name, text)
