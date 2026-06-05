# AI Code Review Agent

An Agentic AI system that automatically reviews GitHub Pull Requests using a **local** Large Language Model (Ollama).

It reads code changes from a PR, asks an LLM to identify bugs / security / quality / performance issues, classifies them by severity, and (optionally) posts them as inline comments back to the PR — all from a small Flask web UI.

---

## Demo Flow

```
Developer opens Pull Request
        ↓
AI Agent reads PR code diff (per file)
        ↓
Local LLM (Ollama) analyzes each file
        ↓
Findings classified by severity (low / medium / high / critical)
        ↓
High/critical issues posted inline on the PR
```

---

## System Architecture

```mermaid
flowchart TD
A[Developer Opens Pull Request] --> B[GitHub Repository]
B --> C[GitHub API]
C --> D[Code Review Agent]
D --> E[Extract PR Code Diff per file]
E --> F[Prompt Builder]
F --> G[Local LLM via Ollama]
G --> H[Structured JSON Findings]
H --> I[Severity Filter]
I --> J[GitHub Inline Review API]
J --> K[Comments posted on PR]
```

---

## Prerequisites

| Tool | Why | Where to get it |
|---|---|---|
| **Python 3.10+** | Runs the app | https://www.python.org/downloads/ |
| **Git** (optional) | To clone the repo | https://git-scm.com/ |
| **Ollama** | Runs the LLM locally | https://ollama.com/download |
| **GitHub account + PAT** | To read PRs and post comments | https://github.com/settings/tokens |

---

## Setup

### Step 1 — Get the code

```powershell
git clone <your-fork-url> agentic-ai-code-reviewer
cd agentic-ai-code-reviewer
```

**Possible issues**
- *`git: command not found`* — install Git from https://git-scm.com/ or just download the repo as a ZIP and extract it.
- *Permission denied (publickey)* — clone the **HTTPS** URL instead of SSH, or set up an SSH key on your GitHub account.

---

### Step 2 — Create and activate a virtual environment

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```
Your prompt should change to `(venv) PS C:\...>`.

**Possible issues**
- *`python: command not found`* — Python isn't on PATH. Reinstall and check **"Add Python to PATH"** in the installer.
- *`Activate.ps1 cannot be loaded because running scripts is disabled`* — enable scripts for the current user:
  ```powershell
  Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
  ```
  Then re-run `.\venv\Scripts\Activate.ps1`.
- *macOS/Linux* — use `source venv/bin/activate` instead.

---

### Step 3 — Install Python dependencies

```powershell
pip install -r requirements.txt
```

Installs: `httpx`, `PyGithub`, `python-dotenv`, `flask`.

**Possible issues**
- *`pip: command not found`* — the venv isn't active. Re-run Step 2.
- *SSL `CERTIFICATE_VERIFY_FAILED` on a corporate network* — your company proxy is intercepting TLS. Two options:
  1. Install the cert-store bridge (easiest):
     ```powershell
     pip install pip-system-certs
     ```
  2. Point Python at the corporate root CA:
     ```powershell
     [Environment]::SetEnvironmentVariable("REQUESTS_CA_BUNDLE", "$env:USERPROFILE\corp-root.pem", "User")
     [Environment]::SetEnvironmentVariable("SSL_CERT_FILE",      "$env:USERPROFILE\corp-root.pem", "User")
     ```
     Then open a **new** terminal.
- *Proxy required* — set `HTTP_PROXY` / `HTTPS_PROXY` env vars before `pip install`.

---

### Step 4 — Install and start Ollama

1. Download from https://ollama.com/download/windows and run the installer (Windows). Or on Linux/macOS:
   ```bash
   curl -fsSL https://ollama.com/install.sh | sh
   ```
2. Ollama auto-starts in the tray on Windows. Verify it's up:
   ```powershell
   Invoke-RestMethod http://localhost:11434/api/tags
   ```
   If JSON comes back, it's running.

**Possible issues**
- *`Error: listen tcp 127.0.0.1:11434: bind: Only one usage of each socket address...`* — Ollama is already running as a service. Don't run `ollama serve` manually; just use the CLI / API directly.
- *Connection refused on 11434* — launch the Ollama app from the Start menu (Windows) or run `ollama serve` (Linux/macOS).
- *Linux installer script doesn't work on Windows* — use the Windows installer or `winget install Ollama.Ollama`.

---

### Step 5 — Pull the LLM model

The app defaults to `qwen2.5-coder:7b` (see [services/llm_service.py](services/llm_service.py)):
```powershell
ollama pull qwen2.5-coder:7b
```

Smaller alternative if your machine has <16 GB RAM:
```powershell
ollama pull llama3.2:3b
```
Then edit `model="..."` in [services/llm_service.py](services/llm_service.py).

**Possible issues**
- *`pulling manifest ... error`* — network/proxy issue; check internet access to `registry.ollama.ai`.
- *Out-of-memory when running the model* — switch to a smaller model (`llama3.2:3b`) or close other apps.
- *First request is very slow* — the model loads into RAM on the first call. Subsequent calls are fast.

---

### Step 6 — Create a GitHub Personal Access Token (PAT)

1. Go to https://github.com/settings/tokens
2. **Generate new token (classic)** → name it (e.g. `ai-code-reviewer`).
3. Pick an expiration.
4. Check the **`repo`** scope (covers private repos + posting PR comments).
5. **Generate token** and **copy it immediately** — you can't view it again.
6. If the repo lives in a **SAML-enforced org** (e.g. `ABC`), click **Configure SSO** next to the token and authorize the org.

**Possible issues**
- *403 "Resource protected by organization SAML enforcement"* — visit the URL in the error message and complete SSO, or use the **Configure SSO** link on the token page.
- *404 Not Found on `get-a-repository`* — usually one of: wrong slug case, the token doesn't have access, or SSO not authorized. GitHub returns 404 (not 403) for repos a token can't see.
- *Fine-grained PAT can't see an org repo* — fine-grained tokens must be created with the **org as the resource owner**; you can't authorize SSO on them after the fact.

> The token is entered into the web form each run. It is **not** stored on disk.

---

### Step 7 — (Optional) Use a `.env` file for the CLI scripts

The web app reads the token from the form, so `.env` is **not required** for the UI.
It is still used by the CLI scripts ([test_pr_review.py](test_pr_review.py), [test_token.py](test_token.py)).

Create a file named `.env` in the project root:
```
GITHUB_TOKEN=ghp_xxxxxxxxxxxxxxxxxxxxxxxx
```
Add it to `.gitignore` so it's never committed:
```powershell
Add-Content .gitignore ".env"
```

**Possible issues**
- *Token prints as `None`* — `python-dotenv` isn't loaded. The shipped [services/github_service.py](services/github_service.py) calls `load_dotenv()` on import, so this only happens if you bypass it. Verify with:
  ```powershell
  python -c "from dotenv import load_dotenv; load_dotenv(); import os; print(os.getenv('GITHUB_TOKEN'))"
  ```
- *Token leaked into a commit* — **revoke it immediately** at https://github.com/settings/tokens and generate a new one.

---

## Running the web app

```powershell
python app.py
```

You should see:
```
 * Running on http://127.0.0.1:5000
 * Debug mode: on
