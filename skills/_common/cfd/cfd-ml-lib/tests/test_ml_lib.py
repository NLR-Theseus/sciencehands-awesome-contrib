#!/usr/bin/env python3
"""Tests for cfd-ml-lib. Run with `python3 tests/test_ml_lib.py` (no pytest needed) or `pytest tests/`.

The known-answer suite lives in ml_lib._selftest (it is what agents run in the field); this file (1) asserts
that suite passes, (2) exercises the static fixture in tests/fixtures through the public API and the CLI
exactly as the SKILL.md documents them, and (3) pins the planted linear beta on the fixture.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
LIB_DIR = HERE.parent
sys.path.insert(0, str(LIB_DIR))
import ml_lib as M  # noqa: E402

FIX = HERE / "fixtures"
SPLIT = {"train": ["train_caseA", "train_caseB"], "test": ["heldout_caseH"]}


def _cases():
    return [{"case_id": "train_caseA", "case_dir": str(FIX / "train_caseA"), "time": "2000"},
            {"case_id": "train_caseB", "case_dir": str(FIX / "train_caseB"), "time": "2000"},
            {"case_id": "heldout_caseH", "case_dir": str(FIX / "heldout_caseH"), "time": "0"}]


def test_selftest_passes():
    assert M._selftest() == 0


def test_fixture_planted_beta_recovered():
    """Fixture beta = 1 + 0.3*lambda1 - 0.1*lambda3 (see fixtures/README.txt): linear must recover it."""
    ds = M.build_dataset(_cases(), SPLIT, feature_names=["lambda1", "lambda2", "lambda3", "lambda4", "lambda5", "q_ratio"])
    assert ds["X"].shape == (28, 6) and set(ds["case_id"]) == {"train_caseA", "train_caseB"}
    m = M.train(ds["X"], ds["y"], "linear", feature_names=ds["feature_names"])
    w = dict(zip(ds["feature_names"], m.coef_))
    assert abs(w["lambda1"] - 0.3) < 1e-6 and abs(w["lambda3"] + 0.1) < 1e-6 and abs(m.intercept_ - 1.0) < 1e-6
    assert max(abs(w[k]) for k in ("lambda2", "lambda4", "lambda5", "q_ratio")) < 1e-6


def test_fixture_heldout_is_deploy_only_and_refused_in_train():
    try:
        M.build_dataset(_cases(), {"train": ["train_caseA", "heldout_caseH"], "test": ["heldout_caseH"]})
        assert False, "overlap must be refused"
    except M.MLLibError as e:
        assert "REFUSED" in str(e)
    dt = M.build_dataset(_cases(), SPLIT, role="test", feature_names=["lambda1", "lambda3"])
    assert set(dt["case_id"]) == {"heldout_caseH"} and np.all(np.isnan(dt["y"]))
    try:
        M.train(dt["X"], dt["y"], "linear")
        assert False, "NaN targets must be refused"
    except M.MLLibError:
        pass


def test_binary_field_refused_and_uniform_broadcast():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "f"
        p.write_bytes(b"FoamFile\n{\n    format binary;\n    class volScalarField;\n}\ninternalField nonuniform List<scalar> 1(\x00);\n")
        try:
            M.read_openfoam_field(p)
            assert False
        except M.MLLibError as e:
            assert "binary" in str(e)
        p.write_text("FoamFile { format ascii; class volVectorField; }\ninternalField uniform (0 1 2);\n")
        assert M.read_openfoam_field(p, n_cells=3).shape == (3, 3)


def test_cli_chain_on_fixture():
    """dataset -> train -> evaluate -> deploy -> coefficients -> contract-check -> aposteriori, as in SKILL.md."""
    spec = json.loads((FIX / "dataset_spec.json").read_text())
    for c in spec["cases"]:
        c["case_dir"] = str(LIB_DIR / c["case_dir"])
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "spec.json").write_text(json.dumps(spec))
        lib = str(LIB_DIR / "ml_lib.py")

        def run(*args, ok=True):
            r = subprocess.run([sys.executable, lib, *map(str, args)], capture_output=True, text=True)
            assert (r.returncode == 0) == ok, (args, r.stdout, r.stderr)
            return json.loads(r.stdout) if r.stdout.strip() else json.loads(r.stderr)

        d = run("dataset", td / "spec.json", td / "ml" / "dataset")
        assert d["role"] == "train" and d["X_shape"] == [28, 6] and d["split"] == SPLIT
        h = run("dataset", td / "spec.json", td / "ml" / "heldout", "test")
        assert h["cases_used"] == ["heldout_caseH"] and h["target_available"] is False
        t = run("train", td / "ml" / "dataset.npz", "ridge", td / "ml" / "model", '{"alpha": 1e-9}')
        assert t["train_metrics (in-sample; NOT the claim)"]["rmse"] < 1e-6
        run("train", td / "ml" / "heldout.npz", "linear", td / "ml" / "bad", ok=False)   # role=test refused
        run("train", td / "ml" / "dataset.npz", "linear", td / "ml" / "model_lin")
        e = run("evaluate", td / "ml" / "model.json", td / "ml" / "dataset.npz", td / "ml" / "model_lin.json")
        assert "paired_bootstrap_rmse_a_minus_b" in e and e["metrics"]["n"] == 28
        dep = run("deploy", td / "ml" / "model.json", td / "ml" / "heldout.npz", td / "caseH" / "0" / "beta", "beta")
        assert dep["n_cells"] == 10 and M.read_openfoam_field(td / "caseH" / "0" / "beta").shape == (10,)
        co = run("coefficients", td / "ml" / "model.json", td / "ml" / "coeffs.json")
        assert abs(dict(zip(co["feature_names"], co["coefficients"]))["lambda1"] - 0.3) < 1e-5
        M.write_model_contract(td / "contracts" / "model.contract.json", producer="MLAgent", for_handoff="h-001",
                               features=spec["feature_names"], targets=["beta"], train_test_split=SPLIT, model_form="ridge",
                               training={"alpha": 1e-9, "seed": 0}, deployment={"mode": "runtime_table", "field": "beta"},
                               aposteriori={"qoi": "x_r", "tolerance": 0.5, "fidelity": "fine"},
                               library_calls=["ml_lib.build_dataset", "ml_lib.train", "ml_lib.deploy_table", "ml_lib.aposteriori_record"])
        assert run("contract-check", td / "contracts" / "model.contract.json")["verdict"] == "PASS"
        bad = run("aposteriori", td, "train_caseA", "x_r", 7.2, 5.5, 5.04, ok=False)
        assert "TRAINING" in bad["error"]
        row = run("aposteriori", td, "heldout_caseH", "x_r", 7.2, 5.5, 5.04, td / "ml" / "dataset.meta.json", '{"job_id": "1"}')
        assert row["phase"] == "aposteriori" and row["fidelity"] == "fine" and row["within_tolerance"] is True
        assert len((td / "results_db.jsonl").read_text().splitlines()) == 1
        ph = json.loads((td / "phases" / "aposteriori_result.json").read_text())
        assert ph["n_cases"] == 1 and ph["held_out"][0]["case_id"] == "heldout_caseH" and ph["job_ids"] == ["1"]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"  ok {t.__name__}")
    print(f"PASS tests/test_ml_lib.py: {len(tests)} tests")
