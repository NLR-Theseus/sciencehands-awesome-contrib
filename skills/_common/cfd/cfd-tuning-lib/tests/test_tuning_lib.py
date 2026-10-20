"""pytest entry for cfd-tuning-lib: the planted-answer selftest plus a few guards the selftest cannot
observe from inside its own process (lazy imports, CLI exit codes).

    python3 -m pytest skills/_common/cfd/cfd-tuning-lib/tests/      or      python3 tests/test_tuning_lib.py
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB_DIR = HERE.parent
LIB = LIB_DIR / "tuning_lib.py"
sys.path.insert(0, str(LIB_DIR))

import tuning_lib as tl  # noqa: E402


def _run(*args, check=True):
    return subprocess.run([sys.executable, str(LIB), *args], capture_output=True, text=True, check=check)


def test_selftest_passes():
    out = _run("selftest")
    assert "PASS selftest: tuning_lib" in out.stdout, out.stdout + out.stderr
    n = int(out.stdout.strip().splitlines()[-1].split()[3])
    assert n >= 70


def test_import_is_lazy():
    code = ("import sys; sys.path.insert(0, %r); import tuning_lib; "
            "print(sorted(m for m in ('numpy', 'scipy', 'SALib', 'cma') if m in sys.modules))" % str(LIB_DIR))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def test_help_needs_no_deps():
    out = _run("--help")
    for cmd in ("selftest", "screen", "identify", "ask", "tell", "stop"):
        assert cmd in out.stdout


def test_batch_size_rule():
    assert tl.batch_size(7) == 9
    assert tl.batch_size(7, 4) == 12
    assert tl.batch_size(1) == 8
    assert tl.batch_size(100) == 17


def test_underdetermination_guard_refuses_numbers():
    params = {f"p{i}": {"nominal": 0.5, "bounds": [0.0, 1.0], "source": "test", "grounding": "assumed"} for i in range(4)}
    design = tl.screen_design(params, 2, 0, 1)                    # 1 + 2*5 = 11 points
    rows = [{"eval_id": c["eval_id"], "phase": c["phase"], "fidelity": "coarse", "params": c["params"], "feasible": True,
             "objective": sum((v - 0.3) ** 2 for v in c["params"].values())} for c in design]
    v = tl.identifiability(rows, params, min_points_per_param=5)
    j = v["joint_identifiability"]
    assert j["status"] == "underdetermined"                      # 11 < 15 + 5
    assert j["condition_number"] is None and j["flattest_direction_if_near_zero"] is None
    assert v["jointly_modelled_count"] == 0


def test_cli_rejects_bad_contract(tmp_path):
    bad = tmp_path / "c.json"
    bad.write_text(json.dumps({"schema": 1}))
    out = _run("contract-check", str(bad), check=False)
    assert out.returncode == 2 and "lacks required field" in out.stderr


if __name__ == "__main__":
    import inspect
    import tempfile
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            kwargs = {"tmp_path": Path(tempfile.mkdtemp())} if "tmp_path" in inspect.signature(fn).parameters else {}
            fn(**kwargs)
            print(f"ok  {name}")
    print("PASS tests/test_tuning_lib.py")
