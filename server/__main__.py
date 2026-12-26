"""python -m server [--fake | --apps] [--policy model|scripted] [--phone | --lan [--tls CERT KEY]] [--port 8765] [--headed]

--fake  plays made-up tasks (no browser, no model), for building the app.
--apps  sandbox: starts the local Shop admin and Webmail apps, offers their tasks as
        presets, resets them before each task and checks the result. Its default
        policy is the scripted one (no model); --policy model uses the configured model.
Otherwise tasks run in a real browser with the model main.load_decide picks
(HARNESS_MODEL etc.); sites outside HARNESS_ALLOW_DOMAINS are refused.
With --apps or --fake the server also sends proactive suggestion cards (server/feed.py).
Every mode runs watches (server/watches.py: a page read on a schedule, new entries become a card);
in real mode a watched site must be in HARNESS_ALLOW_DOMAINS.
--apps runs the suggestions over Sam's world, a second copy of the apps with weeks of history.
Open the printed dev console address in a browser to try it all without the phone app.
The token comes from HARNESS_SERVER_TOKEN, or a new one is printed at start.

Network: by default the server listens on this computer only (127.0.0.1); nothing else on the Wi-Fi can reach it.
--lan opens it to the local network so a phone can connect. Then the token is the only lock, so it must be long
(32+ characters; a short HARNESS_SERVER_TOKEN is refused), and --tls CERT KEY is recommended so the token does not
cross the Wi-Fi in plain text.
--phone does all of that in one step: --lan with this laptop's own certificate and a kept token (server/pairing.py),
and a QR code to scan with the phone.
"""
import argparse
import os
import secrets
import socket
import time
from pathlib import Path


def lan_address() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("10.255.255.255", 1))  # no packet is sent; this only picks the outgoing interface
            return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"


MIN_LAN_TOKEN = 32
LOCAL = ("127.0.0.1", "localhost", "::1")


def network(args, env) -> tuple[str, str, list[str]]:
    """(host to listen on, token, warnings to print). Raises SystemExit for an unsafe setup."""
    lan = args.lan or args.host not in LOCAL
    host = ("0.0.0.0" if args.host in LOCAL else args.host) if lan else args.host
    token = env.get("HARNESS_SERVER_TOKEN") or secrets.token_urlsafe(32)
    if lan and len(token) < MIN_LAN_TOKEN:
        raise SystemExit(f"--lan needs a token of {MIN_LAN_TOKEN}+ characters: unset HARNESS_SERVER_TOKEN for a new one, "
                         "or set a longer one.")
    warnings = []
    if lan:
        warnings.append("Open to the local network: anyone on this Wi-Fi with the token can drive this browser.")
        if not args.tls:
            warnings.append("No --tls: the token crosses the Wi-Fi in plain text. Use only on a network you trust.")
    return host, token, warnings


