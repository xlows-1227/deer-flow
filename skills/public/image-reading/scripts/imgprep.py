#!/usr/bin/env python3
"""Deterministic image preparation for the image-reading skill.

Subcommands:
    info    Print dimensions, format, byte size and view_image limit flags.
    latest  Print the newest image file(s) inside a directory.
    resize  Downscale so the long side fits --max-side, re-encode to jpg/png.
    crop    Slice one image into --rows x --cols tiles (with optional overlap).

Only the Python standard library and Pillow are used. Pillow is preinstalled in
the DeerFlow sandbox image (docker/sandbox/requirements-base.txt), so these
commands work without any install step.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageOps

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_VIEW_BYTES = 20 * 1024 * 1024


def _open(path: Path) -> Image.Image:
    image = Image.open(path)
    # Web/phone photos often carry an EXIF orientation tag. Applying it keeps
    # the model from reading a rotated image.
    return ImageOps.exif_transpose(image)


def cmd_info(args: argparse.Namespace) -> int:
    for raw in args.paths:
        path = Path(raw)
        if not path.exists():
            print(f"{raw}\tMISSING")
            continue
        if not path.is_file():
            print(f"{raw}\tNOT_A_FILE")
            continue
        size = path.stat().st_size
        try:
            with Image.open(path) as image:
                width, height = image.size
                image_format = image.format or "?"
                mode = image.mode
        except Exception as exc:  # noqa: BLE001 - report, never crash the batch
            print(f"{raw}\tUNREADABLE\t{type(exc).__name__}: {exc}")
            continue
        flags = []
        if path.suffix.lower() not in IMAGE_EXTENSIONS:
            flags.append("extension_not_viewable")
        if size > MAX_VIEW_BYTES:
            flags.append("over_20MB")
        print(f"{raw}\t{width}x{height}\t{image_format}\t{mode}\t{size} bytes\t{','.join(flags) or 'ok'}")
    return 0


def cmd_latest(args: argparse.Namespace) -> int:
    root = Path(args.dir)
    if not root.is_dir():
        print(f"Directory not found: {root}", file=sys.stderr)
        return 2
    candidates = [p for p in root.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS]
    if not candidates:
        print(f"No image file in {root}")
        return 1
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for path in candidates[: args.limit]:
        print(f"{path}\t{path.stat().st_size} bytes\tmtime={int(path.stat().st_mtime)}")
    return 0


def _save_any(image: Image.Image, dst: Path, quality: int) -> None:
    suffix = dst.suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        if image.mode not in {"RGB", "L"}:
            background = Image.new("RGB", image.size, (255, 255, 255))
            background.paste(image, mask=image.split()[-1] if image.mode in {"RGBA", "LA"} else None)
            image = background
        image.save(dst, "JPEG", quality=quality, optimize=True)
    elif suffix == ".webp":
        image.save(dst, "WEBP", quality=quality, method=6)
    else:
        if image.mode not in {"RGB", "RGBA", "L", "LA"}:
            image = image.convert("RGB")
        image.save(dst, "PNG", optimize=True)


def _fit(image: Image.Image, max_side: int) -> Image.Image:
    width, height = image.size
    longest = max(width, height)
    if longest <= max_side:
        return image
    scale = max_side / longest
    return image.resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.LANCZOS)


def cmd_resize(args: argparse.Namespace) -> int:
    src = Path(args.src)
    dst = Path(args.dst)
    if not src.is_file():
        print(f"Source not found: {src}", file=sys.stderr)
        return 2
    dst.parent.mkdir(parents=True, exist_ok=True)
    before = src.stat().st_size
    with _open(src) as image:
        width, height = image.size
        fitted = _fit(image, args.max_side)
        _save_any(fitted, dst, args.quality)
        print(f"{src}\t{width}x{height}\t{before} bytes")
        print(f"{dst}\t{fitted.size[0]}x{fitted.size[1]}\t{dst.stat().st_size} bytes")
    return 0


def cmd_crop(args: argparse.Namespace) -> int:
    src = Path(args.src)
    if not src.is_file():
        print(f"Source not found: {src}", file=sys.stderr)
        return 2
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    with _open(src) as image:
        width, height = image.size
        tile_w = width / args.cols
        tile_h = height / args.rows
        overlap_x = tile_w * args.overlap
        overlap_y = tile_h * args.overlap
        print(f"source\t{width}x{height}\ttiles={args.rows}x{args.cols}")
        for row in range(args.rows):
            for col in range(args.cols):
                left = max(0, int(col * tile_w - overlap_x))
                upper = max(0, int(row * tile_h - overlap_y))
                right = min(width, int((col + 1) * tile_w + overlap_x))
                lower = min(height, int((row + 1) * tile_h + overlap_y))
                tile = _fit(image.crop((left, upper, right, lower)), args.max_side)
                dst = outdir / f"{src.stem}-r{row + 1}c{col + 1}.{args.ext}"
                _save_any(tile, dst, args.quality)
                print(f"{dst}\t{tile.size[0]}x{tile.size[1]}\t{dst.stat().st_size} bytes")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Prepare images for view_image without guesswork.")
    sub = parser.add_subparsers(dest="command", required=True)

    info = sub.add_parser("info", help="print dimensions/format/size and limit flags")
    info.add_argument("paths", nargs="+")
    info.set_defaults(func=cmd_info)

    latest = sub.add_parser("latest", help="print the newest image file(s) in a directory")
    latest.add_argument("dir")
    latest.add_argument("--limit", type=int, default=3)
    latest.set_defaults(func=cmd_latest)

    resize = sub.add_parser("resize", help="downscale so the long side fits --max-side")
    resize.add_argument("src")
    resize.add_argument("dst")
    resize.add_argument("--max-side", type=int, default=1280)
    resize.add_argument("--quality", type=int, default=85)
    resize.set_defaults(func=cmd_resize)

    crop = sub.add_parser("crop", help="slice an image into tiles")
    crop.add_argument("src")
    crop.add_argument("outdir")
    crop.add_argument("--rows", type=int, default=1)
    crop.add_argument("--cols", type=int, default=2)
    crop.add_argument("--overlap", type=float, default=0.05)
    crop.add_argument("--max-side", type=int, default=1280)
    crop.add_argument("--quality", type=int, default=85)
    crop.add_argument("--ext", default="jpg")
    crop.set_defaults(func=cmd_crop)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
