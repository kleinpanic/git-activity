# git-activity

[![CI](https://github.com/kleinpanic/git-activity/actions/workflows/ci.yml/badge.svg)](https://github.com/kleinpanic/git-activity/actions/workflows/ci.yml)

Contribution gradient. This repo paints the GitHub contribution graph with
backdated commits, and holds the script that makes them.

## What the `c_*.txt` files are

Each of the ~2,370 `c_NNN_NN.txt` files at the root is the content of one
backdated commit from the original gradient: `c_<day>_<index>.txt`, day
`000` (2025-08-05) to `364` (2026-08-04), holding that commit's timestamp
and a random salt so every commit gets a unique SHA. The ramp goes from 1
commit/day to 12 commits/day. They are the graph; leave them alone.
Deleting them or rewriting history would erase it.

New commits made by the script below are named
`c_<YYYYMMDD>_<HHMMSS>_<mode>_<salt>.txt` instead.

## Requirements

- Python 3.10+ and git
- Pillow, only for `draw` mode (`pip install -r requirements.txt`)

## Usage

Run it from a clone of this repo. It is a dry run unless you pass `--apply`:
it prints the plan and an ASCII preview (one column per week, rows Sun..Sat).

```sh
# gradient: ramp from --min-commits to --max-commits per day (default 1 -> 12)
python3 scripts/generate_gradient.py --start 2024-01-01 --end 2024-12-31

# text: A-Z, 0-9 and space in a 5x7 font, one font column per week
python3 scripts/generate_gradient.py --mode text --text "KLEIN"

# draw: a 7-px-tall image; each dark, opaque pixel is one commit
python3 scripts/generate_gradient.py --mode draw --image art.png
```

Useful flags: `--curve` (gradient shape, 1.0 = linear, >1 darker at the
end), `--max-per-day` (cap, default 12), `--start`/`--end` (default: the
365 days up to today, or up to this week's Saturday for text/draw). Text and
draw end on the Saturday of the `--end` week. See `--help` for the rest.

With `--apply` the script commits into this checkout, as
`kleinpanic <165743429+kleinpanic@users.noreply.github.com>` at noon local
time, committing only its own file each time. It never pushes; review with
`git log` and push yourself.

## Development

```sh
pip install -r requirements.txt pytest ruff
ruff check .
python3 -m pytest
```

The tests only commit into temporary repos. `PLAN.md` and `RESEARCH.md` are
the original design notes.

## License

GPL-3.0. See [LICENSE](LICENSE).
