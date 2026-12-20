"""Helpers that run inside the user's (IPython) kernel.

They are installed once per kernel as the module ``_jupyter_mcp_extras`` in
``sys.modules``, so nothing is added to the user's namespace. Every call goes
through ``user_expressions`` on an empty silent execute: no execution count,
no history entry, and the result comes back as one JSON string.
"""

from __future__ import annotations

import ast
import json
from typing import Any

from .backend import ExtrasError, KernelHandle

VERSION = 3
MODULE = "_jupyter_mcp_extras"

BODY = r'''
import sys, json, types, time, gc, io, traceback, linecache

VERSION = __VERSION__
_SKIP = {"In", "Out", "get_ipython", "exit", "quit", "open"}


def _ip():
    from IPython import get_ipython
    ip = get_ipython()
    if ip is None:
        raise RuntimeError("not an IPython kernel")
    return ip


def _ns():
    return _ip().user_ns


def _type_name(obj):
    t = type(obj)
    mod = getattr(t, "__module__", "builtins")
    return t.__qualname__ if mod == "builtins" else f"{mod}.{t.__qualname__}"


def _human(n):
    if n is None:
        return None
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024 or unit == "GB":
            return f"{int(n)} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0


def _size(obj, seen=None, depth=0):
    try:
        if hasattr(obj, "memory_usage") and hasattr(obj, "columns") and hasattr(obj, "dtypes"):
            return int(obj.memory_usage(deep=True).sum())
        if hasattr(obj, "memory_usage") and hasattr(obj, "dtype") and hasattr(obj, "index"):
            return int(obj.memory_usage(deep=True))
        if hasattr(obj, "element_size") and hasattr(obj, "nelement"):
            return int(obj.element_size() * obj.nelement())
        nbytes = getattr(obj, "nbytes", None)
        if isinstance(nbytes, int) and not isinstance(obj, type):
            return nbytes
    except Exception:
        pass
    if seen is None:
        seen = set()
    if id(obj) in seen or depth > 8:
        return 0
    seen.add(id(obj))
    try:
        size = sys.getsizeof(obj, 0)
    except Exception:
        return 0
    if isinstance(obj, (types.ModuleType, type, types.FunctionType, types.BuiltinFunctionType, types.MethodType)):
        return size
    if isinstance(obj, dict):
        for i, (k, v) in enumerate(obj.items()):
            if i >= 20000:
                break
            size += _size(k, seen, depth + 1) + _size(v, seen, depth + 1)
    elif isinstance(obj, (list, tuple, set, frozenset)):
        for i, item in enumerate(obj):
            if i >= 20000:
                break
            size += _size(item, seen, depth + 1)
    elif hasattr(obj, "__dict__"):
        size += _size(vars(obj), seen, depth + 1)
    elif hasattr(obj, "__slots__"):
        for slot in getattr(obj, "__slots__", ()):
            if hasattr(obj, slot):
                size += _size(getattr(obj, slot), seen, depth + 1)
    return size


def _shape(obj):
    shape = getattr(obj, "shape", None)
    if shape is not None and not callable(shape):
        try:
            return list(shape)
        except Exception:
            return str(shape)
    if isinstance(obj, (list, tuple, dict, set, frozenset, str, bytes)):
        return [len(obj)]
    return None


def _is_user(name, value, hidden):
    if name.startswith("_") or name in _SKIP or name in hidden:
        return False
    if isinstance(value, types.ModuleType):
        return False
    return True


def list_vars(filter_type="user", limit=500, sort_by="name"):
    ip = _ip()
    hidden = set(getattr(ip, "user_ns_hidden", {}) or {})
    rows = []
    for name, value in list(ip.user_ns.items()):
        if filter_type == "user" and not _is_user(name, value, hidden):
            continue
        if filter_type == "all" and (name.startswith("__") or name in ("In", "Out")):
            continue
        if filter_type == "modules" and not isinstance(value, types.ModuleType):
            continue
        if filter_type in ("functions", "callables") and not callable(value):
            continue
        if filter_type == "data" and (callable(value) or isinstance(value, types.ModuleType)):
            continue
        size = _size(value)
        row = {"name": name, "type": _type_name(value), "size_bytes": size, "size": _human(size)}
        shape = _shape(value)
        if shape is not None:
            row["shape"] = shape
        rows.append(row)
    if sort_by == "size":
        rows.sort(key=lambda r: -(r["size_bytes"] or 0))
    else:
        rows.sort(key=lambda r: r["name"])
    total = len(rows)
    return {"variables": rows[:limit], "total": total, "truncated": total > limit,
            "total_size": _human(sum(r["size_bytes"] or 0 for r in rows))}


def _get(name):
    ns = _ns()
    root, _, rest = name.partition(".")
    if root not in ns:
        raise NameError(f"name {root!r} is not defined in the kernel")
    obj = ns[root]
    for part in rest.split(".") if rest else []:
        obj = getattr(obj, part)
    return obj


def var_info(name, max_items=50):
    obj = _get(name)
    size = _size(obj)
    info = {"name": name, "type": _type_name(obj), "size_bytes": size, "size": _human(size),
            "memory_mb": round(size / 1048576, 3)}
    shape = _shape(obj)
    if shape is not None:
        info["shape"] = shape
    if hasattr(obj, "columns") and hasattr(obj, "dtypes"):
        cols = [str(c) for c in list(obj.columns)]
        info["columns"] = cols[:max_items]
        info["dtype_info"] = {str(k): str(v) for k, v in list(obj.dtypes.items())[:max_items]}
        try:
            nulls = obj.isna().sum()
            info["null_counts"] = {str(k): int(v) for k, v in list(nulls.items())[:max_items]}
        except Exception:
            pass
        try:
            info["index"] = {"type": _type_name(obj.index), "name": str(obj.index.name)}
        except Exception:
            pass
    elif hasattr(obj, "dtype"):
        info["dtype"] = str(obj.dtype)
        for attr in ("ndim", "name"):
            if hasattr(obj, attr):
                try:
                    info[attr] = json.loads(json.dumps(getattr(obj, attr), default=str))
                except Exception:
                    pass
    elif isinstance(obj, dict):
        info["keys"] = [repr(k) for k in list(obj)[:max_items]]
    elif isinstance(obj, (list, tuple, set, frozenset)):
        types_seen = {}
        for item in list(obj)[:1000]:
            types_seen[_type_name(item)] = types_seen.get(_type_name(item), 0) + 1
        info["element_types"] = types_seen
    if callable(obj):
        import inspect
        try:
            info["signature"] = f"{getattr(obj, '__name__', name)}{inspect.signature(obj)}"
        except Exception:
            pass
        doc = inspect.getdoc(obj)
        if doc:
            info["doc"] = doc.strip().splitlines()[0][:300]
        try:
            info["defined_in"] = inspect.getsourcefile(obj)
        except Exception:
            pass
    r = repr(obj)
    info["repr_preview"] = r if len(r) <= 300 else r[:300] + "…"
    return info


def var_value(name, max_chars=1000, fmt="repr"):
    obj = _get(name)
    if fmt == "str":
        text = str(obj)
    elif fmt == "json":
        if hasattr(obj, "to_json"):
            try:
                text = obj.to_json(orient="split", date_format="iso", default_handler=str)
            except TypeError:
                text = obj.to_json()
        elif hasattr(obj, "tolist"):
            text = json.dumps(obj.tolist(), default=str)
        else:
            text = json.dumps(obj, default=str, ensure_ascii=False)
    else:
        text = repr(obj)
    truncated = len(text) > max_chars
    return {"name": name, "type": _type_name(obj), "format": fmt,
            "value": text[:max_chars] + ("…" if truncated else ""),
            "truncated": truncated, "length": len(text)}


def defined(names):
    ns = _ns()
    return {n: (n.partition(".")[0] in ns) for n in names}


def sizes(names):
    ns = _ns()
    out = {}
    for n in names:
        if n in ns:
            s = _size(ns[n])
            out[n] = {"size_bytes": s, "size": _human(s), "type": _type_name(ns[n])}
        else:
            out[n] = None
    return out


def process_memory():
    out = {}
    try:
        with open("/proc/self/status") as fh:
            for line in fh:
                if line.startswith(("VmRSS:", "VmHWM:")):
                    key, val = line.split(":", 1)
                    out["rss_bytes" if key == "VmRSS" else "peak_rss_bytes"] = int(val.split()[0]) * 1024
    except Exception:
        pass
    if "rss_bytes" not in out:
        try:
            import psutil
            out["rss_bytes"] = psutil.Process().memory_info().rss
        except Exception:
            try:
                import resource
                peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                out["peak_rss_bytes"] = peak if sys.platform == "darwin" else peak * 1024
            except Exception:
                pass
    for k in list(out):
        out[k.replace("_bytes", "")] = _human(out[k])
    return out


def _compile(src, filename):
    ip = _ip()
    code = ip.transform_cell(src)
    linecache.cache[filename] = (len(src), None, src.splitlines(True), filename)
    return compile(code, filename, "exec")


def measure(src, filename, names):
    import tracemalloc
    ns = _ns()
    before = process_memory().get("rss_bytes")
    started = tracemalloc.is_tracing()
    if not started:
        tracemalloc.start()
    tracemalloc.reset_peak()
    base, _ = tracemalloc.get_traced_memory()
    t0 = time.perf_counter()
    error = None
    try:
        exec(_compile(src, filename), ns)
    except BaseException as exc:
        error = {"ename": type(exc).__name__, "evalue": str(exc)}
    current, peak = tracemalloc.get_traced_memory()
    if not started:
        tracemalloc.stop()
    after = process_memory().get("rss_bytes")
    return {"error": error, "duration_ms": int((time.perf_counter() - t0) * 1000),
            "allocated_net_bytes": current - base, "allocated_peak_bytes": peak - base,
            "rss_before_bytes": before, "rss_after_bytes": after,
            "rss_delta_bytes": (after - before) if (after is not None and before is not None) else None,
            "variables": sizes(names)}


def timeit(src, number=0, repeat=7):
    ip = _ip()
    args = f"-o -q -r {int(repeat)}" + (f" -n {int(number)}" if number else "")
    result = ip.run_cell_magic("timeit", args, src)
    if result is None:
        raise RuntimeError("timeit returned nothing (the code may have raised)")
    per_loop = [t / result.loops for t in result.all_runs]
    return {"timing_result": str(result), "mean_us": result.average * 1e6, "std_us": result.stdev * 1e6,
            "best_us": result.best * 1e6, "worst_us": result.worst * 1e6, "loops": result.loops,
            "repeat": result.repeat, "runs_us": [t * 1e6 for t in per_loop]}


def profile(src, filename, sort_by="time", top=10):
    import cProfile, pstats
    ns = _ns()
    code = _compile(src, filename)
    prof = cProfile.Profile()
    error = None
    t0 = time.perf_counter()
    try:
        prof.runctx(code, ns, ns)
    except BaseException as exc:
        error = {"ename": type(exc).__name__, "evalue": str(exc)}
    total_ms = (time.perf_counter() - t0) * 1000
    stats = pstats.Stats(prof)
    key = {"time": "tottime", "tottime": "tottime", "cumulative": "cumulative", "cumtime": "cumulative",
           "calls": "ncalls", "ncalls": "ncalls"}.get(sort_by, "tottime")
    rows = []
    for (fname, line, func), (cc, nc, tt, ct, _callers) in stats.stats.items():
        if fname == "~" and func in ("<method 'disable' of '_lsprof.Profiler' objects>",):
            continue
        where = "<cell>" if fname == filename else fname
        label = func if fname == "~" else f"{func} ({where}:{line})"
        rows.append({"function": label, "calls": nc, "primitive_calls": cc,
                     "time_ms": round(tt * 1000, 3), "cumulative_ms": round(ct * 1000, 3),
                     "per_call_ms": round(tt * 1000 / nc, 4) if nc else None})
    sort_key = {"tottime": "time_ms", "cumulative": "cumulative_ms", "ncalls": "calls"}[key]
    rows.sort(key=lambda r: -r[sort_key])
    return {"profile_results": rows[: int(top)], "total_functions": len(rows), "sort_by": sort_by,
            "total_ms": round(total_ms, 3), "error": error}


def _snapshot(frame_locals, wanted, max_repr):
    out = {}
    for name, value in frame_locals.items():
        if wanted is not None and name not in wanted:
            continue
        if name.startswith("__") or isinstance(value, types.ModuleType):
            continue
        try:
            r = repr(value)
        except Exception as exc:
            r = f"<repr failed: {exc}>"
        out[name] = {"type": _type_name(value), "repr": r if len(r) <= max_repr else r[:max_repr] + "…"}
    return out


def debug(src, filename, breakpoint_line=None, max_repr=200, condition=None):
    ns = _ns()
    code = _compile(src, filename)
    names = set()
    for c in [code] + [k for k in code.co_consts if hasattr(k, "co_names")]:
        names |= set(c.co_names) | set(c.co_varnames)
    hits = []

    def tracer(frame, event, arg):
        if frame.f_code.co_filename != filename:
            return None
        if event == "line" and breakpoint_line is not None and frame.f_lineno == breakpoint_line and len(hits) < 5:
            ok = True
            if condition:
                try:
                    ok = bool(eval(condition, frame.f_globals, frame.f_locals))
                except Exception:
                    ok = False
            if ok:
                is_module = frame.f_code.co_name == "<module>"
                hits.append({"line": frame.f_lineno, "function": frame.f_code.co_name,
                             "variables": _snapshot(frame.f_locals, names if is_module else None, max_repr)})
        return tracer

    error = None
    old = sys.gettrace()
    sys.settrace(tracer)
    try:
        exec(code, ns)
    except BaseException as exc:
        tb = exc.__traceback__
        frames = []
        while tb is not None:
            if tb.tb_frame.f_code.co_filename == filename:
                frames.append(tb)
            tb = tb.tb_next
        error = {"ename": type(exc).__name__, "evalue": str(exc),
                 "traceback": traceback.format_exception(type(exc), exc, exc.__traceback__)[-6:]}
        if frames:
            last = frames[-1]
            is_module = last.tb_frame.f_code.co_name == "<module>"
            error["line"] = last.tb_lineno
            error["function"] = last.tb_frame.f_code.co_name
            error["variables_at_error"] = _snapshot(last.tb_frame.f_locals, names if is_module else None, max_repr)
    finally:
        sys.settrace(old)
    return {"breakpoint_hits": hits, "error": error}


def dataframe(name, fmt="json", max_rows=100):
    obj = _get(name)
    if not hasattr(obj, "to_dict"):
        raise TypeError(f"{name} is a {_type_name(obj)}, not a pandas DataFrame/Series")
    df = obj.to_frame() if not hasattr(obj, "columns") else obj
    head = df.head(int(max_rows))
    out = {"name": name, "shape": list(df.shape), "rows_returned": len(head),
           "truncated": len(df) > len(head),
           "dtypes": {str(k): str(v) for k, v in df.dtypes.items()}}
    if fmt == "csv":
        out["csv"] = head.to_csv()
    elif fmt == "html":
        out["html"] = head.to_html()
    else:
        payload = json.loads(head.to_json(orient="split", date_format="iso", default_handler=str))
        out["columns"] = [str(c) for c in payload.get("columns", [])]
        out["index"] = payload.get("index")
        out["data"] = payload.get("data")
    return out


_FUNCS = {f.__name__: f for f in (list_vars, var_info, var_value, defined, sizes, process_memory,
                                  measure, timeit, profile, debug, dataframe)}


def call(payload):
    req = json.loads(payload)
    try:
        result = _FUNCS[req["fn"]](**req.get("kwargs", {}))
        return json.dumps({"ok": True, "result": result}, default=str, ensure_ascii=False)
    except BaseException as exc:
        return json.dumps({"ok": False, "ename": type(exc).__name__, "evalue": str(exc),
                           "traceback": traceback.format_exc()[-2000:]}, default=str)
'''.replace("__VERSION__", str(VERSION))

