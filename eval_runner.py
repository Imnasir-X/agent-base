from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from agent_base.eval_runner import _guard, local_url, main, run_eval, serve


if __name__ == "__main__":
    main()