def _daily_prune(hub, data) -> None:
    import threading

    import retention

    def loop():
        while True:
            time.sleep(24 * 3600)
            retention.forget(hub, retention.prune(data)["task_ids"])
    threading.Thread(target=loop, daemon=True, name="prune").start()


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="python -m server")
    parser.add_argument("--fake", action="store_true", help="made-up tasks: no browser, no model")
    parser.add_argument("--host", default="127.0.0.1", help="where to listen (default: this computer only)")
    parser.add_argument("--lan", action="store_true", help="open to the local network so a phone can connect")
    parser.add_argument("--tls", nargs=2, metavar=("CERT", "KEY"), help="serve https/wss with this certificate and key")
    parser.add_argument("--phone", action="store_true",
                        help="one step for a phone on this Wi-Fi: encrypted (this laptop's own certificate), QR code to pair")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data", default="runs/server")
    parser.add_argument("--headed", action="store_true", help="show the browser window")
    parser.add_argument("--apps", action="store_true", help="sandbox: local Shop and Webmail apps, preset tasks, checks")
    parser.add_argument("--apps-port", type=int, default=0, help="port of the local apps (default: any free port)")
    parser.add_argument("--hands", choices=("gui", "api"), default="gui",
                        help="with --apps: an accepted suggestion is done in the browser (gui) or through the apps' API")
    parser.add_argument("--gen", action="store_true", help="with --apps: also offer the tasks taskgen.py wrote as presets")
    parser.add_argument("--files", help="the office specialist's folder (default: DATA/files); originals are never written")
    parser.add_argument("--policy", choices=("model", "scripted"), help="scripted plays the sandbox presets without a model")
    args = parser.parse_args(argv)
    os.environ.setdefault("HARNESS_MAX_STEPS", "40")  # the guard's ceiling; each task's budget is HARNESS_TASK_STEPS

    import uvicorn

    from server.app import create_app
    from server.hub import Hub
    data = Path(args.data)
    env, pair = os.environ, None
    if args.phone:  # --lan, plus a kept certificate and token, so the phone pairs once
        from server import pairing
        if args.tls:
            parser.error("--phone makes its own certificate: leave out --tls")
        args.lan = True
        env = dict(os.environ, HARNESS_SERVER_TOKEN=pairing.token(data / "tls", os.environ))
        pair = pairing.ensure(data / "tls", pairing.addresses(lan_address()))
        args.tls = (str(pair.cert), str(pair.key))
    host, token, warnings = network(args, env)
    import retention
    pruned = retention.prune(data)  # old screenshots, logs and finished tasks (HARNESS_KEEP_DAYS, default 14)
    hub = Hub(data)
    sandbox, presets, feed = None, [], None
    if args.fake:
        from server.fake import PRESETS, FakeRunner
        from server.feed import FakeFeed
        runner = FakeRunner(hub)
        mode, presets, feed = "fake", PRESETS, FakeFeed(hub, runner.submit)
    else:
        from server.runner import RealRunner
        policy, demo = None, None
        if args.apps:
            from server.sandbox import Sandbox, ScriptedPolicy
            sandbox = Sandbox(args.apps_port, generated=args.gen)
            presets = sandbox.presets()
            from server.handoff_demo import HandoffDemo
            demo = HandoffDemo(sandbox, Path(args.files or data / "files"))
            presets = demo.presets() + presets
            hosts = os.environ.get("HARNESS_ALLOW_DOMAINS", "127.0.0.1,localhost")
            if "127.0.0.1" not in hosts.split(","):
                os.environ["HARNESS_ALLOW_DOMAINS"] = hosts + ",127.0.0.1"  # the sandbox apps must stay reachable
            from server.feed import ProactiveFeed
            feed = ProactiveFeed(hub, data / "proactive.jsonl", hands=args.hands)
            if (args.policy or "scripted") == "scripted":
                policy = ScriptedPolicy(sandbox, feed)
        elif args.policy == "scripted":
            parser.error("--policy scripted needs --apps: it only plays the sandbox presets")
        sites = [site for site in (feed, demo) if site]
        runner = RealRunner(hub, data, policy=policy, headless=not args.headed, sandbox=sandbox, sites=sites, files_dir=args.files)
        if feed:
            feed.submit = runner.submit  # an accepted card becomes a browser task
        mode = "sandbox" if args.apps else "real"
    from server.watches import WatchService
    if not feed:
        hub.open_feed()  # no suggestion cards in real mode, but watch cards need the stream
    watches = WatchService(hub, runner.submit, data / "watches.json")
    shown, web, ws = lan_address() if host == "0.0.0.0" else host, "https" if args.tls else "http", "wss" if args.tls else "ws"
    print(f"agent-base server ({mode}) on {web}://{shown}:{args.port}")
    print(f"  Dev console: {web}://{shown}:{args.port}/dev#token={token}")
    print(f"  WebSocket: {ws}://{shown}:{args.port}/ws?token={token}")
    for line in warnings:
        print(f"  Warning: {line}")
    days = retention.keep_days()
    removed = f"; removed {pruned['tasks']} old tasks and {pruned['screenshots']} screenshots" if any(pruned.values()) else ""
    print(f"  History: kept {days} days{removed} (HARNESS_KEEP_DAYS)" if days else "  History: kept forever (HARNESS_KEEP_DAYS=0)")
    _daily_prune(hub, data)
    if mode != "fake":
        print(f"  Office files: {runner.files_dir} (the office specialist opens only files in this folder)")
    if sandbox:
        print(f"  Local apps: {sandbox.base}/shop and {sandbox.base}/mail ({len(presets)} preset tasks)")
        print(f"  Sam's world (proactive suggestions): {feed.info()['mail']} and {feed.info()['shop']}")
    if pair:
        print(f"  Phone: scan this with the phone's camera (same Wi-Fi). Link: {pairing.link(shown, args.port, token, pair.pin)}")
        pairing.show(pairing.link(shown, args.port, token, pair.pin), data / "tls")
        print("  The phone warns once that it does not know this certificate: it is this laptop's own. Check that its")
        print(f"  SHA-256 fingerprint is {pair.fingerprint}")
        print("  then continue (Advanced, then Proceed)." + (" A new certificate was made this start." if pair.renewed else ""))
    elif "HARNESS_SERVER_TOKEN" not in os.environ:
        print("  (new token each start; set HARNESS_SERVER_TOKEN to keep one)")
    try:
        tls = {"ssl_certfile": args.tls[0], "ssl_keyfile": args.tls[1]} if args.tls else {}
        uvicorn.run(create_app(hub, runner, token, mode, presets, feed, watches), host=host, port=args.port, log_level="warning",
                    **tls)
    finally:
        watches.close()
        runner.close()
        if feed:
            feed.close()
        if sandbox:
            sandbox.close()


if __name__ == "__main__":
    main()
