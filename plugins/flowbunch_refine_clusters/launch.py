"""Interactive stage of flowbunch_refine_clusters, run by cytoflowgui as
    python -I -X utf8 launch.py <run_parameters.json>
Opens cluster_refine on the folder written by prepare.R; its result goes to interactive_result, which
script.Rmd reads. cluster_refine is the copy in this folder (see python_packages.json), not an installed one.

The edits are autosaved in the drafts folder of the workspace, one autosave per input flowBunch:
    <workspace>/.cytoflow/drafts/flowbunch_refine_clusters/<step id of the input>/refine_autosave/
so that a window closed by mistake, or a crash, does not lose them: the next step on the same flowBunch offers
to resume them. script.Rmd removes the autosave once the new flowBunch is saved.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
AUTOSAVE = "refine_autosave"


def autosave_dir(cfg: dict) -> Path | None:
    """Where the edits of this input are autosaved; None outside a workspace."""
    ws = cfg.get("workspace_dir")
    if not ws:
        return None
    step = (cfg.get("input_steps") or {}).get("flowbunch_dir") or ""
    if not re.fullmatch(r"[A-Z]{7}", step):
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(cfg["flowbunch_dir"]).name).strip("._") or "folder"
        step = f"external_{name[:30]}"
    plugin = cfg.get("plugin_id") or "flowbunch_refine_clusters"
    return Path(ws) / ".cytoflow" / "drafts" / plugin / step / AUTOSAVE


def main() -> int:
    cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    from cluster_refine import InputError, browse

    try:
        browse(Path(cfg["step_dir"]) / "refine", Path(cfg["interactive_result"]), autosave_dir(cfg))
    except InputError as e:
        print(f"cluster_refine: {e}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
