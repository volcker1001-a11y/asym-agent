# Asym-Agent

**Autonomous ReAct agent with asymmetric orchestrator–worker delegation.**

[![CI](https://github.com/volcker1001-a11y/asym-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/volcker1001-a11y/asym-agent/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

> **"A frontier model orchestrates; a cheap or local model executes."**

`asym-agent` is a lightweight, task-agnostic ReAct agent engine that decouples high-level reasoning from heavy artifact generation. Instead of forcing a small local model (7B–35B) through brittle multi-turn tool loops—or burning frontier API tokens writing boilerplate—an orchestrator maintains the live ReAct loop while a local/cheap worker executes focused `delegate_task` calls with deterministic local validation.

---

## Why Asym-Agent?

Most multi-agent frameworks suffer from two structural bottlenecks:
1. **Static planner trap:** Generating a rigid 10-step DAG upfront breaks the moment step 2 changes a filename or hits an unexpected error.
2. **Overloading small local models:** Forcing a 7B–14B model to run nested tool-calling loops causes malformed JSON, infinite loops, and context drift.

### The Asymmetric Solution
* **Frontier Orchestrator (Cloud / Strong Model):** Runs the live ReAct loop (`Percepción -> Razonamiento -> Acción -> Observación`), inspects the real environment (`probe_environment`), manages dynamic checklists (`manage_tasks`), loads modular `SKILL.md` guides on demand, and verifies outcomes empirically.
* **Local / Tactical Worker (Ollama / `llama.cpp` / OpenAI-compatible):** Receives atomic `delegate_task` calls (`mode="write"` or incremental `mode="patch"`). Strips `<think>` reasoning traces and code fences, rejects conversational prose or silent truncation, validates syntax locally at \$0 cost, and self-repairs before touching the target file—never overwriting a valid file on failure.
* **Compact Structural Feedback:** Returns only a concise symbol/DOM summary + verification status to the Orchestrator, keeping its context window clean and inexpensive.
* **Hardened Runtime:** Atomic file writes, symlink/workspace sandboxing, credential stripping from subprocess environments, SSE streaming retries on both Orchestrator and Worker, and resumable atomic sessions (`.asym_session.json`).

---

## Architecture

```mermaid
flowchart TD
    ENV["Environment Probe<br/>(OS, Shell, venv, Manifests, Local Services)"] --> REACT
    subgraph Orch["Central Orchestrator (Frontier LLM)"]
        REACT["Live ReAct Loop<br/>(Stream SSE + Retries + Budget Compaction)"]
    end

    subgraph Primitives["Sandboxed System Primitives"]
        CMD["run_command<br/>(Process-group timeout + Filtered env)"]
        FS["read_file / write_file / edit_file<br/>list_dir / grep_search (Atomic + Safe paths)"]
        SKILLS["read_skill & manage_tasks"]
    end

    subgraph Worker["Tactical Worker (Ollama / llama.cpp)"]
        DEL["delegate_task (write / patch)<br/>Anti-prose + $0 Syntax Check + Local Retries"]
    end

    REACT --> CMD
    REACT --> FS
    REACT --> SKILLS
    REACT --> DEL
    DEL -.->|"Compact symbol & suite summary"| REACT
```

For deeper design notes and audit logs, see [docs/README.md](docs/README.md).

---

## Quick Start

### 1. Installation

```bash
git clone https://github.com/volcker1001-a11y/asym-agent.git
cd asym-agent
pip install -e .
```

For development and running tests:

```bash
pip install -e ".[dev]"
```

### 2. Configuration (`.env`)

Copy `.env.example` to `.env` in your working directory or target `--workspace` (automatically loaded by `asym-agent`):

```bash
cp .env.example .env
```

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DEEPSEEK_API_KEY` | `""` | API key for the orchestrator endpoint |
| `ORCH_MODEL` | `deepseek-chat` | Orchestrator model ID |
| `ORCH_BASE_URL` | `https://api.deepseek.com/v1` | OpenAI-compatible base URL for orchestrator |
| `WORKER_MODEL` | `qwen2.5-coder:7b` | Local or low-cost worker model ID |
| `WORKER_BASE_URL` | `http://localhost:11434/v1` | OpenAI-compatible base URL for worker (`Ollama` or `llama.cpp`) |
| `WORKER_API_KEY` | `ollama` | API key for worker endpoint |
| `ASYM_VERIFY_CMD` | `""` | Optional custom post-write verification command |

### 3. Run Examples

**With Ollama (local worker) + DeepSeek (orchestrator):**

```bash
asym-agent run "Create a cached Fibonacci module with pytest tests" --workspace ./my-project
```

**With `llama.cpp` (`llama-server` on port `8081`, e.g., `Qwen4-35B-A3B`):**

See [`scripts/start_worker.sh`](scripts/start_worker.sh) and [`config/llama-server.example.sh`](config/llama-server.example.sh), then point `WORKER_BASE_URL=http://localhost:8081/v1`.

**Useful CLI flags:**

```bash
# Resume the previous session saved in the workspace
asym-agent run "Continue implementing auth" --workspace ./my-project --resume

# Auto-approve terminal commands (use only in trusted workspaces) and skip per-write test runs
asym-agent run "Scaffold multi-file API" --workspace ./my-project --yes --no-verify --max-turns 20
```

On Windows (PowerShell):

```powershell
$env:DEEPSEEK_API_KEY="sk-..."
python -m asym_agent.cli run "Build and test a CLI parser" --workspace .\my-project
```

---

## Testing & Quality Checks

```bash
pytest tests/test_asym_agent/ -v
ruff check --select E9,F63,F7,F82 .
python scripts/check_env_consistency.py
```

---

## How It Was Built

Asym-Agent was not designed by a single model or a single author coding in isolation. It was shaped in a **roundtable ("mesa redonda")** where Qwen, DeepSeek, and Gemini debated architectural trade-offs—why static DAG planners fail, why local workers shouldn't run nested tool loops, and why deterministic \$0 validation beats blind trust—moderated and battle-tested by Emmanuel. See [docs/caso-de-estudio.md](docs/caso-de-estudio.md) for the full engineering chronicle.

---

## Contributing & License

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

Licensed under the [MIT License](LICENSE).
