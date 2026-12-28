"""Pre-flight check: is this computer ready to run agent-base? Plain words, one line per check, and the fix.

    python -m doctor            checks everything here, sends nothing anywhere
    python -m doctor --ping     also asks the configured model one tiny question (uses a little API quota)

FAIL means agent-base will not work until it is fixed; WARN means it works but something is weaker or unsafe;
INFO is optional (office tools). Exits 1 when anything FAILs. Never prints a secret's value.
"""
import importlib.util
import os
import platform
import shutil
import socket
import sys

import config

RESULTS: list[tuple[str, str, str]] = []


def say(level: str, what: str, fix: str = "") -> None:
    RESULTS.append((level, what, fix))


def python_version() -> None:
    ok = sys.version_info >= (3, 11)
    say("OK" if ok else "FAIL", f"Python {platform.python_version()}", "" if ok else "Install Python 3.11 or newer.")


def packages() -> None:
    needed = {"playwright": "", "PIL": "", "pydantic": "", "keyring": "", "fastapi": "server", "uvicorn": "server"}
    missing = [name for name in needed if importlib.util.find_spec(name) is None]
    if missing:
        say("FAIL", "Missing packages: " + ", ".join(missing), 'Run: pip install -e ".[server]"')
    else:
        say("OK", "Python packages installed")
    phone = [name for name in ("cryptography", "qrcode") if importlib.util.find_spec(name) is None]
    if phone:
        say("WARN", "Phone pairing (--phone) needs " + " and ".join(phone), 'Run: pip install -e ".[server]"')


def browser() -> None:
    if importlib.util.find_spec("playwright") is None:
        return
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as playwright:
            playwright.chromium.launch().close()
        say("OK", "Browser (Chromium) starts")
    except Exception as exc:  # noqa: BLE001  (any failure here means the browser cannot run)
        say("FAIL", f"Browser does not start: {str(exc).splitlines()[0][:120]}", "Run: python -m playwright install chromium")


def model() -> None:
    name = config.MODEL
    if name == "stub":
        say("WARN", "Model: stub (a simple rule player, no AI)", "Set HARNESS_MODEL=gemini and GEMINI_API_KEY for real tasks (README: other models).")
    elif name == "gemini":
        has_key = bool(os.environ.get("GEMINI_API_KEY"))
        say("OK" if has_key else "FAIL", f"Model: Gemini ({config.GEMINI_MODEL})" + ("" if has_key else ", but no key"),
            "" if has_key else "Set GEMINI_API_KEY (from aistudio.google.com).")
    elif name in config.CHAT_MODELS:
        import model_chat
        host = model_chat.HOSTS[name]
        has_key = bool(os.environ.get(host.key))
        say("OK" if has_key else "FAIL", f"Model: {host.label} ({config.CHAT_MODELS[name]})" + ("" if has_key else ", but no key"),
            "" if has_key else f"Set {host.key} (from {host.get_key}).")
    else:
        url = os.environ.get("HARNESS_VLM_URL", "http://127.0.0.1:8080/v1")
        say("WARN" if _ram_gb() < 16 and not _gpu() else "OK", f"Model: local ({url})",
            "With 8-16 GB of RAM and no GPU a local vision model is slow (tens of seconds a step); try Gemini first.")


def ping() -> None:
    from main import load_decide
    try:
        import model_http
        load_decide()
        if config.MODEL == "gemini":
            import gemini_compat
            if gemini_compat.enabled():
                gemini_compat.generate(config.GEMINI_MODEL, "Reply with {}", max_tokens=5)
            else:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
                model_http.post_json(url, {"contents": [{"parts": [{"text": "Reply with OK"}]}]},
                                     {"x-goog-api-key": os.environ.get("GEMINI_API_KEY", "")}, "gemini", timeout=30)
        elif config.MODEL in config.CHAT_MODELS:
            import model_chat
            model_chat.chat(config.MODEL, "Reply with the JSON {}", max_tokens=20, timeout=30)
        say("OK", "Model answered")
    except Exception as exc:  # noqa: BLE001
        say("FAIL", f"Model did not answer: {str(exc)[:160]}", "Check the key, the model name and the quota.")


