#!/usr/bin/env python3
"""Deterministic OCR fallback for models without vision support.

Two subcommands:
    check  Print what OCR backends are actually available. Never installs anything.
    run    Run the best available backend and print the extracted text.

Backend priority (preinstalled first):
    1. tesseract binary (CLI)          -- no Python dependency needed
    2. rapidocr_onnxruntime            -- models ship inside the wheel (no runtime download)
    3. pytesseract importable but no tesseract binary -> reported as unusable

Nothing here downloads model weights, and nothing installs packages. Installation
is a separate, single, pinned command documented in SKILL.md.
"""

from __future__ import annotations

import argparse
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path


def _tesseract_langs(exe: str) -> list[str]:
    try:
        out = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, timeout=30)
    except Exception:  # noqa: BLE001 - probing must not fail the run
        return []
    langs = []
    for line in out.stdout.splitlines():
        line = line.strip()
        if not line or line.startswith("List of available"):
            continue
        langs.append(line)
    return langs


def _tesseract_version(exe: str) -> str:
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30)
    except Exception:  # noqa: BLE001
        return "?"
    return (out.stdout or out.stderr).splitlines()[0].strip() if (out.stdout or out.stderr) else "?"


def detect() -> dict[str, object]:
    found: dict[str, object] = {}

    exe = shutil.which("tesseract")
    found["tesseract_binary"] = exe
    found["tesseract_version"] = _tesseract_version(exe) if exe else None
    found["tesseract_langs"] = _tesseract_langs(exe) if exe else []

    for module in ("pytesseract", "rapidocr_onnxruntime", "paddleocr", "easyocr", "PIL"):
        found[module] = importlib.util.find_spec(module) is not None
    return found


def _recommended(found: dict[str, object]) -> str:
    if found.get("tesseract_binary"):
        return "tesseract"
    if found.get("rapidocr_onnxruntime"):
        return "rapidocr"
    return "none"


def cmd_check(_args: argparse.Namespace) -> int:
    found = detect()
    print(f"tesseract_binary={found['tesseract_binary'] or 'none'}")
    if found["tesseract_binary"]:
        print(f"tesseract_version={found['tesseract_version']}")
        print(f"tesseract_langs={','.join(found['tesseract_langs']) or 'none'}")
    for module in ("pytesseract", "rapidocr_onnxruntime", "paddleocr", "easyocr", "PIL"):
        print(f"module_{module}={'yes' if found[module] else 'no'}")
    if found["pytesseract"] and not found["tesseract_binary"]:
        print("note=pytesseract module present but unusable (tesseract binary missing)")
    print(f"recommended_backend={_recommended(found)}")
    return 0


def _run_tesseract(image: Path, lang: str | None) -> str:
    exe = shutil.which("tesseract")
    if not exe:
        raise RuntimeError("tesseract binary disappeared")
    available = _tesseract_langs(exe)
    chosen = ""
    if lang:
        wanted = [code for code in lang.split("+") if code in available]
        chosen = "+".join(wanted)
    if not chosen:
        chosen = "eng" if "eng" in available else (available[0] if available else "")
    command = [exe, str(image), "stdout"]
    if chosen:
        command += ["-l", chosen]
    result = subprocess.run(command, capture_output=True, text=True, timeout=300)
    if result.returncode != 0:
        raise RuntimeError(f"tesseract failed with exit {result.returncode}: {result.stderr.strip()[:500]}")
    return result.stdout


def _run_rapidocr(image: Path) -> str:
    from rapidocr_onnxruntime import RapidOCR

    engine = RapidOCR()
    result, _ = engine(str(image))
    if not result:
        return ""
    return "\n".join(str(item[1]) for item in result if len(item) > 1)


def cmd_run(args: argparse.Namespace) -> int:
    image = Path(args.image)
    if not image.is_file():
        print(f"Image not found: {image}", file=sys.stderr)
        return 2

    found = detect()
    backend = args.backend if args.backend != "auto" else _recommended(found)
    if backend == "none":
        print(
            "No OCR backend available. Run `python /mnt/skills/public/image-reading/scripts/ocr.py check` "
            "and follow the single install command in SKILL.md, or use the text-only path.",
            file=sys.stderr,
        )
        return 3

    try:
        if backend == "tesseract":
            text = _run_tesseract(image, args.lang)
        elif backend == "rapidocr":
            text = _run_rapidocr(image)
        else:
            print(f"Unsupported backend: {backend}", file=sys.stderr)
            return 2
    except Exception as exc:  # noqa: BLE001 - one clear failure, no retry loop
        print(f"OCR failed via {backend}: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 4

    text = text.strip()
    print(f"backend={backend} chars={len(text)}")
    print(text if text else "(no text detected)")
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
        print(f"written={out_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="OCR bridge for models without vision support.")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="report available OCR backends")
    check.set_defaults(func=cmd_check)

    run = sub.add_parser("run", help="extract text from one image")
    run.add_argument("image")
    run.add_argument("--backend", default="auto", choices=["auto", "tesseract", "rapidocr"])
    run.add_argument("--lang", default="chi_sim+eng", help="tesseract language codes, e.g. chi_sim+eng")
    run.add_argument("--out", default=None, help="optional .txt output path")
    run.set_defaults(func=cmd_run)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
