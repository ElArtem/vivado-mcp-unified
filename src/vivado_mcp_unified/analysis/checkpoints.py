"""List and clean Vivado design checkpoints (.dcp) without Vivado.

Stale incremental DCPs are a common reason a copied/moved project fails to
rebuild: the .xpr still points at ``$PSRCDIR/utils_1/imports/.../*.dcp`` that
is missing or belongs to another design. Cleaning those refs is an offline
fix; creating a new DCP still needs a live session (``manage_checkpoints``
action ``write``).
"""

from __future__ import annotations

import re
from pathlib import Path

from .project_files import ProjectFilesError, resolve_project

_DCP_FILE_BLOCK = re.compile(
    r"[ \t]*<File Path=\"([^\"]+\.dcp)\">.*?</File>\r?\n?",
    re.IGNORECASE | re.DOTALL,
)
_FILE_DCP_PATH = re.compile(r'<File Path="([^"]+\.dcp)"', re.IGNORECASE)
_INCR_ATTR = re.compile(r'\s+IncrementalCheckpoint="[^"]*"')
_LAUNCH_INCR_ATTR = re.compile(r'\s+LaunchIncrCheckpoint="[^"]*"')
_AUTO_INCR_TRUE = re.compile(
    r'(AutoIncrementalCheckpoint=")true(")',
    re.IGNORECASE,
)


class CheckpointError(ProjectFilesError):
    """Alias so callers can catch checkpoint-specific failures."""


def _macros(project_dir: Path, name: str) -> dict[str, str]:
    root = project_dir.resolve().as_posix()
    return {
        "$PPRDIR": root,
        "$PSRCDIR": f"{root}/{name}.srcs",
        "$PRUNDIR": f"{root}/{name}.runs",
        "$PCACHEDIR": f"{root}/{name}.cache",
        "$PGENDIR": f"{root}/{name}.gen",
        "$PIPUSERFILESDIR": f"{root}/{name}.ip_user_files",
        "$PHWDIR": f"{root}/{name}.hw",
    }


def _expand(raw: str, macros: dict[str, str]) -> str:
    path = raw.replace("\\", "/")
    for macro, value in macros.items():
        path = path.replace(macro, value)
    return path


def _kind(rel_posix: str) -> str:
    lower = rel_posix.replace("\\", "/").lower()
    if "utils_1/" in lower or "/imports/" in lower:
        return "incremental"
    if ".runs/" in lower:
        return "run"
    if ".gen/" in lower or "/ip/" in lower:
        return "ip"
    return "other"


