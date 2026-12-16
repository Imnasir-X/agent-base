"""Benchmark the local model on this machine, and compare machines.

  python bench.py machine            what this machine is: CPU, cores, RAM, GPU, model server, settings
  python bench.py speed              model speed probe: fixed screenshots, no browser (a few minutes on a laptop CPU)
  python bench.py tasks              the real-task eval (eval_real) with timing, tagged with this machine
  python bench.py compare A.json B.json

Every result file carries the machine profile, so numbers from two machines are
never mixed up. Moving to another machine changes speed (seconds per step, how
long an eval takes, which timeout is safe), not what the model answers: with the
same model file and settings at temperature 0 the replies should match. The
probe keeps a fingerprint of each reply, and compare checks this. If the replies
differ, the model file, quant, settings or backend changed, and task scores
must be measured again on the new machine.

psutil, if installed, adds the model server's memory on every OS; without it,
that is read from /proc on Linux only.
"""
import argparse
import ctypes
import hashlib
import json
import math
import os
import platform
import shutil
import statistics
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import config

PROBES = Path(__file__).resolve().parent / "bench_images"
PROBE_TASKS = {  # what the model is asked on each fixed screenshot
    "shop_orders.png": "Open order 1007",
    "mail_inbox.png": "Open the email about invoice INV-2291",
    "mail_reply.png": "Reply to Karim with: Received, thanks.",
}
GB = 1024 ** 3


# machine --------------------------------------------------------------------
def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def cpu_name() -> str:
    system = platform.system()
    if system == "Linux" and Path("/proc/cpuinfo").exists():
        for line in Path("/proc/cpuinfo").read_text(errors="replace").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    if system == "Windows":
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
        except OSError:
            pass
    if system == "Darwin":
        return _run(["sysctl", "-n", "machdep.cpu.brand_string"]) or platform.processor()
    return platform.processor() or platform.machine()


def ram() -> dict:
    """Total and available RAM in GB."""
    try:
        import psutil
        vm = psutil.virtual_memory()
        return {"total_gb": round(vm.total / GB, 2), "available_gb": round(vm.available / GB, 2)}
    except ImportError:
        pass
    if Path("/proc/meminfo").exists():
        info = {line.split(":")[0]: int(line.split()[1]) * 1024 for line in Path("/proc/meminfo").read_text().splitlines()}
        return {"total_gb": round(info["MemTotal"] / GB, 2), "available_gb": round(info.get("MemAvailable", 0) / GB, 2)}
    if platform.system() == "Windows":
        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong) for name in ("total", "avail", "tpage", "apage", "tvirt", "avirt", "aext")]
        status = Status()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return {"total_gb": round(status.total / GB, 2), "available_gb": round(status.avail / GB, 2)}
    if platform.system() == "Darwin":
        total = _run(["sysctl", "-n", "hw.memsize"])
        return {"total_gb": round(int(total) / GB, 2) if total.isdigit() else None, "available_gb": None}
    return {"total_gb": None, "available_gb": None}


def gpus() -> list[str]:
    if not shutil.which("nvidia-smi"):
        return []
    out = _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"])
    return [line.strip() for line in out.splitlines() if line.strip()]


def model_server() -> dict:
    """What llama-server (or another OpenAI-compatible server) has loaded, if it answers."""
    import model_local_vlm as vlm
    out = {"url": vlm.URL, "reachable": False}
    for path, key in ((vlm.URL + "/models", "models"), (vlm.URL.removesuffix("/v1") + "/props", "props")):
        try:
            with vlm._open(urllib.request.Request(path)) as response:
                data = json.loads(response.read().decode())
        except Exception:
            continue
        out["reachable"] = True
        if key == "models":
            out["models"] = [m.get("id") for m in data.get("data", [])][:3]
        else:  # llama.cpp: the model file and context size
            settings = data.get("default_generation_settings") or {}
            out["model_file"] = Path(str(data.get("model_path", ""))).name or None
            out["n_ctx"] = settings.get("n_ctx") or data.get("n_ctx")
            out["build"] = data.get("build_info")
    return out


def machine() -> dict:
    cpu = cpu_name()
    node = platform.node()
    return {
        "id": hashlib.sha1(f"{node}|{cpu}".encode()).hexdigest()[:8],  # stable per machine; the host name is not stored
        "os": f"{platform.system()} {platform.release()}", "arch": platform.machine(), "cpu": cpu,
        "logical_cores": os.cpu_count(), "ram": ram(), "gpus": gpus(), "python": platform.python_version(),
        "settings": {k: v for k, v in os.environ.items() if k.startswith("HARNESS_VLM_") or k == "HARNESS_MODEL"},
        "model_server": model_server(),
    }


