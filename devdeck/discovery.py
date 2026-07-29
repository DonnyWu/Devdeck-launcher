"""Discover runnable web projects under the base dir.

Detection mirrors the /Localhost rules (same type priority + conventional ports),
limited to projects that serve on a port. Desktop (WPF/WinForms) and CLI projects
match none of the rules below and are therefore reported as skipped, with the
reason why, rather than silently dropped.

Detection is deliberately deterministic - file-existence checks and substring
matches against files the project already has (package.json, requirements.txt,
*.csproj). A folder is never guessed at: if no rule matches it is skipped with a
reason. `devdeck.json` in a project's own folder overrides everything below.
"""
from __future__ import annotations

import json
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .config import BASE_DIR, TYPES, conventional_port, type_label

# Directories that never contain a project root and are expensive to walk.
_SKIP_DIRS = {"node_modules", "bin", "obj", "__pycache__", ".venv", "venv",
              ".git", ".idea", ".vs", "dist", "build"}

# Per-project override file, read from a project's own folder.
OVERRIDE_FILE = "devdeck.json"

# Python entry points we recognise, in preference order.
_PY_ENTRIES = ("app.py", "main.py")


@dataclass
class Project:
    name: str                       # display name = top-level folder name
    root: Path                      # runnable root (may be nested under name)
    type: str                       # streamlit|gradio|fastapi|flask|nextjs|...
    conventional_port: int
    csproj: Optional[Path] = None   # for dotnet
    npm_script: Optional[str] = None  # for vite/react/nextjs
    entry: Optional[str] = None     # for fastapi/flask: app.py / main.py
    command: Optional[list[str]] = None  # devdeck.json full override ({port})

    @property
    def type_label(self) -> str:
        return type_label(self.type)


@dataclass
class SkippedFolder:
    name: str
    reason: str                     # human-readable, shown in the scan report


@dataclass
class ScanResult:
    projects: list[Project] = field(default_factory=list)
    skipped: list[SkippedFolder] = field(default_factory=list)


class OverrideError(Exception):
    """A devdeck.json exists but could not be used."""


def _read_text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


# ---- devdeck.json override ------------------------------------------------
def _load_override(top: Path) -> Optional[dict]:
    """Parse a project's devdeck.json, or None if it has none.

    Raises OverrideError for anything malformed so the scan can report it
    instead of silently falling back to auto-detection (which would look like
    the override was ignored).
    """
    f = top / OVERRIDE_FILE
    if not f.exists():
        return None
    try:
        data = json.loads(_read_text(f) or "{}")
    except json.JSONDecodeError as e:
        raise OverrideError(f"invalid JSON ({e.msg}, line {e.lineno})")
    if not isinstance(data, dict):
        raise OverrideError("expected a JSON object")

    ptype = data.get("type")
    if ptype is not None and ptype not in TYPES:
        known = ", ".join(sorted(TYPES))
        raise OverrideError(f"unknown type '{ptype}' (expected one of: {known})")

    port = data.get("port")
    if port is not None and not isinstance(port, int):
        raise OverrideError("'port' must be a number")

    command = data.get("command")
    if command is not None:
        if not isinstance(command, str) or not command.strip():
            raise OverrideError("'command' must be a non-empty string")
        if ptype is None:
            raise OverrideError("'command' requires 'type' to also be set")

    sub = data.get("root")
    if sub is not None and not isinstance(sub, str):
        raise OverrideError("'root' must be a string")
    if sub:
        root = top / sub
        if not root.is_dir():
            raise OverrideError(f"'root' folder not found: {sub}")

    return data


def _project_from_override(top: Path, data: dict) -> Project:
    """Build a Project from a validated devdeck.json. Falls back to
    auto-detection for anything the file doesn't specify."""
    root = top / data["root"] if data.get("root") else top
    ptype = data.get("type")
    csproj = npm_script = entry = None

    if ptype is None:
        # Only port/root were overridden - still detect the type normally.
        det = _detect_in_dir(root)
        if det is None:
            raise OverrideError(
                "no 'type' set and the type could not be detected")
        ptype, csproj, npm_script, entry = det
    else:
        det = _detect_in_dir(root)
        if det and det[0] == ptype:
            _, csproj, npm_script, entry = det
        else:
            # Trust the declared type; fill in what it needs.
            if ptype == "dotnet":
                found = sorted(root.glob("*.csproj"))
                csproj = found[0] if found else None
            elif ptype in ("nextjs", "vite"):
                npm_script = "dev"
            elif ptype == "react":
                npm_script = "start"
            elif ptype in ("fastapi", "flask"):
                entry = next((e for e in _PY_ENTRIES if (root / e).exists()),
                             _PY_ENTRIES[0])

    command = data.get("command")
    return Project(
        name=top.name,
        root=root,
        type=ptype,
        conventional_port=data.get("port") or conventional_port(ptype),
        csproj=csproj,
        npm_script=npm_script,
        entry=entry,
        command=shlex.split(command) if command else None,
    )


