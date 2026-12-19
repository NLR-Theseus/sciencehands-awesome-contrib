"""Phase 3 of the system review (2026-11-11): the code findings of the six per-role surface reviews.

    python3 -m pytest tests/test_phase3_code.py -q

D4: run from the study root with the libraries staged flat in tools/, `gate.sh stationary`, `magnitude` and `judge`
did not find postprocess_lib (they looked only in cfd-postprocess-lib/ and a search), so every unsteady study was
INCONCLUSIVE. D11: `plot_comparison` could not plot Cp (the CLI passed no quantity and the default was Cf), `gate.sh
judge` checked every curve as Cf, and nothing plotted a campaign. CAMPIDENT passed a contract-derived plan only for a
Morris screen. Gate rows named a skill `cfd-environment` that does not exist. The case_lib card listed no `topology`,
the study-record card said every gate ends in `GATE PASS`, and run_gate_fixtures.sh could not find a gate in an
installed pack.

Nothing here touches a cluster, OpenFOAM or the network.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SK = REPO / "skills"
GATE = SK / "_gate" / "cfd" / "gate-cfd.sh"
PPLIB = SK / "_common" / "cfd" / "cfd-postprocess-lib" / "postprocess_lib.py"
CAMPLIB_DIR = SK / "_common" / "cfd-campaign-lib"
FIXTURE = CAMPLIB_DIR / "tests" / "fixtures" / "study_corrected"


def _row(out, name):
    """(status, detail) of a gate row, or (None, the whole output)."""
    m = re.search(rf"(?m)^  {re.escape(name)}\s+(PASS|FAIL|WARN|N/A|INFO)\s?(.*)$", out)
    return (m.group(1), m.group(2)) if m else (None, out)


def _series(path, x, y, quantity, coordinate="x/H", source="RANS/wallShearStress"):
    sign = "attached_positive" if quantity == "Cf" else "identity"
    with open(path, "w") as f:
        f.write(f"# quantity={quantity}; normalization=0.5*Ubar^2; coordinate={coordinate}; origin=declare; sign={sign}; "
                f"source={source}\n# {coordinate},{quantity}\n")
        f.writelines(f"{a:.10g},{b:.10g}\n" for a, b in zip(x, y))


XS = [9.0 * i / 39 for i in range(40)]
CF = [0.01 * math.cos(2 * math.pi * x / 9) - 0.002 for x in XS]   # attached, a bubble around x = 4.5, reattached
CP = [-1.0 + 0.2 * x for x in XS]                             # smooth Cp, crossing zero at x = 5


def _first_neg_to_pos(x, y):
    """By hand: the reattachment main_reattachment picks for CF (the first neg->pos crossing after the global minimum)."""
    i0 = min(range(len(y)), key=lambda i: y[i])
    for i in range(i0, len(y) - 1):
        if y[i] < 0 <= y[i + 1]:
            return x[i] + (x[i + 1] - x[i]) * (-y[i]) / (y[i + 1] - y[i])
    return None


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def run_in(self, cwd, *argv, env=None):
        p = subprocess.run([*map(str, argv)], cwd=cwd, capture_output=True, text=True, env=env)
        return p.returncode, p.stdout + p.stderr


class FlatToolsLayout(_Tmp):
    """D4: on the cluster the libraries sit flat in STUDY_ROOT/tools/ beside gate.sh, and the gate runs from STUDY_ROOT.
    stationary, magnitude and judge give a real verdict there, not 'postprocess_lib.py not found'."""

    def setUp(self):
        super().setUp()
        self.root = self.td / "study"
        (self.root / "tools").mkdir(parents=True)
        shutil.copy(GATE, self.root / "tools" / "gate.sh")
        shutil.copy(PPLIB, self.root / "tools" / "postprocess_lib.py")

    def gate(self, *args):
        return self.run_in(self.root, "bash", "tools/gate.sh", *args)

    def test_stationary_reads_the_flat_library(self):
        fc = self.root / "case" / "postProcessing" / "forceCoeffs" / "0"
        fc.mkdir(parents=True)
        t = [0.01 * i for i in range(1, 2001)]
        with open(fc / "forceCoeffs.dat", "w") as f:            # a drag coefficient settled on 1.2: a steady plateau
            f.write("# Time Cm Cd Cl Cl(f) Cl(r)\n")
            f.writelines(f"{x:.4f} 0 {1.2 + 0.3 * math.exp(-x):.8f} 0 0 0\n" for x in t)
        rc, out = self.gate("stationary", "case", "Cd")
        st, detail = _row(out, "STATIONARY")
        self.assertNotIn("not found", out)
        self.assertEqual(st, "PASS", out)
        self.assertIn("STEADY plateau", detail)
        self.assertNotIn("INCONCLUSIVE", out)

    def test_magnitude_and_judge_read_the_flat_library(self):
        _series(self.root / "cf_sa.csv", XS, CF, "Cf")
        _series(self.root / "cf_kepsilon.csv", XS, [1.1 * v for v in CF], "Cf")
        rc, out = self.gate("magnitude", "cf_sa.csv", "cf_kepsilon.csv")
        self.assertEqual(_row(out, "MAGNITUDE")[0], "PASS", out)
        xr = _first_neg_to_pos(XS, CF)
        (self.root / "run_manifest.json").write_text(json.dumps(
            {"models": {"sa": {"cf_csv": "cf_sa.csv"}}, "deliverable": {"reattachment": {"sa": round(xr, 3)}}}))
        rc, out = self.gate("judge", "run_manifest.json", "cf_sa.csv")
        self.assertNotIn("unavailable", out)
        self.assertEqual(_row(out, "MATCH:sa")[0], "PASS", out)


class JudgeChecksTheDeclaredQuantity(_Tmp):
    """D11, the analyst's rule 5 (`gate.sh judge`): a committed Cp curve is checked as Cp (its header says so), not
    failed as a single-signed Cf, and is not a model outside the task; a Cf curve still has its reattachment matched."""

    def test_a_cp_curve_is_checked_as_cp(self):
        _series(self.td / "cf_sa.csv", XS, CF, "Cf")
        _series(self.td / "cp_sa.csv", XS, CP, "Cp", source="wall_p_sample")
        xr = _first_neg_to_pos(XS, CF)
        (self.td / "run_manifest.json").write_text(json.dumps(
            {"models": {"sa": {"cf_csv": "cf_sa.csv"}}, "deliverable": {"reattachment": {"sa": round(xr, 3)}}}))
        rc, out = self.run_in(self.td, "bash", GATE, "judge", "run_manifest.json", "cf_sa.csv", "cp_sa.csv")
        self.assertEqual(_row(out, "QOI:sa:Cp")[0], "PASS", out)
        self.assertEqual(_row(out, "MATCH:sa")[0], "PASS", out)
        self.assertEqual(_row(out, "SCOPE")[0], "PASS", out)
        self.assertNotRegex(out, r"(?m)^  \S+\s+FAIL")
        self.assertEqual(rc, 0, out)

    def test_a_degenerate_cp_curve_still_fails(self):
        _series(self.td / "cp_sa.csv", XS, [0.5] * len(XS), "Cp", source="wall_p_sample")
        (self.td / "run_manifest.json").write_text(json.dumps({"models": {"sa": {"cf_csv": "cp_sa.csv"}}}))
        rc, out = self.run_in(self.td, "bash", GATE, "judge", "run_manifest.json", "cp_sa.csv")
        self.assertEqual(_row(out, "QOI:sa:Cp")[0], "FAIL", out)

    def test_a_cp_curve_never_stands_in_for_a_missing_cf_curve(self):
        # with a reported reattachment, a model with only a Cp curve has no Cf curve checked: SCOPE names it missing
        _series(self.td / "cf_sa.csv", XS, CF, "Cf")
        _series(self.td / "cp_sa.csv", XS, CP, "Cp", source="wall_p_sample")
        _series(self.td / "cp_kepsilon.csv", XS, CP, "Cp", source="wall_p_sample")
        xr = round(_first_neg_to_pos(XS, CF), 3)
        (self.td / "run_manifest.json").write_text(json.dumps(
            {"models": {"sa": {"cf_csv": "cf_sa.csv"}, "kepsilon": {"cf_csv": "cf_kepsilon.csv"}},
             "deliverable": {"reattachment": {"sa": xr, "kepsilon": xr}}}))
        rc, out = self.run_in(self.td, "bash", GATE, "judge", "run_manifest.json", "cf_sa.csv", "cp_sa.csv",
                              "cp_kepsilon.csv")
        st, detail = _row(out, "SCOPE")
        self.assertEqual(st, "FAIL", out)
        self.assertIn("kepsilon", detail)
        self.assertNotEqual(rc, 0, out)

    def test_a_cp_only_study_with_no_reattachment_passes(self):
        _series(self.td / "cp_sa.csv", XS, CP, "Cp", source="wall_p_sample")
        (self.td / "run_manifest.json").write_text(json.dumps({"models": {"sa": {"cf_csv": "cp_sa.csv"}}}))
        rc, out = self.run_in(self.td, "bash", GATE, "judge", "run_manifest.json", "cp_sa.csv")
        self.assertEqual(_row(out, "SCOPE")[0], "PASS", out)
        self.assertNotRegex(out, r"(?m)^  \S+\s+FAIL")
        self.assertEqual(rc, 0, out)


class PlotComparisonQuantity(_Tmp):
    """D11: `plot_comparison <manifest> [out.png] [Cf|Cp]`, the quantity defaulting to the one the curves declare."""

    def _manifest(self, q, y):
        _series(self.td / f"{q}_sa.csv", XS, y, q, source="wall_p_sample")
        _series(self.td / f"{q}_ref.csv", XS, [1.05 * v for v in y], q, source="reference/exp.dat")
        (self.td / "m.json").write_text(json.dumps({"study": "t", "models": {"sa": {"cf_csv": f"{q}_sa.csv"}},
                                                    "reference": {"cf_csv": f"{q}_ref.csv", "source": "exp"}}))

    def test_a_cp_series_plots_without_naming_the_quantity(self):
        self._manifest("Cp", CP)
        rc, out = self.run_in(self.td, sys.executable, PPLIB, "plot_comparison", "m.json", "cp.png")
        self.assertEqual(rc, 0, out)
        self.assertIn("seriescheck=PASS", out)
        self.assertNotRegex(out, r"'reattach': [0-9]")          # a Cp curve carries no reattachment marker
        self.assertGreater((self.td / "cp.png").stat().st_size, 0)
        rc, out = self.run_in(self.td, sys.executable, PPLIB, "plot_comparison", "m.json", "cp2.png", "Cp")
        self.assertEqual(rc, 0, out)
        rc, out = self.run_in(self.td, sys.executable, PPLIB, "plot_comparison", "m.json", "cp3.png", "Cf")
        self.assertEqual(rc, 1, out)
        self.assertIn("quantity=Cp != requested Cf", out)

    def test_a_cf_series_keeps_its_reattachment(self):
        self._manifest("Cf", CF)
        rc, out = self.run_in(self.td, sys.executable, PPLIB, "plot_comparison", "m.json", "cf.png")
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"'SA': \{'reattach': %.3f" % _first_neg_to_pos(XS, CF))


class PlotCampaign(_Tmp):
    """D11: `plot_campaign <results_db.jsonl> [out.png]` draws the objective by generation and the failure rate from
    the record. Known answer, by hand: start (anchor + screen) best 0.9 with 1 of 3 failed; generation 0 best 0.7 with
    1 of 2 failed; generation 1 best 0.75 (so the best so far stays 0.7) with none failed."""

    def test_the_numbers_come_from_the_record(self):
        rows = [("anchor_nominal", "anchor", None, 1.0), ("sc0", "screen", None, 0.9), ("sc1", "screen", None, None),
                ("g0a", "optimize", 0, 0.7), ("g0b", "optimize", 0, None), ("g1a", "optimize", 1, 0.75),
                ("conf", "confirm", None, 0.72)]
        db = self.td / "results_db.jsonl"
        db.write_text("".join(json.dumps({"eval_id": e, "phase": p, "generation": g, "fidelity": "coarse",
                                          "objective": o, "feasible": o is not None,
                                          "status": "converged" if o is not None else "failed"}) + "\n"
                              for e, p, g, o in rows))
        rc, out = self.run_in(self.td, sys.executable, PPLIB, "plot_campaign", "results_db.jsonl", "c.png")
        self.assertEqual(rc, 0, out)
        self.assertGreater((self.td / "c.png").stat().st_size, 0)
        self.assertIn("'best_so_far': [0.9, 0.7, 0.7]", out)
        self.assertIn("'best': {'eval_id': 'g0a', 'objective': 0.7}", out)
        rates = [float(v) for v in re.findall(r"'failure_rate': ([0-9.e-]+)", out)]
        self.assertEqual([round(r, 6) for r in rates], [round(1 / 3, 6), 0.5, 0.0])
        self.assertIn("'left_out': {'confirm': 1}", out)
        self.assertIn("dbcheck=PASS", out)


class CampIdentReadsTheContractsRung(_Tmp):
    """Architect B3: tuning_lib contract-check accepts a screen that is not Morris (with a warning), and the architect may
    not edit the contract, so plancheck CAMPIDENT takes the rung the contract's screen.method or
    screen.identifiability.individual names (OAT, Morris, Sobol, Jacobian/profile likelihood), not Morris alone."""

    def _plancheck(self, method, individual):
        d = self.td / f"s_{method}_{individual}".replace(" ", "_")
        shutil.copytree(FIXTURE, d)
        m = json.loads((d / "run_manifest.json").read_text())
        c = json.loads((d / "contracts" / "design.contract.json").read_text())
        for scr in (m["plan"]["campaign"]["screen"], c["screen"]):
            scr["method"] = method
            scr["identifiability"] = {"individual": individual, "joint": "hessian_active_set", "min_points_per_param": 5}
        m["plan"]["campaign"].pop("identifiability", None)      # no rung of the plan's own: the contract decides
        (d / "run_manifest.json").write_text(json.dumps(m, indent=2))
        (d / "contracts" / "design.contract.json").write_text(json.dumps(c, indent=2))
        return self.run_in(d, "bash", GATE, "plancheck", "run_manifest.json")[1]

    def test_sobol_oat_and_jacobian_screens_pass(self):
        for method, individual, rung in (("lhs", "sobol_first_order", "sobol"), ("oat", "elementary_effects", "OAT"),
                                         ("lhs", "jacobian_rank", "jacobian_profile"), ("morris+lhs", "morris_mu_star", "morris")):
            with self.subTest(method=method, individual=individual):
                st, detail = _row(self._plancheck(method, individual), "CAMPIDENT")
                self.assertEqual(st, "PASS", detail)
                self.assertIn(f"rung {rung}", detail)

    def test_a_screen_that_names_no_rung_still_fails(self):
        st, detail = _row(self._plancheck("lhs", "variance_of_samples"), "CAMPIDENT")
        self.assertEqual(st, "FAIL", detail)

    def test_a_sobol_sampling_sequence_is_not_the_sobol_rung(self):
        # a Sobol (QMC) sequence is how points are drawn, and identifies nothing; Sobol indices are the rung
        st, detail = _row(self._plancheck("scrambled_sobol_sequence", "none"), "CAMPIDENT")
        self.assertEqual(st, "FAIL", detail)
        for individual in ("sobol total indices", "saltelli"):
            with self.subTest(individual=individual):
                st, detail = _row(self._plancheck("scrambled_sobol_sequence", individual), "CAMPIDENT")
                self.assertEqual(st, "PASS", detail)
                self.assertIn("rung sobol", detail)


class RunGateFixturesInAnInstalledPack(_Tmp):
    """run_gate_fixtures.sh defaulted to ../../../_gate/cfd/gate-cfd.sh, which an installed pack does not have; there
    it drives the pack's own gate.sh (when that is the CFD gate)."""

    def test_the_installed_copy_finds_its_packs_gate(self):
        pack = self.td / "skills" / "cfd_worker"
        pack.mkdir(parents=True)
        shutil.copy(GATE, pack / "gate.sh")
        shutil.copytree(CAMPLIB_DIR, pack / "cfd-campaign-lib", ignore=shutil.ignore_patterns("__pycache__"))
        env = {k: v for k, v in os.environ.items() if k != "GATE"}
        rc, out = self.run_in(self.td, "bash", pack / "cfd-campaign-lib" / "tests" / "run_gate_fixtures.sh", env=env)
        self.assertNotIn("gate not found", out)
        self.assertEqual(rc, 0, out[-2000:])
        self.assertIn(">>> FIXTURE TEST PASS", out)

    def test_a_pack_whose_gate_is_not_the_cfd_gate_is_refused(self):
        pack = self.td / "skills" / "optimizer"
        pack.mkdir(parents=True)
        shutil.copy(SK / "_gate" / "gate-opt.sh", pack / "gate.sh")
        shutil.copytree(CAMPLIB_DIR, pack / "cfd-campaign-lib", ignore=shutil.ignore_patterns("__pycache__"))
        env = {k: v for k, v in os.environ.items() if k != "GATE"}
        rc, out = self.run_in(self.td, "bash", pack / "cfd-campaign-lib" / "tests" / "run_gate_fixtures.sh", env=env)
        self.assertEqual(rc, 2, out)
        self.assertIn("gate not found", out)


