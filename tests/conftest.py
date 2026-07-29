"""Helpers for building throwaway project trees to scan."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def make_project(tmp_path):
    """Create a folder under a fake base dir and drop files into it.

    make_project("Foo", **{"requirements.txt": "streamlit\n", "app.py": ""})
    """
    base = tmp_path / "Git"
    base.mkdir(exist_ok=True)

    def _make(name: str, files: dict | None = None, subdir: str = "") -> Path:
        root = base / name / subdir if subdir else base / name
        root.mkdir(parents=True, exist_ok=True)
        for rel, content in (files or {}).items():
            f = root / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(
                content if isinstance(content, str) else json.dumps(content),
                encoding="utf-8")
        return root

    _make.base = base
    return _make


@pytest.fixture
def base_dir(make_project):
    return make_project.base
