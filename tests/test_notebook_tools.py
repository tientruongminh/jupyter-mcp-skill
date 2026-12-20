"""End-to-end tests of the notebook tools in local mode (real ipykernel, notebook files on disk)."""

from __future__ import annotations

import pytest

from conftest import ToolCallError

pd = pytest.importorskip("pandas")

CELLS = [
    ("markdown", "# Analysis\nIntro text"),
    ("code", "import pandas as pd\nimport os"),
    ("code", "df = pd.DataFrame({'a': [1, 2, 3], 'b': [4.0, 5.5, None]})\ntmp = [i for i in range(10)]"),
    ("markdown", "## Cleaning"),
    ("code", "df['c'] = df['a'] * 2\nprint('rows', len(df))"),
    ("code", "total = df['c'].sum()\ntotal"),
    ("markdown", "## Plots"),
    ("code", "df.plot(x='a', y='c')"),
    ("code", "result = missing_thing + 1"),
]


@pytest.fixture
def nb(harness):
    path = harness.write(CELLS)
    harness.call("set_active_notebook", path=path)
    return harness


def test_overview_and_sections(nb):
    ov = nb.call("get_notebook_overview")
    assert ov["total_cells"] == len(CELLS) and ov["code_cells"] == 6
    assert ov["cells"][2]["defines"] == ["df", "tmp"]
    secs = nb.call("list_sections")
    assert [(s["title"], s["level"], s["number"]) for s in secs["sections"]] == [
        ("Analysis", 1, "1"), ("Cleaning", 2, "1.1"), ("Plots", 2, "1.2")]
    cells = nb.call("get_section_cells", section="cleaning")
    assert cells["cell_indices"] == [4, 5]
    with pytest.raises(ToolCallError, match="No section"):
        nb.call("get_section_cells", section="nope")


def test_dependencies_and_affected(nb):
    dep = nb.call("get_cell_dependencies", index=5)
    assert {d["cell_index"] for d in dep["depends_on"]} == {2, 4}
    aff = nb.call("get_affected_cells", index=2)
    assert [a["cell_index"] for a in aff["affects"]] == [4, 5, 7]
    chk = nb.call("check_cell_variables", index=8, check_kernel=False)
    assert chk["undefined"] == ["missing_thing"]
    flow = nb.call("get_variable_flow", variable_name="df")
    assert [(e["cell_index"], e["role"]) for e in flow["events"]][:3] == [(2, "defines"), (4, "mutates"), (4, "uses")]


def test_find_cells(nb):
    assert [m["index"] for m in nb.call("find_cells", pattern=r"^import ")["matches"]] == [1]
    assert [m["index"] for m in nb.call("find_cells", variable_name="total")["matches"]] == [5]
    assert nb.call("find_cells", cell_type="markdown")["total"] == 3
    with pytest.raises(ToolCallError, match="Invalid regex"):
        nb.call("find_cells", pattern="(")


def test_execute_and_outputs(nb):
    r = nb.call("execute_cells", indices=[1, 2, 4, 5], timeout=60)
    assert r["success"] and r["executed"] == 4, r
    saved = nb.nb()
    assert saved.cells[4].outputs[0]["text"] == "rows 3\n"
    assert saved.cells[5].execution_count == 4
    assert "iopub.execute_input" in saved.cells[5].metadata["execution"]
    out = nb.call("get_cell_output", index=5, output_type="execute_result")
    assert out["outputs"][0]["text"] == "np.int64(12)" or out["outputs"][0]["text"].endswith("12")
    t = nb.call("get_cell_execution_time", index=4)
    assert t["execution_time_ms"] is not None
    slow = nb.call("get_slowest_cells", top=2)
    assert len(slow["slowest_cells"]) == 2

    # stop_on_error and error search
    r = nb.call("execute_cells", indices=[8, 5])
    assert not r["success"] and r["stopped_at"] == 8
    assert [m["index"] for m in nb.call("find_cells", contains_error=True)["matches"]] == [8]


def test_plot_image_output(nb):
    pytest.importorskip("matplotlib")
    nb.call("execute_cells", indices=[1, 2, 4, 7], timeout=120)
    res = nb.call("get_cell_output", index=7, output_type="image/png")
    images = [x for x in res if getattr(x, "type", "") == "image"]
    assert images and (getattr(images[0], "mime_type", None) or getattr(images[0], "mimeType", None)) == "image/png"
    assert nb.call("find_cells", has_output_type="image/png")["matches"][0]["index"] == 7


