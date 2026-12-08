# agent-base

Minimal GUI-agent harness. Python, Playwright, local fixtures only.

This is a new repo. It does not modify [content-ops-harness](https://github.com/Imnasir-X/content-ops-harness).

The loop in `agent.py` does not import Playwright or a model SDK. `config.MODEL` selects `model_stub.decide` or `model_real.decide`. Actions are always a list. Every turn writes an intent line and an outcome line to `logs/*.jsonl`.

```powershell
cd E:\Projects\agent-base
python main.py --m0
python main.py --fixture home.html --task "Click About"
python eval_runner.py --runs 3 --baseline
$env:PYTHONPATH = "src"
python -m unittest discover -s tests
```

`model_real.py` calls the xAI Responses API (`XAI_API_KEY`, default model `grok-4.7`). `HARNESS_MODEL=gemini` calls Gemini Flash (`GEMINI_API_KEY`, default `gemini-3.6-flash`). `HARNESS_MODEL=ollama` uses a local Ollama model. Without a key or local model, use the stub. The stub is a control, not a long-task target.

### Run locally with Ollama

Install Ollama on Windows, then pull the Qwen3-VL 4B model:

```powershell
winget install --id Ollama.Ollama --exact
ollama pull qwen3-vl:4b
```

Ollama normally starts its local API automatically. If it is not running, start
`ollama serve` in another PowerShell window. From this repository, run a fixture:

```powershell
.\run_ollama.ps1
```

The script uses the Ollama API at `127.0.0.1:11434` and sends the screenshot to
`qwen3-vl:4b` with a 4096-token context limit and thinking disabled so the
model can return the requested action JSON within its output budget. Override
`OLLAMA_URL` and `OLLAMA_MODEL` when calling `main.py` directly.
On this laptop, "Click About" succeeded in 2 turns in 275.0 seconds with
thinking disabled; Ollama reported 100% CPU use. This is a smoke test, not a
benchmark.

### Run locally with MAI-UI-2B

Install the Hugging Face CLI and download the GGUF model and projector:

```powershell
python -m pip install -U huggingface_hub
hf download mradermacher/MAI-UI-2B-GGUF MAI-UI-2B.Q4_K_M.gguf MAI-UI-2B.mmproj-Q8_0.gguf --local-dir models\mai-ui-2b
```

In terminal 1, start `llama-server` (use the executable from your llama.cpp
build if it is not on `PATH`):

```powershell
llama-server -m models\mai-ui-2b\MAI-UI-2B.Q4_K_M.gguf --mmproj models\mai-ui-2b\MAI-UI-2B.mmproj-Q8_0.gguf -c 4096 --image-min-tokens 1024 --host 127.0.0.1 --port 8080
```

In terminal 2, run the 20-task core suite three times:

```powershell
$env:HARNESS_MODEL = "local"
python eval_runner.py --suite core --runs 3 --baseline
```

The adapter sends the masked raw screenshot to the local OpenAI-compatible
endpoint at `http://127.0.0.1:8080/v1`. MAI-UI's normalized click point is
snapped to an observed control before it can become a click; an ungrounded
point is rejected. Unusable output waits once, then asks for help. Override
the server with `HARNESS_VLM_URL` if needed. The default request timeout is
240 seconds because CPU image prefill can be slow; override it with
`HARNESS_VLM_TIMEOUT`. A local "Click About" smoke task passed; no MAI-UI
benchmark score has been collected.

### Legacy Qwen through llama.cpp

`run_qwen.ps1` and the llama.cpp adapter remain available, but this checkout's
Qwen GGUF and projector weights were removed after switching to Ollama. The
script will report missing files until those weights are restored. Use
`.\run_ollama.ps1` for the current local model.

`HARNESS_STUB_MODE` is `heuristic` (default), `random`, or `done`. `done` always returns done and must fail every task. `random` clicks a real element and should score near zero. A Checkout button carries `data-requires-approval`; commit-like labels such as Publish, Remove, Confirm, Delete?, and Pay৳500 also require approval, including Bangla `ডিলিট`.

Local captcha fixtures live under `data\eval_fixtures\captcha_*.html`. The text heuristic solves a checkbox, a delayed checkbox, a sum, a quoted code, and a Bangla answer. It does not read pixels, so the canvas code, the duplicate Verify button, and the duplicate picture tile stay misses. No external captcha service is called.

The current stub control score is 0.5714. Older scores recorded in prior evaluation runs are stale and should not be used as current results or as evidence of long-task performance.

### Long-task admin benchmark

Run the local SQLite-backed admin benchmark with the configured model:

```powershell
python long_task_eval.py --task all --runs 1
python long_task_eval.py --task bulk_users --runs 3
```

The four workloads contain 10-22 subgoals and exercise paginated user/product
tables, search, confirmations, delayed and intermittently failing saves, and
session recovery. The oracle verifies the complete database state and successful
mutation events, and reports unexpected or missing side effects. Browser
requests are restricted to localhost.

These are fixed gold plans intended to measure action execution and recovery,
not model-written planning. Use a configured cloud model for meaningful
long-task runs; the local Qwen smoke task only confirms that the adapter works.

```powershell
python replay.py logs\increment_r0.jsonl
```