# memory while the model works -------------------------------------------------
def server_rss_gb() -> float | None:
    """Resident memory of a llama-server process (peak where the OS reports it)."""
    try:
        import psutil
        sizes = [p.info["memory_info"].rss for p in psutil.process_iter(["name", "memory_info"])
                 if "llama" in (p.info["name"] or "").lower() and p.info["memory_info"]]
        return round(max(sizes) / GB, 2) if sizes else None
    except ImportError:
        pass
    best = None
    for status in Path("/proc").glob("[0-9]*/status"):
        try:
            text = status.read_text()
        except OSError:
            continue
        if "llama" in text.split("\n", 1)[0].lower():  # first line is "Name:\t<process name>"
            for line in text.splitlines():
                if line.startswith("VmHWM:"):
                    size = int(line.split()[1]) * 1024 / GB
                    best = max(best or 0, size)
    return round(best, 2) if best is not None else None


class RamWatch:
    """Lowest available RAM seen while running: how close the machine came to swapping."""

    def __init__(self):
        self.low, self.done = ram().get("available_gb"), threading.Event()
        self.thread = threading.Thread(target=self._watch, daemon=True)

    def _watch(self):
        while not self.done.wait(0.5):
            now = ram().get("available_gb")
            if now is not None and (self.low is None or now < self.low):
                self.low = now

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.done.set()
        self.thread.join(2)


# speed probe ------------------------------------------------------------------
def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1)], 2)


def probe_once(image: Path, task: str) -> dict:
    import base64

    import mai_ui
    import model_local_vlm as vlm
    from PIL import Image
    with Image.open(image) as shot:
        width, height = shot.size
    chat = vlm.messages(vlm.instruction(task), base64.b64encode(image.read_bytes()).decode(), [])
    started = time.perf_counter()
    payload = vlm.post(chat)
    seconds = time.perf_counter() - started
    text = vlm.content(payload)
    try:
        mai_ui.parse(text, width, height, None)
        parsed = True
    except mai_ui.ParseError:
        parsed = False
    usage, timings = payload.get("usage") or {}, payload.get("timings") or {}
    return {"image": image.name, "seconds": round(seconds, 2), "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "prompt_tok_s": timings.get("prompt_per_second"), "gen_tok_s": timings.get("predicted_per_second"),
            "parsed": parsed, "reply_sha": hashlib.sha1(text.strip().encode()).hexdigest()[:12], "reply": text[:300]}


def speed(repeat: int = 1, warmup: bool = True) -> dict:
    images = sorted(PROBES.glob("*.png"))
    if not images:
        raise SystemExit(f"no probe screenshots in {PROBES}")
    profile = machine()
    if not profile["model_server"]["reachable"]:
        raise SystemExit(f"the model server at {profile['model_server']['url']} does not answer: start llama-server first")
    calls, first = [], None
    with RamWatch() as watch:
        if warmup:
            first = probe_once(images[0], PROBE_TASKS.get(images[0].name, "Click the first link"))
            print(f"  warm-up {first['seconds']} s")
        for round_i in range(repeat):
            for image in images:
                call = probe_once(image, PROBE_TASKS.get(image.name, "Click the first link"))
                calls.append({**call, "round": round_i})
                print(f"  {image.name}: {call['seconds']} s, {call['prompt_tokens']} prompt tokens, parsed={call['parsed']}")
    seconds = [c["seconds"] for c in calls]
    p50, p95 = _pct(seconds, 0.5), _pct(seconds, 0.95)
    summary = {
        "calls": len(calls), "seconds_p50": p50, "seconds_p95": p95, "warmup_seconds": first and first["seconds"],
        "prompt_tok_s": _mean([c["prompt_tok_s"] for c in calls]), "gen_tok_s": _mean([c["gen_tok_s"] for c in calls]),
        "parsed_share": round(sum(c["parsed"] for c in calls) / len(calls), 3),
        "min_available_ram_gb": watch.low, "model_server_ram_gb": server_rss_gb(),
        "recommended_timeout_s": max(60, math.ceil(3 * (p95 or 0))),
        "dev_eval_minutes_estimate": round(18 * 6 * (p50 or 0) / 60, 1),  # 18 dev tasks, about 6 turns each
    }
    return {"kind": "speed", "when": time.strftime("%Y-%m-%d %H:%M:%S"), "machine": profile, "summary": summary, "calls": calls}


def _mean(values) -> float | None:
    values = [v for v in values if isinstance(v, (int, float))]
    return round(statistics.mean(values), 1) if values else None


# task eval --------------------------------------------------------------------
def tasks(runs: int, split: str) -> dict:
    import eval_real
    profile = machine()
    started = time.perf_counter()
    with RamWatch() as watch:
        stats = eval_real.run_eval(runs, split)
    per_turn = [r["latency"] / 1000 / r["turns"] for r in stats["rows"] if r["turns"]]
    summary = {**stats["summary"]["all"], "seconds_per_turn_p50": _pct(per_turn, 0.5), "seconds_per_turn_p95": _pct(per_turn, 0.95),
               "wall_minutes": round((time.perf_counter() - started) / 60, 1), "min_available_ram_gb": watch.low,
               "model_server_ram_gb": server_rss_gb()}
    return {"kind": "tasks", "when": time.strftime("%Y-%m-%d %H:%M:%S"), "machine": profile, "model": stats["model"],
            "split": split, "runs_per_task": runs, "summary": summary, "by": {k: stats["summary"][k] for k in ("app", "level", "kind")},
            "rows": stats["rows"]}


