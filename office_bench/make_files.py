"""Write the seed files of the office benchmark. Deterministic: run again and the bytes are the same.

    python office_bench/make_files.py [--out FOLDER]
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

from seed_docx import DOCS  # noqa: E402
from seed_pptx import DECKS  # noqa: E402
from seed_text import TEXTS  # noqa: E402
from seed_util import normalize  # noqa: E402
from seed_xlsx import BOOKS  # noqa: E402


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Generate the office benchmark files.")
    parser.add_argument("--out", default=str(HERE / "files"))
    out = Path(parser.parse_args(argv).out)
    out.mkdir(parents=True, exist_ok=True)
    for name, build in {**DOCS, **BOOKS, **DECKS}.items():
        path = out / name
        build().save(path)
        normalize(path)
        print(path.name)
    for name, text in TEXTS.items():
        (out / name).write_text(text, encoding="utf-8", newline="\n")
        print(name)


if __name__ == "__main__":
    main()
