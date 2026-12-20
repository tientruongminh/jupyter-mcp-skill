"""Per-notebook state that does not belong inside the .ipynb file.

Stored as one JSON file per notebook below ``Config.state_dir``:

- ``history``: earlier sources of each cell (keyed by cell id), so cells can be
  diffed and rolled back. A snapshot is taken whenever a tool loads the
  notebook and sees a source that differs from the last recorded one, and
  before every edit this server makes.
- ``runs``: normalized outputs of execution runs (execute_cells,
  execute_section, check_reproducibility), for compare_cell_outputs.
- ``baselines``: named output snapshots, for compare_with_baseline.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any

from .backend import source_of, utcnow

HISTORY_LIMIT = 50
RUNS_LIMIT = 20

_lock = threading.Lock()


def cell_key(cell: dict, index: int) -> str:
    return cell.get("id") or f"index-{index}"


class NotebookState:
    def __init__(self, state_dir: Path, location_key: str, path: str):
        digest = hashlib.sha1(f"{location_key}::{path}".encode()).hexdigest()[:16]
        self.file = state_dir / f"{digest}.json"
        self.path = path
        self.data: dict[str, Any] = {"path": path, "location": location_key, "history": {}, "runs": {}, "baselines": {}}
        if self.file.is_file():
            try:
                loaded = json.loads(self.file.read_text(encoding="utf-8"))
                self.data.update(loaded)
            except (OSError, ValueError):
                pass

    def save(self) -> None:
        with _lock:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_name(f".{self.file.name}.{uuid.uuid4().hex}.tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, default=str), encoding="utf-8")
            os.replace(tmp, self.file)

    # history ------------------------------------------------------------------
    def versions(self, key: str) -> list[dict]:
        return self.data["history"].setdefault(key, [])

    def record(self, key: str, source: str, reason: str) -> bool:
        versions = self.versions(key)
        if versions and versions[-1]["source"] == source:
            return False
        versions.append({"timestamp": utcnow(), "source": source, "reason": reason})
        if len(versions) > HISTORY_LIMIT:
            del versions[: len(versions) - HISTORY_LIMIT]
        return True

    def observe(self, nb: dict) -> bool:
        """Record any cell whose current source is not the last recorded one."""
        changed = False
        for i, cell in enumerate(nb.get("cells", [])):
            changed |= self.record(cell_key(cell, i), source_of(cell), "observed")
        return changed

    # runs ---------------------------------------------------------------------
    def add_run(self, kind: str, cells: dict[str, dict], meta: dict | None = None) -> str:
        run_id = f"run-{utcnow().replace(':', '').replace('-', '')[:15]}-{uuid.uuid4().hex[:4]}"
        self.data["runs"][run_id] = {"kind": kind, "timestamp": utcnow(), "cells": cells, **(meta or {})}
        runs = self.data["runs"]
        if len(runs) > RUNS_LIMIT:
            for old in sorted(runs, key=lambda r: runs[r]["timestamp"])[: len(runs) - RUNS_LIMIT]:
                del runs[old]
        return run_id

    def get_run(self, run_id: str) -> dict | None:
        if run_id == "latest":
            runs = self.data["runs"]
            if not runs:
                return None
            return runs[max(runs, key=lambda r: runs[r]["timestamp"])]
        return self.data["runs"].get(run_id)

    def list_runs(self) -> list[dict]:
        runs = self.data["runs"]
        return sorted(
            (
                {"run_id": rid, "kind": r["kind"], "timestamp": r["timestamp"], "cells": len(r["cells"]),
                 **{k: v for k, v in r.items() if k in ("status", "passed", "duration_ms")}}
                for rid, r in runs.items()
            ),
            key=lambda r: r["timestamp"],
            reverse=True,
        )

    # baselines ----------------------------------------------------------------
    def set_baseline(self, name: str, cells: dict[str, dict]) -> None:
        self.data["baselines"][name] = {"timestamp": utcnow(), "cells": cells}

    def get_baseline(self, name: str) -> dict | None:
        return self.data["baselines"].get(name)
