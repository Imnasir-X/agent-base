"""python -m server [--fake] [--host 0.0.0.0] [--port 8765] [--data runs/server] [--headed]

--fake plays made-up tasks (no browser, no model), for building the app.
Without it, tasks run in a real browser with the model main.load_decide picks
(HARNESS_POLICY etc.); sites outside HARNESS_ALLOW_DOMAINS are refused.
The token comes from HARNESS_SERVER_TOKEN, or a new one is printed at start.
"""
import argparse
import os
import secrets
import socket
from pathlib import Path


def lan_address() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("10.255.255.255", 1))  # no packet is sent; this only picks the outgoing interface
            return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="python -m server")
    parser.add_argument("--fake", action="store_true", help="made-up tasks: no browser, no model")
    parser.add_argument("--host", default="0.0.0.0", help="0.0.0.0 lets a phone on the same Wi-Fi connect")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data", default="runs/server")
    parser.add_argument("--headed", action="store_true", help="show the browser window")
    args = parser.parse_args(argv)
    os.environ.setdefault("HARNESS_MAX_STEPS", "40")  # the guard's ceiling; each task's budget is HARNESS_TASK_STEPS

    import uvicorn

    from server.app import create_app
    from server.hub import Hub
    token = os.environ.get("HARNESS_SERVER_TOKEN") or secrets.token_urlsafe(16)
    data = Path(args.data)
    hub = Hub(data)
    if args.fake:
        from server.fake import FakeRunner
        runner, mode = FakeRunner(hub), "fake"
    else:
        from server.runner import RealRunner
        runner, mode = RealRunner(hub, data, headless=not args.headed), "real"
    shown = lan_address() if args.host == "0.0.0.0" else args.host
    print(f"agent-base server ({mode}) on http://{shown}:{args.port}")
    print(f"  WebSocket: ws://{shown}:{args.port}/ws?token={token}")
    if "HARNESS_SERVER_TOKEN" not in os.environ:
        print("  (new token each start; set HARNESS_SERVER_TOKEN to keep one)")
    try:
        uvicorn.run(create_app(hub, runner, token, mode), host=args.host, port=args.port, log_level="warning")
    finally:
        runner.close()


if __name__ == "__main__":
    main()