def _rel_or_abs(path: Path, project_dir: Path) -> str:
    try:
        return path.resolve().relative_to(project_dir.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def list_checkpoints(source: str) -> dict:
    """Scan a project for .dcp files and .xpr incremental references."""
    xpr, project_dir, name = resolve_project(source)
    macros = _macros(project_dir, name)
    files: list[dict] = []
    for dcp in sorted(project_dir.rglob("*.dcp")):
        if any(part.lower() == ".xil" for part in dcp.parts):
            continue
        rel = _rel_or_abs(dcp, project_dir)
        files.append({
            "path": str(dcp),
            "relative": rel,
            "size_bytes": dcp.stat().st_size,
            "kind": _kind(rel),
            "present": True,
        })

    text = xpr.read_text(encoding="utf-8", errors="replace")
    refs: list[dict] = []
    seen: set[str] = set()
    auto_incr = bool(re.search(
        r'AutoIncrementalCheckpoint="true"', text, flags=re.IGNORECASE))
    for match in _FILE_DCP_PATH.finditer(text):
        raw = match.group(1)
        if raw in seen:
            continue
        seen.add(raw)
        expanded = _expand(raw, macros)
        present = Path(expanded).is_file()
        refs.append({
            "raw": raw,
            "resolved": expanded,
            "present": present,
            "kind": "incremental",
        })
    for match in re.finditer(
            r'(?<![A-Za-z])IncrementalCheckpoint="([^"]+)"', text):
        raw = match.group(1)
        if raw in seen:
            continue
        seen.add(raw)
        expanded = _expand(raw, macros)
        refs.append({
            "raw": raw,
            "resolved": expanded,
            "present": Path(expanded).is_file(),
            "kind": "incremental",
        })

    missing = [r for r in refs if not r["present"]]
    return {
        "xpr": str(xpr),
        "directory": str(project_dir),
        "name": name,
        "auto_incremental": auto_incr,
        "files": files,
        "file_count": len(files),
        "xpr_refs": refs,
        "missing_refs": missing,
        "missing_count": len(missing),
    }


def clean_checkpoints(
    source: str,
    *,
    scope: str = "incremental",
    dry_run: bool = False,
) -> dict:
    """Delete DCP files and/or strip incremental refs from the .xpr.

    scope:
      - incremental (default): utils_1 import DCPs + IncrementalCheckpoint attrs
      - runs: .dcp under ``{name}.runs`` (and .gen IP DCPs)
      - all: every .dcp plus all .xpr/.xml incremental attributes
    """
    scope = (scope or "incremental").strip().lower()
    if scope not in {"incremental", "runs", "all"}:
        raise CheckpointError(
            "INVALID_PARAMS",
            f"Unknown scope {scope!r}. Use incremental, runs, or all.",
        )

    snapshot = list_checkpoints(source)
    xpr = Path(snapshot["xpr"])
    project_dir = Path(snapshot["directory"])

    to_delete: list[Path] = []
    for item in snapshot["files"]:
        kind = item["kind"]
        path = Path(item["path"])
        if scope == "all":
            to_delete.append(path)
        elif scope == "incremental" and kind == "incremental":
            to_delete.append(path)
        elif scope == "runs" and kind in {"run", "ip"}:
            to_delete.append(path)

    deleted: list[str] = []
    skipped: list[str] = []
    if not dry_run:
        for path in to_delete:
            try:
                path.unlink()
                deleted.append(str(path))
            except OSError as exc:
                skipped.append(f"{path}: {exc}")
    else:
        deleted = [str(p) for p in to_delete]

    xpr_changed = False
    xml_changed = 0
    if scope in {"incremental", "all"} and not dry_run:
        xpr_changed = _strip_xpr_incremental(xpr)
        xml_changed = _strip_gen_run_incremental(project_dir)

    hint = None
    if snapshot["missing_count"] and scope == "incremental":
        hint = (
            "Missing incremental DCP refs were the usual copy/move failure mode. "
            "After clean, reset_run + run_synthesis rebuilds from RTL."
        )
    elif scope == "all":
        hint = (
            "All .dcp files removed. Runs that still report Complete will fail "
            "open_run until reset_run + a fresh synth/impl."
        )

    return {
        "xpr": str(xpr),
        "scope": scope,
        "dry_run": dry_run,
        "deleted": deleted,
        "deleted_count": len(deleted),
        "skipped": skipped,
        "xpr_stripped": xpr_changed,
        "gen_run_xml_stripped": xml_changed,
        "missing_refs_before": snapshot["missing_count"],
        "hint": hint,
    }


def _strip_xpr_incremental(xpr: Path) -> bool:
    text = xpr.read_text(encoding="utf-8")
    original = text
    text = _DCP_FILE_BLOCK.sub("", text)
    text = _INCR_ATTR.sub("", text)
    text = _AUTO_INCR_TRUE.sub(r"\1false\2", text)
    if text == original:
        return False
    xpr.write_text(text, encoding="utf-8")
    return True


def _strip_gen_run_incremental(project_dir: Path) -> int:
    changed = 0
    for xml in project_dir.rglob("gen_run.xml"):
        if any(part.lower() == ".xil" for part in xml.parts):
            continue
        try:
            text = xml.read_text(encoding="utf-8")
        except OSError:
            continue
        new = _LAUNCH_INCR_ATTR.sub("", text)
        if new != text:
            xml.write_text(new, encoding="utf-8")
            changed += 1
    return changed
