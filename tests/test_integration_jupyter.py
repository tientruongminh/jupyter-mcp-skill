"""Remote mode against a real JupyterLab server (Contents API, /api/sessions kernels, RTC when available).

Run with: pytest -m integration
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
import requests

from conftest import Harness, ToolCallError

pytestmark = pytest.mark.integration

TOKEN = "extras-test-token"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_lab(root: Path, collaborative: bool):
    jupyter = shutil.which("jupyter", path=str(Path(sys.executable).parent)) or shutil.which("jupyter")
    if not jupyter:
        pytest.skip("jupyter not installed")
    port = _free_port()
    cmd = [jupyter, "lab", "--no-browser", f"--port={port}", "--ip=127.0.0.1",
           f"--IdentityProvider.token={TOKEN}", f"--ServerApp.root_dir={root}"]
    if not collaborative:
        cmd.append("--YDocExtension.disable_rtc=True")
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env={**os.environ}, cwd=root)
    url = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            if requests.get(f"{url}/api/status", params={"token": TOKEN}, timeout=1).ok:
                return proc, url
        except requests.RequestException:
            pass
        if proc.poll() is not None:
            pytest.skip(f"jupyter lab failed to start: {proc.stderr.read().decode()[-500:]}")
        time.sleep(0.5)
    proc.kill()
    pytest.skip("jupyter lab did not start in 60s")


@pytest.fixture(params=["rtc", "contents"])
def remote(request, tmp_path, monkeypatch):
    for var in ("JUPYTER_URL", "DOCUMENT_URL", "RUNTIME_URL", "DOCUMENT_ID"):
        monkeypatch.delenv(var, raising=False)
    root = tmp_path / "server"
    root.mkdir()
    proc, url = _start_lab(root, collaborative=request.param == "rtc")
    h = Harness(root, tmp_path / "state", document_url=url, runtime_url=url,
                document_token=TOKEN, runtime_token=TOKEN, rtc="on" if request.param == "rtc" else "off")
    h.url = url
    h.mode = request.param
    try:
        yield h
    finally:
        h.backend.close()
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()


def _sessions(h):
    return requests.get(f"{h.url}/api/sessions", params={"token": TOKEN}, timeout=5).json()


def test_remote_round_trip(remote):
    h = remote
    h.write([("markdown", "# Data"), ("code", "x = 21"), ("code", "y = x * 2\ny")])
    ov = h.call("get_notebook_overview", path="nb.ipynb")
    assert ov["total_cells"] == 3
    assert bool(h.backend._rtc_available) is (h.mode == "rtc")

    run = h.call("execute_cells", path="nb.ipynb", timeout=120)
    assert run["success"], run
    # the kernel is a real server session bound to the notebook path, so jupyter-mcp-server shares it
    assert any(s.get("path") == "nb.ipynb" for s in _sessions(h))
    out = h.call("get_cell_output", path="nb.ipynb", index=2)
    assert out["outputs"][0]["text"] == "42"

    info = h.call("get_variable_info", path="nb.ipynb", var_name="y")
    assert info["type"] == "int"

    h.call("annotate_cell", path="nb.ipynb", index=1, note="seed value")
    h.call("batch_edit_cells", path="nb.ipynb", edits=[{"index": 1, "find": "21", "replace": "5"}])
    d = h.call("diff_cell", path="nb.ipynb", index=1)
    assert d["previous_source"] == "x = 21"
    assert h.call("get_cell_annotations", path="nb.ipynb", index=1)["annotations"][0]["note"] == "seed value"

    # the change reaches the file on the server (RTC saves it asynchronously)
    for _ in range(40):
        if h.nb().cells[1].source == "x = 5":
            break
        time.sleep(0.25)
    assert h.nb().cells[1].source == "x = 5"

    # cell 1 was edited but not re-run: the saved 42 no longer matches a fresh run
    rep = h.call("check_reproducibility", path="nb.ipynb", timeout=120)
    assert not rep["reproducible"]
    assert [c["cell_index"] for c in rep["output_comparison"]["cells_with_different_outputs"]] == [2]
    h.call("execute_cells", path="nb.ipynb")
    rep = h.call("check_reproducibility", path="nb.ipynb", timeout=120)
    assert rep["reproducible"], rep


def test_remote_missing_notebook(remote):
    with pytest.raises(ToolCallError):
        remote.call("get_notebook_overview", path="missing.ipynb")