def secrets() -> None:
    import vault_store
    if vault_store.available():
        say("OK", f"Secure store: {_store_name()} ({len(vault_store.names())} secrets)")
    elif importlib.util.find_spec("keyring") is None:
        say("WARN", "No secure store for passwords", "Run: pip install keyring")
    else:
        say("WARN", "keyring is installed, but this system has no password store behind it",
            "Windows and macOS have one built in; on Linux install and unlock GNOME Keyring or KWallet.")
    if (config.ROOT / "secrets.json").exists():
        say("WARN", "secrets.json holds passwords as plain text", "Run: python -m vault_store import")


def server_token() -> None:
    token = os.environ.get("HARNESS_SERVER_TOKEN", "")
    if token and len(token) < 32:
        say("WARN", "HARNESS_SERVER_TOKEN is short: fine on this computer, refused with --lan",
            "Unset it for a new long one, or set 32+ characters.")
    port = int(os.environ.get("HARNESS_PORT", "8765"))
    with socket.socket() as probe:
        busy = probe.connect_ex(("127.0.0.1", port)) == 0
    say("WARN" if busy else "OK", f"Port {port} is " + ("in use" if busy else "free"),
        "Stop what uses it, or start with --port 8766." if busy else "")


def sites() -> None:
    hosts = os.environ.get("HARNESS_ALLOW_DOMAINS", "")
    say("OK" if hosts else "INFO", f"Allowed sites: {hosts}" if hosts else "No allowed sites set (sandbox only)",
        "" if hosts else "For real sites set HARNESS_ALLOW_DOMAINS, for example bdjobs.com,www.bdjobs.com")


def disk() -> None:
    import retention
    free = shutil.disk_usage(config.ROOT).free / 2**30
    size = sum(f.stat().st_size for f in config.RUN_DIR.rglob("*") if f.is_file()) / 2**20 if config.RUN_DIR.exists() else 0
    say("OK" if free >= 2 else "WARN", f"Disk: {free:.1f} GB free; run history {size:.0f} MB, kept "
        + (f"{retention.keep_days()} days" if retention.keep_days() else "forever"),
        "" if free >= 2 else "Free some space, or lower HARNESS_KEEP_DAYS.")


def office_tools() -> None:
    from office import convert, math_check, soffice, tex_build
    tools = {"LibreOffice (previews of Word, Excel, PowerPoint)": soffice.available(),
             "pandoc (Markdown to Word)": convert.available(), "LaTeX (PDF from .tex)": bool(tex_build.available()),
             "Node + KaTeX (math check)": math_check.katex_ready()}
    for name, ok in tools.items():
        say("OK" if ok else "INFO", f"{name}: {'found' if ok else 'not installed (optional)'}")


def encoding() -> None:
    if platform.system() == "Windows" and os.environ.get("PYTHONUTF8") != "1":
        say("WARN", "Windows text encoding is not UTF-8: Bangla text in logs can break",
            "Start with start.ps1, or set PYTHONUTF8=1.")


def _ram_gb() -> float:
    try:
        import bench
        return float(bench.ram().get("total_gb") or 0)
    except Exception:  # noqa: BLE001
        return 0.0


def _gpu() -> bool:
    try:
        import bench
        return bool(bench.gpus())
    except Exception:  # noqa: BLE001
        return False


def _store_name() -> str:
    return {"Windows": "Windows Credential Manager", "Darwin": "macOS Keychain"}.get(platform.system(), "Secret Service")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for check in (python_version, packages, browser, model, secrets, server_token, sites, disk, office_tools, encoding):
        check()
    if "--ping" in argv:
        ping()
    for level, what, fix in RESULTS:
        print(f"[{level:4}] {what}" + (f"\n        -> {fix}" if fix else ""))
    failed = [r for r in RESULTS if r[0] == "FAIL"]
    print("\nReady." if not failed else f"\n{len(failed)} problem(s) to fix first.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
