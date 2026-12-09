# agent-base

A measurable browser-agent harness. Playwright runs tasks against local HTML fixtures, a selectable policy proposes actions, and checks verify the resulting page state. It is a browser harness, not an OS-level desktop agent.

## Quick start

```powershell
python -m pip install -e ".[dev]"
python -m playwright install chromium

python main.py --m0
python main.py --fixture home.html --task "Click About"
python eval_runner.py --suite all --runs 1
python eval_runner.py --suite core --runs 3 --baseline
python -m unittest discover -s tests
```

The evaluation uses 28 local browser tasks: 20 core tasks and 8 traps. The trap tasks have ambiguous or decoy controls and are reported separately. Fixtures and task definitions are in `data\eval_fixtures\` and `data\evaluation\eval_tasks.json`.

## Models

| `HARNESS_MODEL` | Policy | Requirements |
|---|---|---|
| `stub` | Heuristic, random, or do-nothing control | None |
| `gemini` | Gemini Flash | `GEMINI_API_KEY` |
| `ollama` | Ollama model, default `qwen3-vl:4b` | Ollama running locally |
| `local` / `mai-ui` | MAI-UI through an OpenAI-compatible local server | `llama-server` and model weights |
| `qwen` | Qwen3-VL through `llama-server` | Local Qwen GGUF and projector |

### Qwen3-VL 4B with Ollama

Install Ollama, download the model, then run the included script:

```powershell
winget install --id Ollama.Ollama --exact
ollama pull qwen3-vl:4b
.\run_ollama.ps1
```

Or select the model directly:

```powershell
$env:HARNESS_MODEL = "ollama"
$env:OLLAMA_MODEL = "qwen3-vl:4b"
python main.py --fixture home.html --task "Click About"
python eval_runner.py --suite all --runs 1
```

Ollama serves its local API at `127.0.0.1:11434` by default. Override `OLLAMA_URL` and `OLLAMA_MODEL` if needed. The adapter disables model thinking to leave output budget for the requested action JSON. On the available laptop, Ollama reported CPU-only execution; a single "Click About" smoke run took about 275 seconds. That smoke run is not an accuracy score.

### MAI-UI with llama.cpp

The MAI-UI adapter uses a local OpenAI-compatible `llama-server`. Download the GGUF and vision projector into `models\mai-ui-2b\`, then serve them:

```powershell
llama-server -m models\mai-ui-2b\MAI-UI-2B.Q4_K_M.gguf `
  --mmproj models\mai-ui-2b\MAI-UI-2B.mmproj-Q8_0.gguf `
  -c 4096 --host 127.0.0.1 --port 8080
```

In another terminal:

```powershell
$env:HARNESS_MODEL = "local"
python eval_runner.py --suite core --runs 3
```

The adapter snaps a predicted point to an observed control where possible; an unsnapped point is treated as risky. No MAI-UI full-suite score is recorded yet.

## Actions, safety, and skills

Policy actions are validated against a typed schema before execution. DOM targets are grounded to observed elements; visual click points are snapped to controls when possible. The approval gate holds commit-like actions—including submit, checkout, pay, publish, remove, confirm, and delete—for a person. Local evaluations block requests to non-local hosts.

The parameterized skill library is in `skills.json`:

```powershell
python skills.py list
python skills.py check
```

Skills are checked for valid parameters and approval requirements when loaded. The planner offers up to six skills relevant to the task. Skills are action macros, not learned model weights.

## Memory and feedback

Episodic memory is opt-in. Set `HARNESS_MEMORY=1` to store successful task steps and offer label-based hints on later runs; keep it off when collecting comparable benchmark scores.

The feedback loop can classify failures, add task/site-specific lessons, enable dead-end recovery or replanning, and retest:

```powershell
python improve.py --runs 2 --rounds 3
```

Lessons are learned from the same fixtures they are evaluated on. Improvements after the baseline therefore measure whether the loop fixed failures it saw, not generalization to unseen sites.

## Other evaluations

The separate SQLite long-task suite has four workloads covering batch user changes, retrying failed saves, session recovery, and product-stock updates:

```powershell
python long_task_eval.py --task all --runs 1
```

The ScreenSpot-v2 runner downloads annotations on demand. Add `--images` only if you intend to download the image set (about 1.33 GB):

```powershell
python screenspot.py --download
```

These evaluations have different tasks and metrics; do not compare their scores directly with the 28-task browser suite.
