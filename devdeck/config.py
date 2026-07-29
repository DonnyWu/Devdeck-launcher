"""Configuration and well-known paths for DevDeck."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "DevDeck"


def _default_base_dir() -> Path:
    """Folder holding the projects to manage.

    Set the DEVDECK_BASE_DIR environment variable to override. Otherwise default
    to the folder that contains this DevDeck install (DevDeck lives inside the
    projects folder), so no machine-specific path is baked into the source.
    """
    override = os.environ.get("DEVDECK_BASE_DIR")
    if override:
        return Path(override)
    anchor = Path(sys.executable if getattr(sys, "frozen", False)
                  else __file__).resolve()
    # The packaged app nests a second "DevDeck" folder (dist\DevDeck\DevDeck.exe),
    # so take the OUTERMOST parent named DevDeck (the project folder).
    base = None
    for parent in anchor.parents:
        if parent.name == APP_NAME:
            base = parent.parent
    if base is not None:
        return base
    return Path.home() / "Documents" / "Git"


BASE_DIR = _default_base_dir()

@dataclass(frozen=True)
class TypeSpec:
    """Everything that varies per project type, in one place.

    port    - conventional starting port; the manager increments from here until
              it finds a free one (same idea as the /Localhost skill).
    timeout - seconds to wait for a freshly launched server to start listening
              before declaring an error. .NET/React/Next need longer (build /
              first compile).
    setup   - how its dependencies are installed: a Python venv, npm, or nothing.
    """
    label: str
    port: int
    timeout: int
    setup: str  # "python" | "node" | "none"


# Adding a project type means adding one row here plus a branch in
# ProcessManager._build_command.
TYPES = {
    "streamlit": TypeSpec("Streamlit",   8501, 60,  "python"),
    "gradio":    TypeSpec("Gradio",      7860, 90,  "python"),
    "fastapi":   TypeSpec("FastAPI",     8000, 60,  "python"),
    "flask":     TypeSpec("Flask",       5000, 60,  "python"),
    "nextjs":    TypeSpec("Next.js",     3000, 90,  "node"),
    "vite":      TypeSpec("Node / Vite", 5173, 60,  "node"),
    "react":     TypeSpec("React",       3000, 90,  "node"),
    "dotnet":    TypeSpec("ASP.NET",     5000, 120, "none"),
    "static":    TypeSpec("Static",      8000, 15,  "none"),
}

DEFAULT_PORT = 8000
DEFAULT_STARTUP_TIMEOUT = 60


def type_label(ptype: str) -> str:
    spec = TYPES.get(ptype)
    return spec.label if spec else ptype


def conventional_port(ptype: str) -> int:
    spec = TYPES.get(ptype)
    return spec.port if spec else DEFAULT_PORT


def startup_timeout(ptype: str) -> int:
    spec = TYPES.get(ptype)
    return spec.timeout if spec else DEFAULT_STARTUP_TIMEOUT


def setup_kind(ptype: str) -> str:
    spec = TYPES.get(ptype)
    return spec.setup if spec else "none"

# Resource-panel refresh interval.
REFRESH_MS = 2000


def _appdata_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


APPDATA_DIR = _appdata_dir()
STATE_FILE = APPDATA_DIR / "state.json"
# Deliberately separate from STATE_FILE, which is rewritten wholesale on every
# start/stop and would clobber this.
KNOWN_PROJECTS_FILE = APPDATA_DIR / "known_projects.json"
LOGS_DIR = APPDATA_DIR / "logs"
LOGS_DIR.mkdir(parents=True, exist_ok=True)


def log_path(project_name: str) -> Path:
    """Per-project log file (captured stdout/stderr of the launched server)."""
    safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in project_name)
    return LOGS_DIR / f"{safe}.log"
