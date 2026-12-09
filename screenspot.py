"""ScreenSpot-v2 grounding runner (scaffold). Nothing is downloaded on import.

    python screenspot.py --download            # 3 annotation JSONs, ~300 KB
    python screenspot.py --download --images   # plus the 1.33 GB image zip
    python screenspot.py --predictor center --split web --limit 50

Each sample is (screenshot, instruction, target bbox). A predictor returns
one (x, y) point in screenshot pixels; the score is click-in-bbox accuracy,
reported per split and per data_type (text / icon). ScreenSpot-v2 bboxes are
[x, y, width, height] (checked against screenspot_web_v2.json, 2026-12-08).
Only the "center" sanity baseline ships; add a model by registering a
function in PREDICTORS. No score is claimed until a real predictor is run.
Source: https://huggingface.co/datasets/OS-Copilot/ScreenSpot-v2
"""
import argparse
import json
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

import config

BASE = "https://huggingface.co/datasets/OS-Copilot/ScreenSpot-v2/resolve/main/"
SPLITS = ("desktop", "mobile", "web")
DATA = config.ROOT / "data" / "screenspot_v2"


def download(images: bool = False, dest: Path = DATA) -> list[Path]:
    dest.mkdir(parents=True, exist_ok=True)
    names = [f"screenspot_{split}_v2.json" for split in SPLITS] + (["screenspotv2_image.zip"] if images else [])
    got = []
    for name in names:
        path = dest / name
        if not path.exists():
            urllib.request.urlretrieve(BASE + name + "?download=true", path)
        got.append(path)
    if images and not (dest / "images").exists():
        with zipfile.ZipFile(dest / "screenspotv2_image.zip") as archive:
            archive.extractall(dest / "images")
    return got


def load(split: str, dest: Path = DATA) -> list[dict]:
    rows = json.loads((dest / f"screenspot_{split}_v2.json").read_text(encoding="utf-8"))
    return [{**row, "split": split} for row in rows]


def hit(point, bbox) -> bool:
    x, y = point
    left, top, width, height = bbox
    return left <= x <= left + width and top <= y <= top + height


def score(samples, predict: Callable) -> dict:
    """predict(sample) -> (x, y) or None. Returns accuracy overall and by group."""
    groups: dict[str, list[int]] = {}
    for sample in samples:
        point = predict(sample)
        ok = int(point is not None and hit(point, sample["bbox"]))
        for key in ("all", sample.get("split", "?"), f"{sample.get('split', '?')}/{sample.get('data_type', '?')}"):
            groups.setdefault(key, []).append(ok)
    return {key: {"n": len(vals), "accuracy": round(sum(vals) / len(vals), 4)} for key, vals in sorted(groups.items())}


def _image(sample, dest: Path = DATA) -> Path:
    found = list((dest / "images").rglob(sample["img_filename"]))
    if not found:
        raise FileNotFoundError(f"{sample['img_filename']}: run with --download --images first")
    return found[0]


def center(sample):
    from PIL import Image
    with Image.open(_image(sample)) as image:
        return image.width / 2, image.height / 2


PREDICTORS: dict[str, Callable] = {"center": center}


def main():
    parser = argparse.ArgumentParser(description="ScreenSpot-v2 click-in-bbox accuracy")
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--images", action="store_true", help="also fetch the 1.33 GB image zip")
    parser.add_argument("--predictor", choices=sorted(PREDICTORS))
    parser.add_argument("--split", choices=SPLITS + ("all",), default="all")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    if args.download:
        print(*download(args.images), sep="\n")
    if args.predictor:
        samples = [row for split in (SPLITS if args.split == "all" else (args.split,)) for row in load(split)]
        samples = samples[: args.limit] if args.limit else samples
        print(json.dumps({"predictor": args.predictor, "result": score(samples, PREDICTORS[args.predictor])}, indent=2))


if __name__ == "__main__":
    main()
