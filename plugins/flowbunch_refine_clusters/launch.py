"""Interactive stage of flowbunch_refine_clusters, run by cytoflowgui as
    python -I -X utf8 launch.py <run_parameters.json>
Opens cluster_refine on the folder written by prepare.R; its result goes to interactive_result, which
script.Rmd reads. cluster_refine is the copy in this folder (see python_packages.json), not an installed one.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def main() -> int:
    cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    from cluster_refine import InputError, browse

    try:
        browse(Path(cfg["step_dir"]) / "refine", Path(cfg["interactive_result"]))
    except InputError as e:
        print(f"cluster_refine: {e}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