SETUP = (
    "import sys as _s, types as _t\n"
    f"if getattr(_s.modules.get({MODULE!r}), 'VERSION', None) != {VERSION}:\n"
    f"    _m = _t.ModuleType({MODULE!r})\n"
    f"    exec(compile({BODY!r}, '<jupyter-mcp-extras>', 'exec'), _m.__dict__)\n"
    f"    _s.modules[{MODULE!r}] = _m\n"
)


def _expression(fn: str, kwargs: dict[str, Any]) -> str:
    payload = json.dumps({"fn": fn, "kwargs": kwargs}, default=str)
    return (
        f"exec({SETUP!r}, {{}}) or "
        f"__import__('sys').modules[{MODULE!r}].call({payload!r})"
    )


def call(kernel: KernelHandle, fn: str, timeout: float | None = 60, **kwargs: Any) -> tuple[Any, list[dict]]:
    """Run helper ``fn`` in the kernel; returns (result, outputs the call printed)."""
    if kernel.language and kernel.language.lower() != "python":
        raise ExtrasError(f"This tool needs a Python (IPython) kernel; the notebook's kernel is {kernel.language}.")
    result = kernel.execute("", timeout=timeout, silent=True, user_expressions={"r": _expression(fn, kwargs)})
    if result.status == "timeout":
        raise ExtrasError(f"The kernel did not answer within {timeout}s (it was interrupted). Is a cell still running?")
    expr = (result.user_expressions or {}).get("r")
    if not expr:
        raise ExtrasError(f"The kernel returned no result (status {result.status}).")
    if expr.get("status") != "ok":
        raise ExtrasError(f"Kernel helper failed: {expr.get('ename')}: {expr.get('evalue')}")
    text = (expr.get("data") or {}).get("text/plain", "")
    try:
        payload = json.loads(ast.literal_eval(text))
    except Exception as exc:  # pragma: no cover
        raise ExtrasError(f"Unexpected kernel reply: {text[:200]}") from exc
    if not payload.get("ok"):
        raise ExtrasError(f"{payload.get('ename')}: {payload.get('evalue')}")
    return payload["result"], result.outputs
