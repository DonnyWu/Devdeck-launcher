"""Readiness rules. These assert on the argv lists that would be run - nothing
here executes pip or npm."""
from __future__ import annotations

from pathlib import Path

from devdeck.discovery import Project
from devdeck.provision import readiness


def project(root: Path, ptype: str) -> Project:
    return Project(name=root.name, root=root, type=ptype, conventional_port=1234)


def test_python_without_venv_needs_setup(tmp_path):
    (tmp_path / "app.py").write_text("")
    (tmp_path / "requirements.txt").write_text("streamlit\n")
    r = readiness(project(tmp_path, "streamlit"))
    assert not r.ready
    assert "no .venv" in r.reason
    assert r.steps[0][1:] == ["-m", "venv", ".venv"]
    assert r.steps[1][1:] == ["-m", "pip", "install", "-r", "requirements.txt"]
    # The install must use the venv it just created, not the system python.
    assert r.steps[1][0].endswith(str(Path(".venv") / "Scripts" / "python.exe"))


def test_python_with_venv_is_ready(tmp_path):
    (tmp_path / "requirements.txt").write_text("streamlit\n")
    venv_py = tmp_path / ".venv" / "Scripts" / "python.exe"
    venv_py.parent.mkdir(parents=True)
    venv_py.write_text("")
    assert readiness(project(tmp_path, "streamlit")).ready


def test_python_with_no_dependency_file_is_ready(tmp_path):
    (tmp_path / "app.py").write_text("")
    assert readiness(project(tmp_path, "gradio")).ready


def test_pyproject_only_installs_editable(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n")
    r = readiness(project(tmp_path, "fastapi"))
    assert not r.ready
    assert r.steps[1][1:] == ["-m", "pip", "install", "-e", "."]


def test_node_without_modules_needs_setup(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    r = readiness(project(tmp_path, "nextjs"))
    assert not r.ready
    assert "no node_modules" in r.reason
    assert r.steps == [["cmd", "/c", "npm", "install"]]


def test_node_uses_ci_when_a_lockfile_exists(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    (tmp_path / "package-lock.json").write_text("{}")
    assert readiness(project(tmp_path, "vite")).steps == [["cmd", "/c", "npm", "ci"]]


def test_node_with_modules_is_ready(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    (tmp_path / "node_modules").mkdir()
    assert readiness(project(tmp_path, "react")).ready


def test_dotnet_and_static_are_always_ready(tmp_path):
    # `dotnet run` restores implicitly; a static site needs nothing.
    assert readiness(project(tmp_path, "dotnet")).ready
    assert readiness(project(tmp_path, "static")).ready