def test_dataframe_output(nb):
    nb.call("batch_edit_cells", edits=[{"index": 5, "source": "df"}])
    nb.call("execute_cells", indices=[1, 2, 5])
    res = nb.call("get_dataframe_output", index=5)
    assert res["dataframe"]["columns"] == ["a", "b"]
    assert res["dataframe"]["data"][0] == [1, 4.0]
    k = nb.call("get_dataframe_output", index=5, var_name="df")
    assert k["dataframe"]["dtypes"] == {"a": "int64", "b": "float64"}
    csv = nb.call("get_dataframe_output", index=5, format="csv")
    assert csv["csv"].splitlines()[0] == ",a,b"


def test_kernel_variables_and_profiling(nb):
    nb.call("execute_cells", indices=[1, 2, 4, 5])
    names = [v["name"] for v in nb.call("list_kernel_variables")["variables"]]
    assert {"df", "tmp", "total"} <= set(names) and "pd" not in names
    info = nb.call("get_variable_info", var_name="df")
    assert info["shape"] == [3, 3] and info["null_counts"]["b"] == 1
    val = nb.call("get_variable_value", var_name="tmp", max_chars=10)
    assert val["truncated"] and val["value"].startswith("[0, 1")
    mem = nb.call("get_cell_memory_usage", index=2)
    assert set(mem["variables"]) == {"df", "tmp"}
    ti = nb.call("timeit_cell", index=5, number=5, repeat=2)
    assert ti["loops"] == 5 and ti["mean_us"] > 0
    pr = nb.call("profile_cell", index=4, top=3)
    assert pr["profile_results"]
    dbg = nb.call("debug_cell", index=4, breakpoint_line=2)
    assert "df" in dbg["variables_at_breakpoint"]
    err = nb.call("debug_cell", index=8)
    assert err["error"]["ename"] == "NameError" and err["error"]["line"] == 1
    chk = nb.call("check_cell_variables", index=8)
    assert chk["in_kernel"] == {"missing_thing": False}
    with pytest.raises(ToolCallError, match="NameError"):
        nb.call("get_variable_info", var_name="nothing_here")


def test_history_diff_rollback(nb):
    nb.call("batch_edit_cells", edits=[{"index": 4, "find": "* 2", "replace": "* 3"}])
    d = nb.call("diff_cell", index=4, show_history=True)
    assert d["previous_source"].startswith("df['c'] = df['a'] * 2")
    assert {"type": "add", "line": 1, "content": "df['c'] = df['a'] * 3"} in d["diff"]
    r = nb.call("rollback_cell", index=4)
    assert r["restored_source"].startswith("df['c'] = df['a'] * 2")
    assert nb.nb().cells[4].source.startswith("df['c'] = df['a'] * 2")
    # an edit made outside the server is picked up on the next call
    raw = nb.nb()
    raw.cells[1].source = "import pandas as pd"
    import nbformat

    nbformat.write(raw, str(nb.root / "nb.ipynb"))
    assert nb.call("diff_cell", index=1)["previous_source"] == "import pandas as pd\nimport os"


def test_batch_edit_is_atomic(nb):
    r = nb.call("batch_edit_cells", edits=[{"index": 1, "find": "os", "replace": "sys"},
                                           {"index": 2, "find": "NOT THERE", "replace": "x"}])
    assert r["success"] is False and r["applied"] is False
    assert nb.nb().cells[1].source == "import pandas as pd\nimport os"


def test_annotations_and_flags(nb):
    a = nb.call("annotate_cell", index=2, note="check nulls", type="todo")
    nb.call("annotate_cell", index=4, note="looks fine")
    nb.call("flag_cell", index=8, reason="broken", priority="high")
    nb.call("flag_cell", index=2, reason="slow", priority="low")
    assert nb.call("list_annotations", type="todo")["total"] == 1
    flagged = nb.call("list_flagged_cells")["flagged_cells"]
    assert [f["index"] for f in flagged] == [8, 2]
    assert nb.nb().cells[2].metadata["jupyter_mcp_extras"]["annotations"][0]["note"] == "check nulls"
    nb.call("remove_annotation", index=2, annotation_id=a["annotation"]["id"])
    nb.call("unflag_cell", index=8)
    assert nb.call("get_cell_annotations", index=2)["annotations"] == []
    assert [f["index"] for f in nb.call("list_flagged_cells")["flagged_cells"]] == [2]
    assert nb.call("find_cells", flagged=True)["total"] == 1
    with pytest.raises(ToolCallError, match="type must be"):
        nb.call("annotate_cell", index=0, note="x", type="bogus")