# ---- auto-detection --------------------------------------------------------
def _py_entry(d: Path) -> Optional[str]:
    for name in _PY_ENTRIES:
        if (d / name).exists():
            return name
    return None


def _detect_in_dir(d: Path):
    """Return (type, csproj, npm_script, entry) for a single directory, or None."""
    entry = _py_entry(d)
    if entry:
        text = ""
        for marker in ("requirements.txt", "pyproject.toml"):
            f = d / marker
            if f.exists():
                text += _read_text(f).lower()
        if "streamlit" in text or any(d.glob("streamlit*.log")):
            return ("streamlit", None, None, entry)
        if "gradio" in text:
            return ("gradio", None, None, entry)
        if "fastapi" in text or "uvicorn" in text:
            return ("fastapi", None, None, entry)
        if "flask" in text:
            return ("flask", None, None, entry)
        # A Python entry point with no recognised web framework -> don't guess;
        # keep scanning. If nothing else matches it is reported as skipped.

    pkg = d / "package.json"
    if pkg.exists():
        try:
            data = json.loads(_read_text(pkg) or "{}")
        except json.JSONDecodeError:
            data = {}
        scripts = data.get("scripts", {}) or {}
        deps = {**(data.get("dependencies") or {}),
                **(data.get("devDependencies") or {})}
        start = str(scripts.get("start", ""))
        # Next.js also has a "dev" script, so it has to be checked before vite.
        if "next" in deps or any(d.glob("next.config.*")):
            return ("nextjs", None, "dev" if "dev" in scripts else "start", None)
        if "react-scripts" in start:
            return ("react", None, "start", None)
        if "dev" in scripts:
            return ("vite", None, "dev", None)
        if "start" in scripts:
            # generic node server: launch via PORT env (CRA-style).
            return ("react", None, "start", None)

    for csproj in sorted(d.glob("*.csproj")):
        if "Microsoft.NET.Sdk.Web" in _read_text(csproj):
            return ("dotnet", csproj, None, None)

    if (d / "index.html").exists():
        return ("static", None, None, None)

    return None


def _skip_reason(top: Path) -> str:
    """Why a folder yielded no runnable project - shown in the scan report, so
    these read as answers rather than error codes."""
    try:
        entries = list(top.iterdir())
    except OSError:
        return "could not be read"
    if not entries:
        return "empty folder"
    # A .csproj with no web SDK means a desktop app (WPF/WinForms), which is
    # deliberately out of scope rather than a failure.
    if any(top.rglob("*.csproj")):
        return "desktop app (no web SDK)"
    if any(top.rglob("*.py")):
        return "no web entry point (CLI?)"
    if any(e.name == "package.json" for e in entries):
        return "package.json has no dev or start script"
    return "no recognised project files"


def _find_runnable_root(top: Path, max_depth: int = 2):
    """Breadth-first search so the shallowest runnable root wins."""
    queue = [(top, 0)]
    while queue:
        d, depth = queue.pop(0)
        det = _detect_in_dir(d)
        if det:
            type_, csproj, npm_script, entry = det
            return (type_, d, csproj, npm_script, entry)
        if depth < max_depth:
            try:
                for child in sorted(d.iterdir()):
                    if child.is_dir() and child.name not in _SKIP_DIRS \
                            and not child.name.startswith("."):
                        queue.append((child, depth + 1))
            except OSError:
                pass
    return None


# ---- entry points ----------------------------------------------------------
def scan(base: Path = BASE_DIR) -> ScanResult:
    """Walk the base dir once, returning both what can be launched and what
    couldn't be, with a reason. Blocking - call off the UI thread."""
    result = ScanResult()
    if not base.exists():
        return result

    for top in sorted(base.iterdir()):
        if not top.is_dir() or top.name.startswith(".") or top.name == "DevDeck":
            continue

        # 1. devdeck.json wins over any auto-detection.
        try:
            override = _load_override(top)
        except OverrideError as e:
            result.skipped.append(
                SkippedFolder(top.name, f"bad {OVERRIDE_FILE}: {e}"))
            continue
        if override is not None:
            if override.get("ignore"):
                continue  # hidden entirely, by request
            try:
                result.projects.append(_project_from_override(top, override))
            except OverrideError as e:
                result.skipped.append(
                    SkippedFolder(top.name, f"bad {OVERRIDE_FILE}: {e}"))
            continue

        # 2. auto-detect.
        found = _find_runnable_root(top)
        if not found:
            # 3. nothing matched - say why.
            result.skipped.append(SkippedFolder(top.name, _skip_reason(top)))
            continue
        type_, root, csproj, npm_script, entry = found
        result.projects.append(Project(
            name=top.name,
            root=root,
            type=type_,
            conventional_port=conventional_port(type_),
            csproj=csproj,
            npm_script=npm_script,
            entry=entry,
        ))
    return result


def discover_projects(base: Path = BASE_DIR) -> list[Project]:
    """Just the launchable projects (kept for callers that don't want reasons)."""
    return scan(base).projects