class VerdictRolesAreTheSpecs(unittest.TestCase):
    """STUDY_RECORD_SPEC §3: a verdict's role is plan, analyst or judge. The plan verifier left the CFD install (D7) and
    never wrote a `plan_verify` verdict through campaign_lib, so verdict_valid refuses that role."""

    def test_plan_verify_is_not_a_verdict_role(self):
        spec = importlib.util.spec_from_file_location("campaign_lib_p3", CAMPLIB_DIR / "campaign_lib.py")
        cl = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cl)
        self.assertEqual(set(cl.VERDICT_ROLES), {"plan", "analyst", "judge"})
        self.assertNotIn("plan_verifier", cl.KNOWN_READER_ROLES)
        with self.assertRaises(cl.CampaignError):
            cl.verdict_valid("nowhere_verdict.json", "nowhere.json", "plan_verify")


class PlanAnchorsNameTheirSource(_Tmp):
    """The cite-strip of the retired `litcheck`, on the architect's own plan: plancheck PLANEXPECT FAILs an
    expected_behavior anchor with no source unless it is flagged \"must_verify\": true. litcheck itself is gone (the
    literature.json it checked has no writer since cfd_literature was deleted), and the gate's mode list matches its
    dispatcher."""

    def _plancheck(self, mutate):
        d = self.td / "s"
        shutil.copytree(FIXTURE, d)
        m = json.loads((d / "run_manifest.json").read_text())
        mutate(m["plan"]["expected_behavior"]["anchors"][0])
        (d / "run_manifest.json").write_text(json.dumps(m, indent=2))
        return _row(self.run_in(d, "bash", GATE, "plancheck", "run_manifest.json")[1], "PLANEXPECT")

    def test_an_anchor_with_its_source_passes(self):
        st, detail = self._plancheck(lambda a: None)
        self.assertEqual(st, "PASS", detail)

    def test_an_unsourced_anchor_fails(self):
        st, detail = self._plancheck(lambda a: a.pop("source"))
        self.assertEqual(st, "FAIL", detail)
        self.assertIn("Cf_RMSE", detail)

    def test_an_unsourced_anchor_flagged_must_verify_passes(self):
        st, detail = self._plancheck(lambda a: (a.pop("source"), a.update(must_verify=True)))
        self.assertEqual(st, "PASS", detail)
        self.assertIn("must_verify", detail)

    def test_litcheck_is_gone_and_the_mode_list_matches_the_dispatcher(self):
        g = GATE.read_text()
        self.assertNotIn("litcheck", g)
        dispatch = re.findall(r"(?m)^  ([a-z]+)\)\s+check_\1 ", g)
        m = re.search(r"All (\d+) modes \([^)]*\): ([a-z ]+)", g)
        self.assertIsNotNone(m, "the gate's header lists its modes")
        self.assertEqual(int(m.group(1)), len(dispatch))
        self.assertEqual(set(m.group(2).split()), set(dispatch))