```

Open **http://127.0.0.1:5000** in your browser.

Fill in the form:

| Field | Example |
|---|---|
| **GitHub Token** | `ghp_AbCd1234EfGh5678IjKl` |
| **Repository** | `ABC/XYZ` |
| **PR Number** | `559` |
| **Minimum severity** | `High` (recommended default) |
| **Post to PR** | unchecked for a dry run, checked to actually post |

Click **Review PR**. Results appear in a color-coded table directly under the form. The full help section lives at the bottom of the page.

**Possible issues**
- *`ModuleNotFoundError: flask`* — venv not active or `pip install` skipped. Re-do Steps 2 and 3.
- *Port 5000 already in use* — change the port at the bottom of [app.py](app.py):
  ```python
  app.run(host="127.0.0.1", port=5050, debug=True)
  ```
- *Browser shows `Error: 404 Not Found`* — repo slug typo, wrong token, or SSO not authorized (see Step 6).
- *Browser shows `Error: 403 Forbidden`* — token lacks `repo` scope, or you're trying to post on a repo you only have read access to.
- *Long delay then `httpx.ReadTimeout`* — Ollama is loading the model. Increase the timeout in [services/llm_service.py](services/llm_service.py) or pull a smaller model.
- *"No findings returned by the model"* — the LLM returned invalid JSON or had nothing to flag. Try a stronger model (`qwen2.5-coder:7b`) or a larger PR.
- *Findings missing for some files* — files without a `patch` (binary files, very large files) are skipped by design.

---

## Running from the command line (alternative)

The original scripts still work:

```powershell
python test_token.py        # prints the token from .env (sanity check)
python test_github.py       # verifies token + network can reach GitHub
python test_agent.py        # tests the LLM with a hardcoded diff (no GitHub)
python test_pr_review.py    # full PR review using values inside the file
python test_pr_reader.py    # just reads and prints a PR diff
```

Edit the repo/PR values at the top of [test_pr_review.py](test_pr_review.py) before running.

**Possible issues**
- *`Exception: GITHUB_TOKEN not set`* — `.env` missing or in the wrong folder. Run from the project root.
- *SSL `self-signed certificate in certificate chain`* — corporate proxy intercepting TLS; see Step 3.
- *GitHub `404 Not Found`* — see Step 6.

---

## Project Layout

```
app.py                    # Flask web app
templates/
  index.html              # UI (form + results + help)
agents/
  review_agent.py         # Builds prompts, parses JSON findings
services/
  github_service.py       # PyGithub wrapper + diff-position mapper
  llm_service.py          # Async client for Ollama
prompts/
  review_prompt.txt       # Standalone prompt (unused by web app)
test_*.py                 # CLI smoke tests
requirements.txt
README.MD
```

---

## How it works

For each file in the PR, the agent sends the file's unified diff patch to the local LLM with a strict JSON prompt asking for `{line, severity, category, comment}` findings. The web app filters those findings by the chosen severity threshold, converts each kept finding's new-file line number into a GitHub diff **position**, and (if you opted in) posts them as a single inline review via `pr.create_review(...)`. Any high/critical finding whose line can't be mapped to a diff position falls back to a single summary issue comment so nothing is dropped.

---

## Stopping the app

Press **Ctrl + C** in the PowerShell window running `app.py`.

---

## Security notes

- The PAT is sent over plain HTTP because the dev server is `127.0.0.1`-only. **Do not expose this app to the network** without putting it behind HTTPS.
- Never commit `.env`. If a token leaks, revoke it at https://github.com/settings/tokens **first**, then rotate.
- Use the minimum scopes the project actually needs (`repo` is enough; admin scopes are not).
