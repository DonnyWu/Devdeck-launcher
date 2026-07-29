"""Interpreter resolution and dependency provisioning.

DevDeck drives toolchains that already exist on the machine - it never installs
Python, Node or the .NET SDK. What it *can* do is run the standard dependency
install for a project it already understands: create a .venv and pip install a
requirements.txt, or npm install a package.json. That is the difference between
"needs setup" and "ready" on a project card.
"""
from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .config import log_path, setup_kind

# Keep the child out of our console group (same reasoning as manager.py).
CREATE_NEW_PROCESS_GROUP = 0x00000200


class SetupError(Exception):
    """Raised when a dependency install step fails."""


def system_python() -> str:
    """A python.exe on PATH. Never sys.executable - that is DevDeck.exe once
    frozen, which cannot create a venv for another project."""
    return shutil.which("python") or shutil.which("py") or "python"


def venv_python(root: Path) -> Optional[str]:
    """The project's own venv interpreter, if it has one."""
    p = root / ".venv" / "Scripts" / "python.exe"
    return str(p) if p.exists() else None


def python_for(root: Path) -> str:
    """Prefer the project's own venv interpreter, else a system python."""
    return venv_python(root) or system_python()


@dataclass
class Readiness:
    ready: bool
    reason: str = ""                        # "" when ready
    steps: list[list[str]] = field(default_factory=list)  # argv lists, in order


def readiness(project) -> Readiness:
    """Can this project be launched as-is, and if not, what would fix it?

    Deliberately shallow: the presence of .venv / node_modules is taken as
    proof enough. Verifying individual packages would be slow, and a false
    "needs setup" on a working project is worse than the status quo.
    """
    root = project.root
    kind = setup_kind(project.type)

    if kind == "python":
        req = root / "requirements.txt"
        pyproject = root / "pyproject.toml"
        if not req.exists() and not pyproject.exists():
            return Readiness(True)
        venv_py = venv_python(root)
        if venv_py:
            return Readiness(True)
        steps = [[system_python(), "-m", "venv", ".venv"]]
        target = str(root / ".venv" / "Scripts" / "python.exe")
        if req.exists():
            steps.append([target, "-m", "pip", "install", "-r", "requirements.txt"])
            reason = "no .venv - requirements.txt not installed"
        else:
            steps.append([target, "-m", "pip", "install", "-e", "."])
            reason = "no .venv - pyproject.toml not installed"
        return Readiness(False, reason, steps)

    if kind == "node":
        if not (root / "package.json").exists():
            return Readiness(True)
        if (root / "node_modules").is_dir():
            return Readiness(True)
        # npm ci is faster and reproducible, but requires a lockfile.
        cmd = "ci" if (root / "package-lock.json").exists() else "install"
        return Readiness(False, "no node_modules - dependencies not installed",
                         [["cmd", "/c", "npm", cmd]])

    # dotnet restores implicitly on `dotnet run`; static needs nothing.
    return Readiness(True)


def run_setup(project, on_line: Optional[Callable[[str], None]] = None) -> None:
    """Run the readiness steps in order. Blocking - call off the UI thread.

    Output is appended to the project's normal log so setup and launch failures
    end up in the same place the Log button already opens.
    """
    plan = readiness(project)
    if plan.ready:
        return

    log_file = log_path(project.name)
    with open(log_file, "a", encoding="utf-8", errors="ignore") as log_f:
        for step in plan.steps:
            header = f"\n$ {' '.join(step)}\n(cwd: {project.root})\n"
            log_f.write(header)
            log_f.flush()
            if on_line:
                on_line(" ".join(step))
            try:
                proc = subprocess.Popen(
                    step, cwd=str(project.root),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL, text=True,
                    encoding="utf-8", errors="ignore",
                    creationflags=CREATE_NEW_PROCESS_GROUP,
                )
            except OSError as e:
                raise SetupError(f"Could not run {step[0]}: {e}")

            assert proc.stdout is not None
            for line in proc.stdout:
                log_f.write(line)
                # Flush as we go: a pip install can run for minutes and the Log
                # button should show progress while it does.
                log_f.flush()
                if on_line:
                    on_line(line.rstrip())
            code = proc.wait()
            if code != 0:
                raise SetupError(
                    f"`{' '.join(step)}` failed (exit code {code}).\n\n"
                    f"{_tail(log_file)}")


def _tail(path: str | Path, n: int = 40) -> str:
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return ""
    return "\n".join(lines[-n:]).strip()
