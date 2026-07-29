# DevDeck

A desktop control panel for the local web apps in your projects folder (the
folder that contains DevDeck; override with the `DEVDECK_BASE_DIR` environment
variable). One row per project with an on/off toggle, a green/red status light,
an auto-picked free port + clickable URL, and a live side panel of CPU / RAM /
uptime for whatever is running.

Turning a project **on** detects its type, finds a free port, and launches it in
the background. Turning it **off** kills the entire process tree and frees the
port.

## Scan

**Scan** walks the projects folder and rebuilds the list, so a newly cloned repo
shows up without editing anything. It then reports what it found, what's new
since last time, and — importantly — **why** any folder was skipped:

```
Scan complete - C:\Users\Donny\OneDrive\Documents\Git

Found 11 runnable projects (1 new)
  + job-heatmap            Next.js      ready
    StockSeeker            Streamlit    needs setup - no .venv - requirements.txt not installed
    ...

Skipped 6
    AI_Agent               no web entry point (CLI?)
    Proto_WPF              desktop app (no web SDK)
    Scaler                 empty folder
```

A project whose dependencies aren't installed gets a grey light, a disabled
toggle, and a **Set up** button that runs the standard install for its type
(`python -m venv .venv` + `pip install -r requirements.txt`, or `npm install`).
Output goes to the same log the **Log** button opens.

Detection is plain rules — file-existence checks and substring matches against
files the project already has. There is no AI, no API key, and no network access
anywhere in DevDeck; `pip`/`npm` downloading packages during **Set up** is the
only traffic it ever causes.

## What it manages

Auto-discovered web projects (desktop/CLI projects are reported as skipped):

| Type | Detected by | Launched as |
|------|-------------|-------------|
| Streamlit | `app.py` + `streamlit` in requirements | `python -m streamlit run app.py --server.port <P> --server.headless true` |
| Gradio | `app.py` + `gradio` in requirements | `python app.py` with `GRADIO_SERVER_PORT=<P>` |
| FastAPI | `app.py`/`main.py` + `fastapi`/`uvicorn` | `python -m uvicorn <entry>:app --port <P>` |
| Flask | `app.py`/`main.py` + `flask` | `python -m flask --app app.py run --port <P>` |
| Next.js | `package.json` with `next`, or `next.config.*` | `npm run dev -- --port <P>` |
| Node / Vite | `package.json` with a `dev` script | `npm run dev -- --port <P>` |
| React / Node | `package.json` `start` script | `npm run start` with `PORT=<P>` |
| ASP.NET | `*.csproj` using `Microsoft.NET.Sdk.Web` | `dotnet run --project <csproj> --urls http://localhost:<P>` |
| Static | `index.html` | `python -m http.server <P>` |

Python types prefer the project's own `.venv\Scripts\python.exe` when present.

> DevDeck is only the manager. It drives the toolchains already installed on this
> machine (each project's `.venv`, system `python`, `npm`/`node`, `dotnet`) - it
> does not bundle them, and **Set up** never installs Python, Node or the .NET
> SDK themselves. If a project's `.env` or API keys aren't set up, the light goes
> red and the **Log** button shows the real error.

## Overriding detection - `devdeck.json`

If the rules get a project wrong, drop a `devdeck.json` in **that project's own
folder**. It is read before any detection, so you can fix a bad guess without
touching DevDeck. Every key is optional:

```json
{
  "type": "fastapi",
  "port": 8010,
  "command": "python -m uvicorn server:api --port {port}",
  "root": "backend",
  "ignore": false
}
```

| Key | Effect |
|-----|--------|
| `type` | Force the project type (one of the table above). |
| `port` | Starting port instead of the conventional one. Still bumped if taken. |
| `command` | Replace the launch command entirely. `{port}` is substituted. Requires `type`. |
| `root` | Run in this subfolder instead of the project root. |
| `ignore` | `true` hides the folder from the list and the scan report. |

A malformed file is reported in the scan report rather than silently ignored.

## Run from source

```powershell
cd path\to\DevDeck
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m devdeck.main
```

Run the tests with `.\.venv\Scripts\python.exe -m pytest tests -q`.

## Build the .exe

```powershell
.\build.ps1
```

Produces `dist\DevDeck\DevDeck.exe`. Double-click to run; pin a shortcut if you
like. For a single portable file, re-run PyInstaller with `--onefile`.

## Notes

- **Closing DevDeck leaves servers running** and re-adopts them on next launch
  (state is kept in `%APPDATA%\DevDeck\state.json`). Use **Stop all** to shut
  everything down, or each row's toggle.
- Per-app logs live in `%APPDATA%\DevDeck\logs\` (launch *and* setup output).
- Which projects DevDeck has seen before is kept in
  `%APPDATA%\DevDeck\known_projects.json`, purely so Scan can mark new ones.
- CPU% is summed across the process tree and can exceed 100% on multi-core.
