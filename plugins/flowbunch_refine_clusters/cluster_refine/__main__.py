"""python -m cluster_refine INPUT_DIR [--result FILE] [--autosave DIR | --no-autosave]
python -m cluster_refine --demo DIR [--cells N]    write a synthetic input folder, then open it"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .io import InputError


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="cluster_refine", description="Browse and refine a clustering of cells.")
    parser.add_argument("input_dir", nargs="?", help="input folder (meta.json and its files)")
    parser.add_argument("--result", help="result file to write (default: INPUT_DIR/result.json)")
    parser.add_argument("--autosave", metavar="DIR",
                        help="folder of the autosave of the edits (default: INPUT_DIR/autosave)")
    parser.add_argument("--no-autosave", action="store_true", help="do not save the edits as they are made")
    parser.add_argument("--demo", metavar="DIR", help="write a synthetic input folder in DIR and open it")
    parser.add_argument("--cells", type=int, default=200_000, help="cells of the demo (default 200000)")
    parser.add_argument("--version", action="version", version=f"cluster_refine {__version__}")
    args = parser.parse_args(argv)
    if bool(args.input_dir) == bool(args.demo):
        parser.error("give an input folder or --demo DIR")
    try:
        if args.demo:
            from . import synthetic
            from .io import write_inputs
            args.input_dir = write_inputs(args.demo, **synthetic.make(n=args.cells, p=20, k=30))
        from .api import browse
        result = Path(args.result) if args.result else Path(args.input_dir) / "result.json"
        autosave = None if args.no_autosave else Path(args.autosave or Path(args.input_dir) / "autosave")
        browse(args.input_dir, result, autosave)
    except InputError as e:
        print(f"cluster_refine: error: {e}", file=sys.stderr)
        return 1
    return 0


def run() -> None:
    sys.exit(main())


if __name__ == "__main__":
    run()
