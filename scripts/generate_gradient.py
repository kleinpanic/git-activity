#!/usr/bin/env python3
"""Generate backdated commits to draw patterns on the GitHub contribution graph.

Three modes:
  gradient  Linear ramp from N_min to N_max commits per day across the date range.
            Default mode. Reproduces the current 365-day gradient.
  text      Render a string in the 5x7 bitmap font across the graph.
            Example: --text "KLEIN"
  draw      Load a PNG and place it on the graph (Pillow required).
            Example: --image path/to/drawing.png

Modes produce a Plan (date -> commit_count). The plan is capped to
--max-per-day commits (default 12) and materialized into backdated git
commits with --apply. Without --apply the script runs in dry-run mode and
prints what *would* happen.

Safety: the script does NOT create an initial repo commit. The repo is
expected to already be a git repo with a README. To create a fresh repo,
run `git init && git commit --allow-empty -m init` first.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _commits import EMAIL, Plan, cap_counts, materialize, run_git
from font_5x7 import HEIGHT, render_text
from font_5x7 import SUPPORTED as FONT_SUPPORTED

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ────────────────────────────── mode builders ──────────────────────────────

# Saturday's weekday() value (Mon=0..Sun=6). Used to offset any date to
# the Saturday at the end of its week.
_SATURDAY_WEEKDAY = 5


def _days_to_saturday(d: date) -> int:
    """Days from d to the Saturday at the end of d's week (0..6)."""
    return (_SATURDAY_WEEKDAY - d.weekday()) % 7


def plan_gradient(args: argparse.Namespace) -> Plan:
    """Linear ramp from N_min to N_max across the date range.

    Single-day range (--end == --start) is allowed and treated as the
    endpoint of the ramp: t = 1.0 -> max_commits. This makes
    `--start 2024-06-15 --end 2024-06-15` produce one day with max commits.
    """
    counts: dict[date, int] = {}
    span = (args.end - args.start).days
    if span < 0:
        raise SystemExit("gradient: --end must be on or after --start")
    curve = getattr(args, 'curve', 1.0)
    if curve <= 0:
        raise SystemExit("gradient: --curve must be > 0")
    for i in range(span + 1):
        t = 1.0 if span == 0 else i / span  # 0..1, or 1.0 for single-day
        n = round(args.min_commits + (args.max_commits - args.min_commits) * t**curve)
        counts[args.start + timedelta(days=i)] = n
    return Plan(counts=counts, start=args.start, end=args.end)


def _week_sunday(d: date) -> date:
    """The Sunday that starts d's week on the contribution graph."""
    return d - timedelta(days=(d.weekday() + 1) % 7)


def _place_bitmap(rows: list[str], start: date, end: date) -> dict[date, int]:
    """Map a 7-row bitmap onto the contribution graph.

    The graph is laid out with one column per week and one row per weekday
    (row 0 = Sunday .. row 6 = Saturday), so bitmap column `c`, row `r`
    lands on `first_sunday + 7*c + r`. Each lit pixel ('1') becomes one
    commit on its day.

    The rightmost column is the week containing `end` (so its last row is
    that week's Saturday). If the bitmap is too wide for that and would
    start before `start`, it slides right so the leftmost column is the
    first full week on or after `start`, and the right side may then run
    past `end` (the caller can move --end).
    """
    width = len(rows[0])
    first_sunday = _week_sunday(end) - timedelta(weeks=width - 1)
    if first_sunday < start:
        first_sunday = _week_sunday(start + timedelta(days=6))

    counts: dict[date, int] = {}
    for col in range(width):
        for row in range(HEIGHT):
            if rows[row][col] == "1":
                counts[first_sunday + timedelta(days=7 * col + row)] = 1
    return counts


def plan_text(args: argparse.Namespace) -> Plan:
    """Render `text` in the 5x7 font and place it on the graph.

    Each font column is one week and each font row one weekday (Sun..Sat),
    so the letters read on the graph the way they look in the font. Each
    lit pixel becomes one commit. The text's right edge ends on the
    Saturday of the week containing --end (see `_place_bitmap`).
    """
    if not args.text:
        raise SystemExit("text mode: --text is required")
    bad = sorted({c for c in args.text if c not in FONT_SUPPORTED})
    if bad:
        raise SystemExit(
            f"text mode: unsupported characters (use A-Z, 0-9, space): {bad!r}"
        )

    rows = render_text(args.text)  # list of 7 strings
    if not rows[0]:
        raise SystemExit("text mode: empty text")

    counts = _place_bitmap(rows, args.start, args.end)
    if not counts:  # e.g. text was only spaces
        return Plan(counts={}, start=args.start, end=args.end)
    return Plan(counts=counts, start=min(counts), end=max(counts))


def plan_draw(args: argparse.Namespace) -> Plan:
    """Load a 7-px-tall image; each dark, opaque pixel is one commit.

    Image columns are weeks and rows are weekdays (Sun..Sat), placed the
    same way as text mode (see `_place_bitmap`).
    """
    if not args.image:
        raise SystemExit("draw mode: --image is required")
    try:
        from PIL import Image
    except ImportError as e:
        raise SystemExit(
            "draw mode requires Pillow. Install with: pip install Pillow"
        ) from e

    with Image.open(args.image) as src:
        img = src.convert("RGBA")
    # GitHub graph is 7 rows tall. Width = weeks; we leave width = image
    # width as given. Caller can resize the image to fit the desired span.
    w, h = img.size
    if h != HEIGHT:
        raise SystemExit(
            f"draw mode: image must be exactly 7 pixels tall (got {h}). "
            "Resize the image so height == 7 before passing."
        )

    rows: list[str] = []
    for y in range(HEIGHT):  # rows are Sun..Sat
        row = ""
        for x in range(w):
            r, g, b, a = img.getpixel((x, y))
            # Treat pixels with alpha > 128 and brightness < 128 as lit.
            row += "1" if a > 128 and (r + g + b) / 3 < 128 else "0"
        rows.append(row)

    counts = _place_bitmap(rows, args.start, args.end)
    # All-white / transparent image -> no lit pixels. Return an empty
    # plan anchored on the requested window instead of crashing on
    # min(counts).
    if not counts:
        return Plan(counts={}, start=args.start, end=args.end)
    return Plan(counts=counts, start=min(counts), end=max(counts))


