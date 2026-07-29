"""devdeck.json - the escape hatch for anything the rules get wrong."""
from __future__ import annotations

import json

from devdeck.discovery import scan


def one(base):
    result = scan(base)
    assert len(result.projects) == 1, result
    return result.projects[0]


def test_override_beats_detection(make_project, base_dir):
    """This folder detects as streamlit; the override says fastapi."""
    make_project("Odd", {
        "app.py": "",
        "requirements.txt": "streamlit\n",
        "devdeck.json": {"type": "fastapi"},
    })
    p = one(base_dir)
    assert p.type == "fastapi"
    assert p.conventional_port == 8000


def test_port_override_alone_keeps_detected_type(make_project, base_dir):
    make_project("Sdr", {
        "app.py": "", "requirements.txt": "streamlit\n",
        "devdeck.json": {"port": 8600},
    })
    p = one(base_dir)
    assert p.type == "streamlit"
    assert p.conventional_port == 8600


def test_root_override(make_project, base_dir):
    make_project("Mono", {"devdeck.json": {"root": "backend", "type": "flask"}})
    make_project("Mono", {"app.py": ""}, subdir="backend")
    p = one(base_dir)
    assert p.root.name == "backend"
    assert p.type == "flask"


def test_command_override_substitutes_port(make_project, base_dir):
    from devdeck.manager import ProcessManager
    make_project("Custom", {
        "main.py": "",
        "devdeck.json": {"type": "fastapi",
                         "command": "python -m uvicorn server:api --port {port}"},
    })
    p = one(base_dir)
    assert p.command == ["python", "-m", "uvicorn", "server:api", "--port", "{port}"]
    cmd, _env, _cwd = ProcessManager()._build_command(p, 8123)
    assert cmd == ["python", "-m", "uvicorn", "server:api", "--port", "8123"]


def test_ignore_hides_the_folder_entirely(make_project, base_dir):
    make_project("Hidden", {"index.html": "", "devdeck.json": {"ignore": True}})
    result = scan(base_dir)
    assert not result.projects
    assert not result.skipped, "an ignored folder should not appear in the report"


# ---- bad input is reported, never silently ignored ------------------------
def test_malformed_json_is_reported(make_project, base_dir):
    make_project("Bad", {"index.html": "", "devdeck.json": "{ nope"})
    result = scan(base_dir)
    assert not result.projects
    assert "bad devdeck.json" in result.skipped[0].reason


def test_unknown_type_is_reported(make_project, base_dir):
    make_project("Bad", {"index.html": "", "devdeck.json": {"type": "cobol"}})
    reason = scan(base_dir).skipped[0].reason
    assert "unknown type 'cobol'" in reason


def test_command_without_type_is_reported(make_project, base_dir):
    make_project("Bad", {"index.html": "", "devdeck.json": {"command": "run me"}})
    assert "requires 'type'" in scan(base_dir).skipped[0].reason


def test_missing_root_folder_is_reported(make_project, base_dir):
    make_project("Bad", {"index.html": "", "devdeck.json": {"root": "nope"}})
    assert "'root' folder not found" in scan(base_dir).skipped[0].reason


def test_undetectable_without_type_is_reported(make_project, base_dir):
    make_project("Bad", {"notes.txt": "x", "devdeck.json": {"port": 9000}})
    assert "could not be detected" in scan(base_dir).skipped[0].reason