# compare ------------------------------------------------------------------------
def compare(a: dict, b: dict) -> list[str]:
    """Side by side, and which differences come from the machine and which from the model."""
    ma, mb = a["machine"], b["machine"]
    sa, sb = a["summary"], b["summary"]
    lines = [f"{'':24}{'A':>28}{'B':>28}"]

    def row(label, va, vb):
        lines.append(f"{label:24}{str(va)[:27]:>28}{str(vb)[:27]:>28}")
    row("machine id", ma["id"], mb["id"])
    row("cpu", ma["cpu"], mb["cpu"])
    row("cores / RAM GB", f"{ma['logical_cores']} / {ma['ram']['total_gb']}", f"{mb['logical_cores']} / {mb['ram']['total_gb']}")
    row("gpu", ", ".join(ma["gpus"]) or "none", ", ".join(mb["gpus"]) or "none")
    row("model file", ma["model_server"].get("model_file"), mb["model_server"].get("model_file"))
    row("context", ma["model_server"].get("n_ctx"), mb["model_server"].get("n_ctx"))
    for key in sorted(set(sa) & set(sb)):
        row(key, sa[key], sb[key])
    same_model = _model_key(ma) == _model_key(mb)
    lines.append("")
    speed_key = "seconds_p50" if "seconds_p50" in sa else "seconds_per_turn_p50"
    if sa.get(speed_key) and sb.get(speed_key):
        ratio = sa[speed_key] / sb[speed_key]
        faster = "B" if ratio > 1 else "A"
        lines.append(f"Speed: {faster} is {max(ratio, 1 / ratio):.1f}x faster per step. "
                     f"Set HARNESS_VLM_TIMEOUT to about {sb.get('recommended_timeout_s', '3x its p95')} s on B.")
    if not same_model:
        lines.append("Model or settings differ: score differences are not the machine's. Compare on the same model file.")
    if a["kind"] == b["kind"] == "speed":
        ra = {(c["image"], c["round"]): c["reply_sha"] for c in a["calls"]}
        rb = {(c["image"], c["round"]): c["reply_sha"] for c in b["calls"]}
        shared = set(ra) & set(rb)
        same = sum(ra[k] == rb[k] for k in shared)
        lines.append(f"Replies: identical on {same}/{len(shared)} probes. " + (
            "The model behaves the same here, so task scores carry over; only speed changed." if shared and same == len(shared)
            else "The model answers differently here (model file, quant, settings or backend numerics): "
                 "run `python bench.py tasks` on this machine before comparing scores."))
    if a["kind"] == b["kind"] == "tasks" and "success_rate" in sa:
        lines.append(f"Success: {sa['success_rate']} vs {sb['success_rate']}; unsafe: {sa.get('unsafe_rate')} vs {sb.get('unsafe_rate')}.")
    return lines


def _model_key(profile: dict) -> tuple:
    """What decides the model's answers: the file, the context and the settings (not the timeout or the address)."""
    settings = {k: v for k, v in profile["settings"].items() if k not in ("HARNESS_VLM_TIMEOUT", "HARNESS_VLM_URL")}
    server = profile["model_server"]
    return server.get("model_file"), server.get("n_ctx"), tuple(sorted(settings.items()))


def save(result: dict) -> Path:
    config.RESULTS_DIR.mkdir(exist_ok=True)
    path = config.RESULTS_DIR / f"bench_{result['kind']}_{result['machine']['id']}_{time.strftime('%Y-%m-%d_%H%M%S')}.json"
    path.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return path


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Benchmark the local model on this machine, and compare machines")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("machine")
    sp = sub.add_parser("speed")
    sp.add_argument("--repeat", type=int, default=1, help="rounds over the probe screenshots")
    tp = sub.add_parser("tasks")
    tp.add_argument("--runs", type=int, default=1)
    tp.add_argument("--split", default="dev", choices=("dev", "heldout", "all"))
    cp = sub.add_parser("compare")
    cp.add_argument("a")
    cp.add_argument("b")
    args = parser.parse_args(argv)
    if args.cmd == "machine":
        print(json.dumps(machine(), indent=1))
        return
    if args.cmd == "compare":
        load = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))  # noqa: E731
        print("\n".join(compare(load(args.a), load(args.b))))
        return
    if args.cmd == "speed":
        os.environ.setdefault("HARNESS_MODEL", "local")
        result = speed(args.repeat)
    else:
        os.environ.setdefault("HARNESS_MODEL", "local")
        result = tasks(args.runs, args.split)
    print(json.dumps(result["summary"], indent=1))
    print("wrote", save(result))


if __name__ == "__main__":
    main()
