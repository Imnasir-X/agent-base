"""Entry point for one task. Picks the decide function from config.MODEL."""
import argparse

from agent_base import config
from agent_base.agent import run_episode
from agent_base.state import TaskState


def load_decide():
    if config.MODEL == "real":
        from agent_base.model_real import decide
        return decide
    if config.MODEL == "gemini":
        from agent_base.model_gemini import decide
        return decide
    if config.MODEL == "qwen":
        from agent_base.model_qwen import decide
        return decide
    if config.MODEL == "ollama":
        from agent_base.model_ollama import decide
        return decide
    if config.MODEL in ("local", "mai-ui"):
        from agent_base.model_local_vlm import decide
        return decide
    from agent_base.model_stub import decide
    return decide


def _browser():
    from playwright.sync_api import sync_playwright
    return sync_playwright()


def _server():
    from agent_base.eval_runner import serve
    return serve()


def capture_m0():
    """Open the local m0 fixture and save runs/m0.png. No live sites."""
    from agent_base.session import open_context
    config.ensure_dirs()
    httpd = _server()
    port = httpd.server_address[1]
    dest = config.RUN_DIR / "m0.png"
    with _browser() as playwright:
        context = open_context(playwright, True)
        page = context.new_page()
        page.goto(f"http://127.0.0.1:{port}/m0.html")
        page.wait_for_timeout(config.SETTLE_MS)
        page.screenshot(path=str(dest))
        context.close()
    httpd.shutdown()
    return dest


def run_task(fixture: str, task: str, max_steps: int = 5) -> dict:
    from agent_base.approver import approve
    from agent_base.ask_user import answer
    from agent_base.session import open_context
    from agent_base.vault import install
    import skills

    config.ensure_dirs()
    install()
    skills.install()
    httpd = _server()
    port = httpd.server_address[1]
    config.LOG_PATH = config.LOG_DIR / "task.jsonl"
    with _browser() as playwright:
        context = open_context(playwright, True)
        page = context.new_page()
        page.goto(f"http://127.0.0.1:{port}/{fixture}")
        state = TaskState(task, task, 0, [], [], None, config.MODEL, None)
        episode = run_episode(page, state, load_decide(), approve, max_steps, answer)
        episode["url"] = page.url
        context.close()
    httpd.shutdown()
    return episode


def main():
    parser = argparse.ArgumentParser(description="Run one local fixture task")
    parser.add_argument("--m0", action="store_true", help="Screenshot the local m0 fixture")
    parser.add_argument("--fixture", default="home.html")
    parser.add_argument("--task", default="Click About")
    parser.add_argument("--max-steps", type=int, default=config.MAX_STEPS)
    args = parser.parse_args()
    if args.m0:
        print(capture_m0())
        return
    print(run_task(args.fixture, args.task, args.max_steps))


if __name__ == "__main__":
    main()