class ReaderRolesAreTheInstalledOnes(_Tmp):
    """The CFD team's literature reviewer is upstream's `literature_agent` (team_config.yaml); `cfd_literature` was a
    skill pack, deleted, never a role. `record_skill_read` warns on a role outside KNOWN_READER_ROLES, so the real name
    records without a warning and the retired one gets the warning."""

    def _record(self, role):
        sk = self.td / "sk" / "x" / "SKILL.md"
        sk.parent.mkdir(parents=True, exist_ok=True)
        sk.write_text("---\nname: x\ndescription: a test skill\n---\n# x\n")
        (self.td / "study").mkdir(exist_ok=True)
        p = subprocess.run([sys.executable, str(CAMPLIB_DIR / "campaign_lib.py"), "record_skill_read",
                            str(self.td / "study"), str(sk), "--role", role], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stderr

    def test_the_literature_agent_is_a_known_reader(self):
        team = (REPO / "agent_teams" / "cfd" / "team_config.yaml").read_text()
        self.assertRegex(team, r"(?m)^  literature_agent:$")
        self.assertNotIn("WARNING", self._record("literature_agent"))
        self.assertIn("is not one of", self._record("cfd_literature"))


class TextsNameWhatExists(unittest.TestCase):
    """The environment skill is `environment` (no `cfd-environment` exists); the case_lib card lists `topology`; the
    study-record card says how each gate ends (the ML and tuning gates end with '(verdict written to ...)', not
    'GATE PASS')."""

    def test_no_text_names_a_cfd_environment_skill(self):
        self.assertFalse((SK / "_common" / "cfd-environment").exists())
        self.assertTrue((SK / "_common" / "environment" / "SKILL.md").is_file())
        for f in (GATE, CAMPLIB_DIR / "campaign_lib.py", SK / "_common" / "cfd" / "casebook" / "CASEBOOK.md"):
            with self.subTest(file=str(f.relative_to(REPO))):
                self.assertNotIn("cfd-environment", f.read_text())

    def _cards(self):
        spec = importlib.util.spec_from_file_location("gen_usage_cards", REPO / "scripts" / "cfd" / "gen_usage_cards.py")
        g = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(g)
        texts, problems = g.build()
        self.assertEqual(problems, [])
        return {str(p.relative_to(REPO)): t for p, t in texts.items()}

    def test_the_generated_cards(self):
        cards = self._cards()
        case = cards["skills/cfd_worker/cfd-case-setup/USAGE.md"]
        self.assertIn("| `topology <case_dir>` |", case)
        self.assertNotIn("topology_requirements(read_boundary(", case)       # it takes the case dir
        rec = cards["skills/_common/cfd/cfd-study-record/USAGE.md"]
        self.assertIn("(verdict written to <file>)", rec)
        self.assertNotIn("The last line is the verdict", rec)
        self.assertIn("the lead runs the study's copy on the cluster", rec)
        self.assertNotIn("plan verifier", rec)
        pp = cards["skills/_common/cfd/cfd-postprocess-lib/USAGE.md"]
        self.assertIn("| `plot_comparison <manifest.json> [out.png] [Cf|Cp]` |", pp)
        self.assertIn("| `plot_campaign <results_db.jsonl> [out.png]` |", pp)


if __name__ == "__main__":
    unittest.main()
