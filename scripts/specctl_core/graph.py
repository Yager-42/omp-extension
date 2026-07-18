from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Sequence


class GraphError(RuntimeError):
    pass


SUPPORTED_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".yaml", ".yml"}
EXCLUDED_PARTS = {
    ".codegraph",
    ".git",
    ".project",
    ".venv",
    ".worktrees",
    "docs",
    "node_modules",
    ".next",
    "dist",
    "build",
    "package-cache",
    "__pycache__",
}


Runner = Callable[..., subprocess.CompletedProcess[str]]


def _command(executable: str, *arguments: str) -> list[str]:
    if os.name == "nt" and executable.lower().endswith((".cmd", ".bat")):
        return ["cmd", "/d", "/s", "/c", executable, *arguments]
    return [executable, *arguments]


def _run(
    runner: Runner,
    command: Sequence[str],
    root: Path,
    *,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    try:
        result = runner(
            list(command),
            cwd=root,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        raise GraphError(f"CodeGraph command failed to start: {exc}") from exc
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "unknown failure").strip()
        raise GraphError(f"CodeGraph command failed: {detail}")
    return result


def _worktree_files(root: Path) -> set[str]:
    discovered: list[Path] = []
    try:
        git_result = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=root,
            capture_output=True,
            check=False,
        )
    except OSError:
        git_result = None
    if git_result is not None and git_result.returncode == 0:
        discovered = [
            root / value.decode("utf-8", errors="surrogateescape")
            for value in git_result.stdout.split(b"\0")
            if value
        ]
    else:
        discovered = [path for path in root.rglob("*") if path.is_file()]
    result: set[str] = set()
    for path in discovered:
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        if any(part in EXCLUDED_PARTS for part in relative.parts):
            continue
        if path.suffix.lower() in SUPPORTED_SUFFIXES:
            result.add(relative.as_posix())
    return result


def _indexed_files(
    root: Path,
    executable: str,
    runner: Runner,
) -> set[str]:
    command = _command(
        executable,
        "files",
        "-p",
        ".",
        "--format",
        "flat",
        "--no-metadata",
        "--json",
    )
    result = _run(runner, command, root)
    try:
        payload = json.loads(result.stdout or "[]")
    except json.JSONDecodeError as exc:
        raise GraphError("CodeGraph files returned invalid JSON") from exc
    return {str(item["path"]).replace("\\", "/") for item in payload if item.get("path")}


def ensure_graph(
    root: Path,
    *,
    which: Callable[[str], str | None] = shutil.which,
    runner: Runner = subprocess.run,
) -> set[str]:
    root = root.resolve()
    executable = which("codegraph")
    if not executable:
        raise GraphError("CodeGraph is unavailable; code discovery is stopped")
    _run(runner, _command(executable, "status", "."), root)
    _run(runner, _command(executable, "sync", "."), root)
    expected = _worktree_files(root)
    indexed = _indexed_files(root, executable, runner)
    if indexed != expected:
        _run(runner, _command(executable, "index", "."), root)
        indexed = _indexed_files(root, executable, runner)
        if indexed != expected:
            missing = sorted(expected - indexed)
            stale = sorted(indexed - expected)
            detail = f"missing={missing[:5]}, stale={stale[:5]}"
            raise GraphError(f"CodeGraph file set still differs from the worktree after rebuild: {detail}")
    return indexed


def graph_query(
    root: Path,
    operation: str,
    arguments: list[str],
    *,
    which: Callable[[str], str | None] = shutil.which,
    runner: Runner = subprocess.run,
) -> str:
    ensure_graph(root, which=which, runner=runner)
    executable = which("codegraph")
    if not executable:
        raise GraphError("CodeGraph is unavailable; code discovery is stopped")
    if operation not in {"explore", "node", "impact", "affected"}:
        raise GraphError(f"unsupported CodeGraph operation: {operation}")
    command = _command(executable, operation, "-p", ".", *arguments)
    return _run(runner, command, root).stdout