def test_smart_insertion_and_templates(nb):
    r = nb.call("insert_cell_after_imports", source="SEED = 42")
    assert r["inserted_at"] == 2
    r = nb.call("insert_cell_before_plots", source="# before plots", cell_type="markdown")
    assert nb.nb().cells[r["inserted_at"] + 1].source == "df.plot(x='a', y='c')"
    r = nb.call("insert_dataframe_inspect_cell", df_var="df")
    assert r["inserted_at"] == 4 and "df.info()" in r["source"]
    r = nb.call("insert_plot_cell", data_var="df", x="a", y="c", plot_type="bar", index=5)
    assert "kind='bar'" in r["source"]
    r = nb.call("insert_cleanup_cell")
    assert "tmp" in r["cleaned_variables"] and "pd" not in r["cleaned_variables"]
    r = nb.call("insert_section_header", title="Appendix", level=2, after_index=-1)
    assert nb.nb().cells[0].source == "## Appendix"


def test_error_handling_wrap_runs(nb):
    idx = len(CELLS) - 1
    r = nb.call("insert_error_handling_cell", target_index=idx, error_message="Lookup failed")
    assert r["new_source"].startswith("try:\n    result = missing_thing + 1")
    run = nb.call("execute_cells", indices=[idx])
    assert run["success"]
    text = nb.call("get_cell_output", index=idx, output_type="stream", stream_name="stdout")["outputs"][0]["text"]
    assert text.startswith("Lookup failed: NameError")


def test_refactoring(nb):
    r = nb.call("extract_to_function", index=4, func_name="add_c")
    assert r["params"] == ["df"] and r["function_source"].startswith("def add_c(df):")
    assert r["call_source"] == "add_c(df)"
    r = nb.call("merge_cells", indices=[1, 2])
    assert r["deleted_indices"] == [2]
    cells = nb.nb().cells
    assert cells[1].source.startswith("import pandas as pd\nimport os\n\ndf = pd.DataFrame")
    r = nb.call("split_cell", index=1, at_line=3)
    assert r["first_cell_source"] == "import pandas as pd\nimport os"
    with pytest.raises(ToolCallError, match="consecutive"):
        nb.call("merge_cells", indices=[1, 4])
    run = nb.call("execute_cells")
    # every cell but the deliberately broken last one runs after the refactor
    assert run["failed"] == 1 and run["stopped_at"] == len(nb.nb().cells) - 1


def test_extract_returns_values_used_later(nb):
    r = nb.call("extract_to_function", index=2, func_name="load")
    assert r["return_vars"] == ["df"] and r["call_source"] == "df = load()"


def test_validation(nb):
    v = nb.call("validate_notebook")
    types = {(i["type"], i["cell_index"]) for i in v["issues"]}
    assert ("undefined_variable", 8) in types
    assert ("unused_import", 1) in types
    assert v["valid"] is False


def test_reproducibility_and_baselines(nb):
    # remove the broken cell so the notebook can be reproducible
    import nbformat

    raw = nb.nb()
    del raw.cells[8]
    del raw.cells[7]
    nbformat.write(raw, str(nb.root / "nb.ipynb"))
    nb.call("execute_cells")
    nb.call("save_cell_output_baseline", baseline_name="v1")
    rep = nb.call("check_reproducibility", timeout=120)
    assert rep["reproducible"], rep
    assert rep["execution_summary"]["failed"] == 0
    cmp = nb.call("compare_cell_outputs", index=4, run1_id=rep["run_id"], run2_id="current")
    assert cmp["outputs_match"]
    # change the code: outputs drift from the baseline
    nb.call("batch_edit_cells", edits=[{"index": 4, "find": "* 2", "replace": "* 5"}])
    nb.call("execute_cells", indices=[4, 5])
    base = nb.call("compare_with_baseline", index=5, baseline_name="v1")
    assert base["matches_baseline"] is False and "12 vs 30" in base["diff"]["difference"]
    whole = nb.call("compare_with_baseline", baseline_name="v1")
    assert {c["cell_index"] for c in whole["changed"]} == {5}
    runs = nb.call("list_runs")
    assert runs["baselines"]["v1"]["cells"] == 4 and len(runs["runs"]) >= 3
    sec = nb.call("execute_section", section="Cleaning")
    assert sec["executed_cells"] == [4, 5] and sec["success"]


def test_bad_index_and_missing_notebook(nb):
    with pytest.raises(ToolCallError, match="out of range"):
        nb.call("diff_cell", index=99)
    with pytest.raises(ToolCallError, match="not found"):
        nb.call("list_sections", path="nope.ipynb")
