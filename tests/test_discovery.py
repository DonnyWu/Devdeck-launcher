"""Detection rules. These are what decide whether a project shows up at all,
and they were silently wrong for Next.js before this suite existed."""
from __future__ import annotations

from devdeck.discovery import scan


def one(base):
    result = scan(base)
    assert len(result.projects) == 1, result
    return result.projects[0]


def skipped(base, name):
    result = scan(base)
    assert not result.projects, result.projects
    hits = [s for s in result.skipped if s.name == name]
    assert hits, result.skipped
    return hits[0].reason


# ---- node ----------------------------------------------------------------
def test_nextjs_beats_vite(make_project, base_dir):
    """Next.js also has a `dev` script, so it must be checked first - this is
    the misclassification that prompted the Scan work."""
    make_project("job-heatmap", {
        "package.json": {"scripts": {"dev": "next dev"},
                         "dependencies": {"next": "16.2.12"}},
    })
    p = one(base_dir)
    assert p.type == "nextjs"
    assert p.conventional_port == 3000


def test_nextjs_detected_from_config_file(make_project, base_dir):
    make_project("Site", {
        "package.json": {"scripts": {"dev": "next dev"}},
        "next.config.ts": "export default {}",
    })
    assert one(base_dir).type == "nextjs"


def test_vite_when_no_next(make_project, base_dir):
    make_project("AutofillExt", {
        "package.json": {"scripts": {"dev": "vite"},
                         "devDependencies": {"vite": "^5"}},
    })
    p = one(base_dir)
    assert p.type == "vite"
    assert p.conventional_port == 5173
    assert p.npm_script == "dev"


def test_create_react_app(make_project, base_dir):
    make_project("Portfolio", {
        "package.json": {"scripts": {"start": "react-scripts start"}},
    })
    p = one(base_dir)
    assert p.type == "react"
    assert p.npm_script == "start"


def test_package_json_without_usable_scripts_is_skipped(make_project, base_dir):
    make_project("Lib", {"package.json": {"scripts": {"test": "jest"}}})
    assert "no dev or start script" in skipped(base_dir, "Lib")


def test_malformed_package_json_does_not_crash(make_project, base_dir):
    make_project("Broken", {"package.json": "{ not json"})
    scan(base_dir)  # must not raise


# ---- python --------------------------------------------------------------
def test_streamlit(make_project, base_dir):
    make_project("StockSeeker",
                 {"app.py": "", "requirements.txt": "streamlit>=1.51\npandas\n"})
    p = one(base_dir)
    assert p.type == "streamlit"
    assert p.conventional_port == 8501


def test_gradio(make_project, base_dir):
    make_project("Upscaler", {"app.py": "", "requirements.txt": "gradio>=4\n"})
    assert one(base_dir).type == "gradio"


def test_fastapi(make_project, base_dir):
    make_project("Api", {"main.py": "", "requirements.txt": "fastapi\nuvicorn\n"})
    p = one(base_dir)
    assert p.type == "fastapi"
    assert p.entry == "main.py"
    assert p.conventional_port == 8000


def test_flask(make_project, base_dir):
    make_project("Api", {"app.py": "", "requirements.txt": "flask>=3\n"})
    p = one(base_dir)
    assert p.type == "flask"
    assert p.entry == "app.py"


def test_python_entry_with_no_web_framework_is_skipped(make_project, base_dir):
    """A CLI tool like AI_Agent must be reported, not silently dropped."""
    make_project("AI_Agent",
                 {"main.py": "", "pyproject.toml": "[project]\nname='x'\n"})
    assert "no web entry point" in skipped(base_dir, "AI_Agent")


def test_pyproject_counts_as_a_dependency_source(make_project, base_dir):
    make_project("App", {
        "app.py": "",
        "pyproject.toml": "[project]\ndependencies = ['streamlit>=1.5']\n",
    })
    assert one(base_dir).type == "streamlit"


# ---- dotnet / static -----------------------------------------------------
def test_web_csproj(make_project, base_dir):
    make_project("GameStore", {
        "Api.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"></Project>',
    })
    p = one(base_dir)
    assert p.type == "dotnet"
    assert p.csproj.name == "Api.csproj"


def test_desktop_csproj_is_skipped_with_a_reason(make_project, base_dir):
    make_project("Proto_WPF", {
        "App.csproj": '<Project Sdk="Microsoft.NET.Sdk"><UseWPF>true</UseWPF></Project>',
    })
    assert skipped(base_dir, "Proto_WPF") == "desktop app (no web SDK)"


def test_static_site(make_project, base_dir):
    make_project("Docs", {"index.html": "<h1>hi</h1>"})
    p = one(base_dir)
    assert p.type == "static"
    assert p.conventional_port == 8000


# ---- walking -------------------------------------------------------------
def test_empty_folder_is_skipped(make_project, base_dir):
    make_project("Scaler")
    assert skipped(base_dir, "Scaler") == "empty folder"


def test_nested_project_is_found(make_project, base_dir):
    """Web_portfoilo keeps its real project one level down."""
    make_project("Web_portfoilo", {"package.json": {"scripts": {"start": "x"}}},
                 subdir="Web_portfoilo")
    p = one(base_dir)
    assert p.name == "Web_portfoilo"
    assert p.root.name == "Web_portfoilo"
    assert p.root.parent.name == "Web_portfoilo"


def test_shallowest_root_wins(make_project, base_dir):
    make_project("Top", {"index.html": ""})
    make_project("Top", {"index.html": ""}, subdir="nested")
    p = one(base_dir)
    assert p.root.name == "Top"


def test_skip_dirs_are_not_descended_into(make_project, base_dir):
    make_project("App", {"README.md": "x"})
    make_project("App", {"package.json": {"scripts": {"dev": "vite"}}},
                 subdir="node_modules/some-dep")
    result = scan(base_dir)
    assert not result.projects, "must not detect a project inside node_modules"


def test_devdeck_and_dotfolders_are_ignored(make_project, base_dir):
    make_project("DevDeck", {"index.html": ""})
    make_project(".cache", {"index.html": ""})
    result = scan(base_dir)
    assert not result.projects
    assert not result.skipped


def test_missing_base_dir_returns_empty(tmp_path):
    result = scan(tmp_path / "nope")
    assert not result.projects and not result.skipped
