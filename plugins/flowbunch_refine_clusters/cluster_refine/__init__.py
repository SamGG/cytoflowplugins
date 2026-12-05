"""cluster_refine: browse a clustering of cytometry cells and refine it.

Independent of any host application: give it an input folder (write_inputs builds one from numpy arrays)
and it returns, or writes, what the user decided."""
from __future__ import annotations

__version__ = "0.1.0"

from .api import browse  # noqa: E402
from .io import InputError, read_inputs, read_result, write_inputs, write_result  # noqa: E402

__all__ = ["browse", "InputError", "read_inputs", "read_result", "write_inputs", "write_result", "__version__"]
