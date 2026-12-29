#!/usr/bin/env python3
"""Deterministic OCR fallback for models without vision support.

Two subcommands:
    check  Print what OCR backends are actually available. Never installs anything.
    run    Run the best available backend and print the extracted text.

Backend priority:
    1. rapidocr_onnxruntime            -- the only backend preinstalled in the image;
                                          models ship inside the wheel (no runtime download)
    2. tesseract binary (CLI)          -- NOT preinstalled; only usable when the binary
                                          already exists, and only via an explicit
                                          `--backend tesseract`
    3. pytesseract importable but no tesseract binary -> reported as unusable

The enhanced sandbox image (`deer-flow-sandbox:enhanced`, built from
docker/sandbox) bakes rapidocr_onnxruntime in, so the normal path imports an
already-present package and never touches the network.

When the package is missing the script fails fast with an actionable message —
it does NOT try to download by default, because a runtime `pip install` inside
the sandbox is exactly the failure mode that used to time out. Runtime install is
an explicit opt-in only (`--allow-install` or DEERFLOW_OCR_ALLOW_INSTALL=1).

Nothing here downloads model weights, and nothing installs packages unless that
opt-in switch is set.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

# Must match docker/sandbox/requirements-enhanced.txt and SKILL.md.
RAPIDOCR_PIN = "rapidocr-onnxruntime==1.4.4"
# Opt-in switch: runtime download is disabled unless this is explicitly set.
INSTALL_ENV = "DEERFLOW_OCR_ALLOW_INSTALL"
INSTALL_TIMEOUT_SECONDS = 900


def _install_allowed(args: argparse.Namespace) -> bool:
    if getattr(args, "allow_install", False):
        return True
    return os.environ.get(INSTALL_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def _rapidocr_hint(include_install: bool = False) -> str:
    """Conclusion-only message for the not-preinstalled case (no install attempted).

    Default output deliberately names no install command and no image tag: an
    actionable "run this next" line gets copied by the model as if it were the
    task. The install path is only shown when runtime install was explicitly
    opted into (or the caller asked for verbose diagnostics).
    """
    summary = (
        "rapidocr_onnxruntime is not preinstalled in this sandbox image. "
        "Do not install packages, switch backends, or convert the image to ASCII/character art to "
        "guess at the text; take the no-OCR path instead (vision-capable model, clearer image, or "
        "the pasted text)."
    )
    if not include_install:
        return summary
    return (
        summary
        + f" (diagnostics: runtime install is opt-in only, --allow-install or {INSTALL_ENV}=1, "
        f"which runs `python -m pip install {RAPIDOCR_PIN}`; it needs network and may take minutes. "
        "The supported fix is the enhanced image deer-flow-sandbox:enhanced, which preinstalls the wheel.)"
    )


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


def _probe_rapidocr() -> tuple[bool, str | None, str | None]:
    """Real import probe: (available, module_path, import_error).

    A package can be present on disk yet fail to import (broken wheel, ABI
    mismatch), so presence alone is not enough to claim "preinstalled".
    """
    if importlib.util.find_spec("rapidocr_onnxruntime") is None:
        return False, None, None
    try:
        module = importlib.import_module("rapidocr_onnxruntime")
    except Exception as exc:  # noqa: BLE001 - probe must not explode
        return False, None, f"{type(exc).__name__}: {exc}"
    return True, getattr(module, "__file__", None), None


def detect() -> dict[str, object]:
    found: dict[str, object] = {}

    exe = shutil.which("tesseract")
    found["tesseract_binary"] = exe
    found["tesseract_version"] = _tesseract_version(exe) if exe else None
    found["tesseract_langs"] = _tesseract_langs(exe) if exe else []

    for module in ("pytesseract", "paddleocr", "easyocr", "PIL"):
        found[module] = importlib.util.find_spec(module) is not None

    available, path, error = _probe_rapidocr()
    found["rapidocr_onnxruntime"] = available
    found["rapidocr_path"] = path
    found["rapidocr_error"] = error
    return found


def _recommended(found: dict[str, object]) -> str:
    # rapidocr first: it is the only backend the image ships. tesseract only
    # counts when the binary is already there (never the case in the image).
    if found.get("rapidocr_onnxruntime"):
        return "rapidocr"
    if found.get("tesseract_binary"):
        return "tesseract"
    return "none"


def cmd_check(args: argparse.Namespace) -> int:
    found = detect()
    # The first line is what the model copies, so it must be the verdict.
    print(f"recommended_backend={_recommended(found)}")
    if found["rapidocr_onnxruntime"]:
        print(f"rapidocr_source=preinstalled path={found['rapidocr_path']}")
    elif found["rapidocr_error"]:
        print(f"rapidocr_source=broken error={found['rapidocr_error']}")
    else:
        print(f"rapidocr_source=missing next={_rapidocr_hint()}")
    print(f"install_allowed={'yes' if _install_allowed(args) else 'no'} (env {INSTALL_ENV}=1 or --allow-install)")
    if _install_allowed(args) or getattr(args, "verbose", False):
        print(f"install_hint={_rapidocr_hint(include_install=True)}")
    for module in ("pytesseract", "rapidocr_onnxruntime", "paddleocr", "easyocr", "PIL"):
        print(f"module_{module}={'yes' if found[module] else 'no'}")
    print(f"tesseract_binary={found['tesseract_binary'] or 'none'}")
    if found["tesseract_binary"]:
        print(f"tesseract_version={found['tesseract_version']}")
        print(f"tesseract_langs={','.join(found['tesseract_langs']) or 'none'}")
    if found["pytesseract"] and not found["tesseract_binary"]:
        print("note=pytesseract module present but unusable (tesseract binary missing)")
    return 0


def _install_rapidocr() -> None:
    """Explicit opt-in only: the old runtime download path, bounded by a timeout."""
    cmd = [sys.executable, "-m", "pip", "install", "--no-input", "--timeout", "60", RAPIDOCR_PIN]
    print(
        f"installing={RAPIDOCR_PIN} (runtime install explicitly enabled; needs network, may time out)",
        file=sys.stderr,
    )
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=INSTALL_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"pip install timed out after {INSTALL_TIMEOUT_SECONDS}s") from exc
    if result.returncode != 0:
        tail = (result.stderr or result.stdout or "").strip().splitlines()[-1:]
        raise RuntimeError(f"pip install failed with exit {result.returncode}: {' '.join(tail)[:300]}")


def _run_tesseract(image: Path, lang: str | None) -> str:
    exe = shutil.which("tesseract")
    if not exe:
        raise RuntimeError(
            "tesseract binary is not present in this image and tesseract is never preinstalled here; "
            "do not apt-get install it. Use the rapidocr backend or the no-OCR path."
        )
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
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as exc:
        # Preinstalled lookup failed -> caller must use the documented fallback.
        raise RuntimeError(f"{_rapidocr_hint()} (import error: {exc})") from exc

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

    # Preinstalled hit -> straight to OCR; the install branch is never entered.
    if backend != "tesseract" and not found["rapidocr_onnxruntime"]:
        if not _install_allowed(args):
            # Fast fail (no network attempt) with a fixable message.
            print(f"OCR unavailable: {_rapidocr_hint()}", file=sys.stderr)
            return 3
        try:
            _install_rapidocr()
        except Exception as exc:  # noqa: BLE001 - single attempt, no retry loop
            print(f"OCR unavailable: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 4
        found = detect()
        if args.backend == "auto":
            backend = _recommended(found)
        if backend != "tesseract" and not found["rapidocr_onnxruntime"]:
            print(f"OCR unavailable after runtime install attempt: {_rapidocr_hint()}", file=sys.stderr)
            return 4

    if backend == "none":
        print(f"OCR unavailable: {_rapidocr_hint()}", file=sys.stderr)
        return 3

    if backend == "rapidocr":
        # Preinstalled packages are used as-is; nothing is installed at runtime.
        preinstalled = "yes" if found["rapidocr_onnxruntime"] else "no"
        print(f"rapidocr_preinstalled={preinstalled}")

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
    check.add_argument(
        "--allow-install",
        action="store_true",
        help=f"report the install switch as enabled (same as {INSTALL_ENV}=1); never installs here",
    )
    check.add_argument(
        "--verbose",
        action="store_true",
        help="also print the opt-in runtime install command (hidden from the default report)",
    )
    check.set_defaults(func=cmd_check)

    run = sub.add_parser("run", help="extract text from one image")
    run.add_argument("image")
    run.add_argument("--backend", default="auto", choices=["auto", "tesseract", "rapidocr"])
    run.add_argument("--lang", default="chi_sim+eng", help="tesseract language codes, e.g. chi_sim+eng")
    run.add_argument("--out", default=None, help="optional .txt output path")
    run.add_argument(
        "--allow-install",
        action="store_true",
        help=f"opt in to a runtime pip install when OCR is not preinstalled (or set {INSTALL_ENV}=1)",
    )
    run.set_defaults(func=cmd_run)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