# ────────────────────────────── preview ──────────────────────────────


def preview_plan(plan: Plan) -> None:
    """Print a 7-row ASCII rendering of the plan so the user can eyeball it.

    One column per week, rows Sun..Sat (GitHub's contribution-graph
    layout). Days with commits show '#', days without show '.'.
    """
    if not plan.counts:
        print("  (plan is empty)")
        return
    first = _week_sunday(plan.start)
    weeks = (_week_sunday(plan.end) - first).days // 7 + 1
    grid: list[list[str]] = [["." for _ in range(weeks)] for _ in range(HEIGHT)]
    for d, n in plan.counts.items():
        if n:
            offset = (d - first).days
            grid[offset % 7][offset // 7] = "#"
    print(f"  contribution-graph preview (Sun..Sat, {weeks} weeks):")
    for row in grid:
        print("  " + "".join(row))


# ────────────────────────────── CLI ──────────────────────────────


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Generate backdated commits to draw on the GitHub contribution graph.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument(
        "--mode", choices=("gradient", "text", "draw"), default="gradient",
        help="What kind of pattern to draw.",
    )
    p.add_argument(
        "--start", type=_parse_date, default=None,
        help="Range start (YYYY-MM-DD). Required for gradient; default for text/draw: 365 days before --end.",
    )
    p.add_argument(
        "--end", type=_parse_date, default=None,
        help="Range end (YYYY-MM-DD). Defaults to today for gradient; to Saturday of this week for text/draw.",
    )
    p.add_argument(
        "--max-per-day", type=int, default=12,
        help="Cap commits per day (GitHub visually saturates at ~10-12).",
    )
    p.add_argument(
        "--min-commits", type=int, default=1,
        help="Gradient mode: commits on the first day of the range.",
    )
    p.add_argument(
        "--max-commits", type=int, default=12,
        help="Gradient mode: commits on the last day of the range.",
    )
    p.add_argument(
        "--curve", type=float, default=1.0,
        help="Gradient mode: ramp shape (default %(default)s). "
             "1.0 = linear; >1 = slower left ramp, darker right edge; "
             "<1 = faster left ramp, lighter right edge. Must be > 0.",
    )
    p.add_argument("--text", type=str, help="text mode: letters to render.")
    p.add_argument("--image", type=str, help="draw mode: path to PNG (must be 7 px tall).")
    p.add_argument(
        "--apply", action="store_true",
        help="Actually create commits. Without this, the script runs in dry-run mode.",
    )
    p.add_argument(
        "--labels", action="store_true",
        help="Accepted for compatibility; currently has no effect.",
    )
    return p.parse_args(argv)


def _parse_date(s: str) -> date:
    if not s:
        raise argparse.ArgumentTypeError("date string required")
    try:
        return date.fromisoformat(s)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"invalid date {s!r}: {e}") from e


def apply_defaults(args: argparse.Namespace) -> None:
    """Fill in --start/--end defaults based on the mode."""
    if args.end is None:
        if args.mode == "gradient":
            args.end = date.today()
        else:
            # text/draw: end on the Saturday of this week.
            today = date.today()
            args.end = today + timedelta(days=_days_to_saturday(today))
    if args.start is None:
        # 365 days back covers a year; the same default works for all modes.
        args.start = args.end - timedelta(days=364)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    apply_defaults(args)

    if args.end < args.start:
        raise SystemExit(f"--end ({args.end}) is before --start ({args.start})")
    if args.max_per_day < 1:
        raise SystemExit("--max-per-day must be >= 1")

    if args.mode == "gradient":
        plan = plan_gradient(args)
    elif args.mode == "text":
        plan = plan_text(args)
    else:
        plan = plan_draw(args)

    # Cap per-day after the plan is built so the cap is a single source of truth.
    capped = cap_counts(plan.counts, max_per_day=args.max_per_day)
    plan = Plan(counts=capped, start=plan.start, end=plan.end)

    print(f"Mode: {args.mode}")
    print(f"Range: {plan.start} .. {plan.end}  ({plan.days} days)")
    print(f"Total commits: {plan.total}")
    print(f"Per-day cap: {args.max_per_day}")
    print()
    preview_plan(plan)
    print()

    if not args.apply:
        print("DRY-RUN. Re-run with --apply to create commits.")
        print("  (Commits use author email:", EMAIL, ")")
        return 0

    # Commits go into the checkout this script lives in. Refuse to write
    # anywhere else (e.g. an installed copy under site-packages).
    try:
        top = run_git(["git", "rev-parse", "--show-toplevel"], cwd=REPO)
    except (RuntimeError, OSError) as e:
        raise SystemExit(f"--apply: {REPO} is not a git checkout ({e})") from e
    if os.path.realpath(top) != os.path.realpath(REPO):
        raise SystemExit(
            f"--apply: {REPO} is not the top of a git checkout (top is {top}); "
            "run the script from a clone of this repo"
        )

    materialize(plan, repo=REPO, apply=True, prefix=args.mode)
    return 0


if __name__ == "__main__":
    sys.exit(main())
