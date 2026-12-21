"""The CFD run path of the 2026-11-10 offline dry run, group B (run_reviews/OFFLINE_DRY_RUN_2026-11-10.md: A1 A3 A4 A5
A6 A8 B27 B28).

    python3 -m pytest tests/test_group_b_cfd_run.py -q

A1: a continuation FATALed when the newest time folder held only wallShearStress, and nothing noticed (tee hid the exit
status, RUNFINAL read the first run's `End`). A3: the dry-run, array and continuation scripts forced `-parallel`, which
aborts at N = 1. A4: the dry-run and continuation scripts had no `cd`, so the libs check read nothing and said OK. A5:
nothing reconstructed the array's results, and `operatingpoint` read the initial condition in 0/. A6: `freshcheck` read
the newest .dat (often yPlus.dat) and counted lines. A8: plancheck TOOLS turned the documented nested
`tools.reference` into one string. B27: the default plateau window always failed its own span guard from N = 42 on.
B28: the prompt, the skill and the gate stated three convergence rules.

The scripts are run from their markdown, with shims for the OpenFOAM tools and the launcher that record each call.
Nothing here touches a cluster, OpenFOAM or the network.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_offline_suites as suite  # noqa: E402  (the shared helpers; a module import collects none of its tests)

REPO, SK = suite.REPO, suite.SK
GATE = SK / "_gate" / "cfd" / "gate-cfd.sh"
DRYRUN_MD = SK / "cfd_worker" / "cfd-experiment" / "references" / "dry-run-and-array.md"
CONT_MD = SK / "cfd_worker" / "cfd-convergence" / "references" / "continuation.md"
_row, _table = suite.DryRunGateFindings._row, suite.DryRunGateFindings._table

# Each shim appends "<name> <args> @<cwd>" to $CALLS. The solver prints a log's end and exits with $SOLVER_RC; the
# launcher drops its rank flag and runs the rest, so the solver shim sees `-parallel`.
SHIMS = {
    "simpleFoam": 'echo "simpleFoam $* @$PWD" >> "$CALLS"; echo "Time = 1"; echo; echo "End"; exit "${SOLVER_RC:-0}"',
    "mpirun": 'echo "mpirun $* @$PWD" >> "$CALLS"; shift 2; exec "$@"',
    "decomposePar": 'echo "decomposePar $* @$PWD" >> "$CALLS"',
    "reconstructPar": 'echo "reconstructPar $* @$PWD" >> "$CALLS"',
    "checkMesh": 'echo "checkMesh $* @$PWD" >> "$CALLS"; echo "Mesh OK."',
    "blockMesh": 'echo "blockMesh $* @$PWD" >> "$CALLS"',
}


def _snippets(md):
    """The bash blocks of a markdown file, dedented (a block inside a numbered list is indented)."""
    return [textwrap.dedent(b) for _, b in re.findall(r"(?ms)^( *)```bash\n(.*?)^\1```", md.read_text())]


def _fill(script, case, n):
    """The placeholders of the site glue and the case, filled for a run on the shims."""
    s = script.replace("<env_lines of the active site, verbatim and in order (cfd-hpc-site → HPC_SITES.md)>", ":")
    s = s.replace("{solver}=<solver>", "{solver}=simpleFoam").replace("<solver>", "simpleFoam")
    s = s.replace("<N>", str(n)).replace("<numberOfSubdomains>", str(n))
    s = re.sub(r"<the active site's launcher, \{n\}=(\S+?), \{solver\}=(\S+?)>", r"mpirun -np \1 \2 -parallel", s)
    s = re.sub(r"<absolute path of the [^>]*case dir>", str(case), s)
    s = s.replace("( <path0> <path1> ... )", f'( "{case}" )')
    code = "\n".join(ln for ln in s.splitlines() if not ln.lstrip().startswith("#"))
    left = re.findall(r"<[A-Za-z][^>]*>", code)
    assert not left, f"unfilled placeholders: {left}"
    return s


class _Scripts(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp())
        self.bin = self.td / "bin"
        self.bin.mkdir()
        for name, body in SHIMS.items():
            p = self.bin / name
            p.write_text("#!/bin/bash\n" + body + "\n")
            p.chmod(0o755)
        self.calls = self.td / "calls.log"
        self.case = self.td / "case"
        (self.case / "system").mkdir(parents=True)
        (self.case / "constant" / "polyMesh").mkdir(parents=True)
        (self.case / "constant" / "polyMesh" / "points").write_text("()\n")
        self.libs('("libfieldFunctionObjects.so")')
        self.away = self.td / "submit_dir"      # where sbatch starts: not the case
        self.away.mkdir()

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def libs(self, value):
        (self.case / "system" / "controlDict").write_text(
            f"application simpleFoam;\nfunctions\n{{\n    w\n    {{\n        libs {value};\n    }}\n}}\n")

    def run_script(self, script, solver_rc=0, task_id=None):
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", CALLS=str(self.calls), SOLVER_RC=str(solver_rc))
        if task_id is not None:
            env["SLURM_ARRAY_TASK_ID"] = str(task_id)
        p = subprocess.run(["bash", "-c", script], cwd=self.away, env=env, capture_output=True, text=True, timeout=60)
        calls = self.calls.read_text().splitlines() if self.calls.is_file() else []
        return p.returncode, p.stdout + p.stderr, calls

    @staticmethod
    def tools(calls):
        return [c.split()[0] for c in calls]


class DryRunScript(_Scripts):
    """A3 and A4 on the Step 3 dry-run of cfd-experiment."""

    def script(self, n):
        return _fill(_snippets(DRYRUN_MD)[0], self.case, n)

    def test_a3_serial_runs_the_solver_alone(self):
        rc, out, calls = self.run_script(self.script(1))
        self.assertEqual(rc, 0, out)
        self.assertIn("End", out)
        self.assertNotIn("decomposePar", self.tools(calls), calls)
        self.assertNotIn("mpirun", self.tools(calls), calls)
        self.assertEqual([c for c in calls if c.startswith("simpleFoam")], [f"simpleFoam  @{self.case}"], calls)

    def test_a3_parallel_decomposes_and_launches(self):
        rc, out, calls = self.run_script(self.script(2))
        self.assertEqual(rc, 0, out)
        self.assertIn(f"decomposePar -force @{self.case}", calls)
        self.assertIn(f"mpirun -np 2 simpleFoam -parallel @{self.case}", calls)

    def _solver_prints(self, *lines):
        body = 'echo "simpleFoam $* @$PWD" >> "$CALLS"; ' + "; ".join(f"echo {l!r}" for l in lines)
        (self.bin / "simpleFoam").write_text("#!/bin/bash\n" + body + "\n")

    def test_a3_parallel_passes_when_finalising_follows_end(self):
        self._solver_prints("sigFpe : Enabling floating point exception trapping (FOAM_SIGFPE).",   # a clean banner
                            "Time = 119.999999999993s", "", "End", "", "Finalising parallel run")   # End is not the last line
        rc, out, _ = self.run_script(self.script(2))
        self.assertEqual(rc, 0, out)
        self.assertIn("DRY-RUN PASS", out)

    def test_a3_a_log_without_end_fails(self):
        self._solver_prints("Time = 1")                                            # killed before End
        rc, out, _ = self.run_script(self.script(2))
        self.assertEqual(rc, 6, out)
        self.assertIn("DRY-RUN FAIL", out)

    def test_a4_the_libs_check_reads_the_case_not_the_submit_dir(self):
        self.libs("(fieldFunctionObjects)")                    # the bare word that FATALs
        rc, out, calls = self.run_script(self.script(2))
        self.assertEqual(rc, 4, out)
        self.assertIn("LIBS CHECK FAIL", out)
        self.assertNotIn("LIBS CHECK OK", out)
        self.assertEqual(calls, [])


class ArrayScript(_Scripts):
    """A3 and A5 on the Step 4 array script of cfd-experiment."""

    def script(self, n):
        return _fill(_snippets(DRYRUN_MD)[1], self.case, n)

    def test_a3_serial_case(self):
        rc, out, calls = self.run_script(self.script(1), task_id=0)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.tools(calls), ["simpleFoam"], calls)
        self.assertTrue((self.case / "log.simpleFoam").is_file())

    def test_a5_a_parallel_case_is_reconstructed_at_every_time(self):
        rc, out, calls = self.run_script(self.script(2), task_id=0)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.tools(calls), ["decomposePar", "mpirun", "simpleFoam", "reconstructPar"], calls)
        self.assertEqual(calls[-1], f"reconstructPar  @{self.case}")   # every time, not -latestTime

    def test_a_failed_solve_fails_the_task_and_is_not_reconstructed(self):
        rc, out, calls = self.run_script(self.script(2), solver_rc=1, task_id=0)
        self.assertNotEqual(rc, 0, out)
        self.assertNotIn("reconstructPar", self.tools(calls), calls)


class ContinuationScript(_Scripts):
    """A1, A3 and A4 on the continuation script of cfd-convergence Step 8."""

    def script(self, n):
        return _fill(_snippets(CONT_MD)[0], self.case, n)

    def first_run_log(self):
        log = self.case / "log.simpleFoam"
        log.write_text("Exec   : simpleFoam\nTime = 1\n\nEnd\n")
        return log

    def test_a1_a_failed_continuation_fails_the_job(self):
        log = self.first_run_log()
        rc, out, calls = self.run_script(self.script(2), solver_rc=1)
        self.assertNotEqual(rc, 0, out)                      # tee no longer hides the solver's exit status
        self.assertNotIn("reconstructPar", self.tools(calls), calls)
        self.assertTrue(log.read_text().startswith("Exec   : simpleFoam\nTime = 1\n\nEnd\n"))   # appended, kept whole

    def test_a3_serial_continuation(self):
        self.first_run_log()
        rc, out, calls = self.run_script(self.script(1))
        self.assertEqual(rc, 0, out)
        self.assertEqual(calls, [f"simpleFoam  @{self.case}"])

    def test_a4_a5_parallel_continuation_runs_in_the_case_and_reconstructs_its_new_times(self):
        log = self.first_run_log()
        rc, out, calls = self.run_script(self.script(2))
        self.assertEqual(rc, 0, out)
        self.assertEqual(calls, [f"mpirun -np 2 simpleFoam -parallel @{self.case}",
                                 f"simpleFoam -parallel @{self.case}", f"reconstructPar -newTimes @{self.case}"])
        self.assertEqual(log.read_text().count("End"), 2)    # the continuation's log is appended to the first run's
        self.assertFalse((self.away / "log.simpleFoam").exists())


class _Gate(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def gate(self, *args):
        p = subprocess.run(["bash", str(GATE), *map(str, args)], cwd=self.td, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def case(self, name, **kw):
        return suite.DryRunGateFindings._case(self, name, **kw)


class SolverLogPicker(_Gate):
    """The gates judge the log whose latest solver run started last, read from OpenFOAM's banner: never an older
    renamed log over a rerun that crashed at startup, and never the first job's log because a -postProcess run was
    appended to it later (review of group B, finding 1: real OF-10 cases cA, cB and cC)."""

    GOOD = ("Create time\n\nStarting time loop\n\nTime = 1\n\nsmoothSolver:  Solving for Ux, Initial residual = 1e-06, "
            "Final residual = 1e-09, No Iterations 1\nExecutionTime = 30 s  ClockTime = 31 s\n\nEnd\n")
    CRASH = "Create time\n\nCreate mesh for time = 0\n\n--> FOAM FATAL IO ERROR:\nUnknown patchField type badType\n"

    @staticmethod
    def _banner(exec_, t):
        return f"Build  : 10\nExec   : {exec_}\nDate   : Nov 10 2026\nTime   : {t}\nHost   : n1\nPID    : 1\n\n"

    def _picked(self, d):
        return _row(self.gate("runcheck", d)[1], "RUNLOG")[1].split(" (")[0].replace("solver log: ", "")

    def test_a_rerun_that_crashed_at_startup_is_judged_not_an_older_renamed_log(self):
        for name, renamed, crashed in (("cA", "log.simpleFoam.bak", "log.simpleFoam"),   # first run renamed, rerun crashed
                                       ("cB", "log.simpleFoam", "log.simpleFoam.2")):    # continuation crashed at startup
            with self.subTest(case=name):
                d = self.case(name)
                (d / renamed).write_text(self._banner("simpleFoam", "21:52:18") + self.GOOD)
                (d / crashed).write_text(self._banner("simpleFoam", "21:52:50") + self.CRASH)
                suite.DryRunGateFindings._age(d / crashed, 600)                 # the file times must not decide
                self.assertEqual(self._picked(d), crashed)
                self.assertEqual(_row(self.gate("runcheck", d)[1], "RUNFINAL")[0], "FAIL")

    def test_an_appended_post_process_run_is_not_a_solve(self):
        d = self.case("cC")
        (d / "log.simpleFoam").write_text(self._banner("simpleFoam", "21:52:18") + self.GOOD
                                          + self._banner("simpleFoam -postProcess -func yPlus", "21:59:05")
                                          + "Create time\n\nyPlus yPlus write:\n\nEnd\n")
        (d / "log.simpleFoam.2").write_text(self._banner("simpleFoam", "21:58:30") + self.GOOD)
        suite.DryRunGateFindings._age(d / "log.simpleFoam.2", 600)
        self.assertEqual(self._picked(d), "log.simpleFoam.2")


class LatestRunInTheLog(_Gate):
    """A1: runcheck RUNLATEST. The continuation appends to the first run's log, so RUNFINAL finds that run's `End`."""

    CONT = ("\n/*---------------------------------------------------------------------------*\\\n"
            "Build  : 10\nExec   : simpleFoam -parallel\n\nCreate time\n\nStarting time loop\n\nTime = 301\n\n")
    FATAL = ("[0] --> FOAM FATAL ERROR: \n[0] cannot find file \"processor0/250/p\"\n[0] \n"
             "[0]     From function Foam::fileOperations::uncollatedFileOperation::readStream\n"
             "[0] FOAM parallel run exiting\n")

    def test_a_fatal_continuation_fails(self):
        d = self.case("c")
        with open(d / "log.simpleFoam", "a") as f:
            f.write(self.CONT + self.FATAL)
        rc, out = self.gate("runcheck", d)
        self.assertEqual(_row(out, "RUNFINAL")[0], "PASS")          # why a row of its own is needed
        st, det = _row(out, "RUNLATEST")
        self.assertEqual(st, "FAIL", out)
        self.assertIn("FATAL", det)
        self.assertEqual(rc, 1)

    def test_a_continuation_that_never_ended_fails(self):
        d = self.case("k")
        with open(d / "log.simpleFoam", "a") as f:
            f.write(self.CONT + "Time = 302\n")                           # killed: no End, no FATAL
        st, det = _row(self.gate("runcheck", d)[1], "RUNLATEST")
        self.assertEqual(st, "FAIL")
        self.assertIn("never reached its own", det)

    def test_clean_runs_pass(self):
        one = self.case("one")
        self.assertEqual(_row(self.gate("runcheck", one)[1], "RUNLATEST")[0], "PASS")
        two = self.case("two")
        with open(two / "log.simpleFoam", "a") as f:
            f.write(self.CONT + "ExecutionTime = 40 s\n\nEnd\n\nFinalising parallel run\n")
        st, det = _row(self.gate("runcheck", two)[1], "RUNLATEST")
        self.assertEqual(st, "PASS")
        self.assertIn("latest of the 1 run", det)                  # one banner: the synthetic first run has none

    def test_a_good_rerun_after_a_crashed_continuation_passes(self):
        """The reviewer's q260: `tee -a` keeps the crashed continuation's FATAL, and the rerun after it ended."""
        d = self.case("rerun")
        with open(d / "log.simpleFoam", "a") as f:
            f.write(self.CONT + self.FATAL + self.CONT + "ExecutionTime = 40 s\n\nEnd\n\nFinalising parallel run\n")
        st, det = _row(self.gate("runcheck", d)[1], "RUNLATEST")
        self.assertEqual(st, "PASS", det)
        self.assertIn("latest of the 2 run", det)

    def test_the_texts_judge_the_latest_run_not_the_whole_log(self):
        """Finding 3 of the group B review: the cores said any FATAL in the log failed the case, so the rerun above
        was reported FAILED although RUNLATEST passed it."""
        flat = lambda p: " ".join(p.read_text().split())   # noqa: E731
        exp = flat(SK / "cfd_worker" / "cfd-experiment" / "SKILL.md")
        conv = flat(SK / "cfd_worker" / "cfd-convergence" / "SKILL.md")
        cont = flat(CONT_MD)
        self.assertIn("A FATAL, `nan`/`inf` or no `End` in the log's latest run (`RUNLATEST`) is a failed case", exp)
        self.assertIn("missing `End` or `nan`/`inf` in the log's latest run (`runcheck` RUNLATEST) is a FAILED run",
                      conv)
        self.assertIn("confirm the log's latest run ended cleanly (`runcheck` RUNLATEST)", conv)
        self.assertNotIn("ends with `End` and has no FATAL", conv)
        self.assertIn("the log's latest run ends `End` with no FATAL", cont)


class OperatingPointReadsASolvedField(_Gate):
    """A5: the newest reconstructed U at a solved time, never the initial condition in 0/."""

    @staticmethod
    def _u(path, mag):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("FoamFile\n{\n    version 2.0;\n    format ascii;\n    class volVectorField;\n    object U;\n}\n"
                        "dimensions [0 1 -1 0 0 0 0];\n\ninternalField nonuniform List<vector> 20\n(\n"
                        + "".join(f"({mag * (0.8 + 0.02 * i):.4f} 0 0)\n" for i in range(20))
                        + ");\n\nboundaryField\n{\n}\n")

    def driven(self, name):
        d = self.td / name
        (d / "system").mkdir(parents=True)
        (d / "system" / "fvConstraints").write_text("momentumSource\n{\n    type meanVelocityForce;\n"
                                                    "    Ubar (1 0 0);\n}\n")
        self._u(d / "0" / "U", 1.0)                          # a non-uniform start that looks driven
        return d

    def test_the_initial_condition_alone_fails(self):
        d = self.driven("ic")
        st, det = _row(self.gate("operatingpoint", d)[1], "OPPOINT")
        self.assertEqual(st, "FAIL")
        self.assertIn("0/ is the initial condition", det)

    def test_a_folder_a_function_object_wrote_alone_is_skipped(self):
        d = self.driven("fo")
        self._u(d / "100" / "U", 1.0)
        (d / "150").mkdir()
        (d / "150" / "wallShearStress").write_text("x\n")       # newest, but holds no U
        st, det = _row(self.gate("operatingpoint", d)[1], "OPPOINT")
        self.assertEqual(st, "PASS", det)
        self.assertTrue(det.startswith("100/U:"), det)

    def test_an_unreconstructed_newer_time_fails(self):
        d = self.driven("stale")
        self._u(d / "100" / "U", 1.0)
        self._u(d / "processor0" / "200" / "U", 0.2)
        st, det = _row(self.gate("operatingpoint", d)[1], "OPPOINT")
        self.assertEqual(st, "FAIL")
        self.assertIn("processor0 holds U at time 200", det)


class FreshcheckNamesItsFile(_Gate):
    """A6: freshcheck reads the named QoI file (or a pick it names), and counts unique times."""

    def run_case(self):
        d = self.case("run")
        wss = d / "postProcessing" / "wallShearStress1" / "0" / "wallShearStress.dat"
        wss.parent.mkdir(parents=True)
        wss.write_text("# Wall shear stress\n# Time patch min max\n" + "".join(
            f"{10 * (i + 1)} lowerWall (-0.61 -0.13 0) (0.09 0.07 0)\n" for i in range(250)))
        yp = d / "postProcessing" / "yPlus" / "0" / "yPlus.dat"     # written at write times only, and newest
        yp.parent.mkdir(parents=True)
        yp.write_text("# y+\n# Time patch min max average\n" + "".join(
            f"{500 * (i + 1)} lowerWall 0.5 40 9\n" for i in range(5)))
        suite.DryRunGateFindings._age(wss, 60)
        return d, wss

    def test_the_named_file_is_read_and_printed(self):
        d, wss = self.run_case()
        rc, out = self.gate("freshcheck", d, 200, 1234, "--qoi", "postProcessing/wallShearStress1/0/wallShearStress.dat")
        st, det = _row(out, "FRESHITERS")
        self.assertEqual(st, "PASS", out)
        self.assertIn("250 unique QoI times", det)
        self.assertIn(f"{wss}, the named QoI file", det)

    def test_unnamed_the_pick_is_the_qoi_history_not_yplus(self):
        d, wss = self.run_case()
        st, det = _row(self.gate("freshcheck", d, 200, 1234)[1], "FRESHITERS")   # the old call shape
        self.assertEqual(st, "PASS", det)
        self.assertIn(str(wss), det)
        self.assertIn("the gate's own pick", det)
        self.assertTrue((d / "verdict_freshcheck.json").is_file())

    def test_unique_times_not_lines(self):
        d = self.case("cont")
        # a continuation table: 150 times, of which the restart repeated the last 70 (220 rows)
        _table(d / "xr.dat", [1.0] * 150)
        with open(d / "xr.dat", "a") as f:
            f.write("".join(f"{50 * (i + 1)} 1.0\n" for i in range(80, 150)))
        st, det = _row(self.gate("freshcheck", d, 200, 1234, "--qoi", "xr.dat")[1], "FRESHITERS")
        self.assertEqual(st, "FAIL")
        self.assertIn("only 150 unique QoI times", det)

    def test_a_named_file_that_is_missing_fails(self):
        d, _ = self.run_case()
        st, det = _row(self.gate("freshcheck", d, 200, 1234, "--qoi", "nosuch.dat")[1], "FRESH")
        self.assertEqual(st, "FAIL")
        self.assertIn("not a file", det)

    # ---- finding 2 of the group B review: the wall-time test counted rows, and a named table has one per write ----
    def test_a_copied_case_fails_the_wall_time_with_and_without_the_table(self):
        d, _ = self.run_case()                     # its log: 300 iterations, ClockTime 312 s
        _table(d / "xr.dat", [1.0] * 12)
        for args in (("--qoi", "xr.dat"), ()):
            st, det = _row(self.gate("freshcheck", d, 10, 5, *args)[1], "FRESHWALLTIME")       # a 5 s job
            self.assertEqual(st, "FAIL", f"{args}: {det}")
            self.assertIn("ClockTime 312s", det)
        st, det = _row(self.gate("freshcheck", d, 10, 400, "--qoi", "xr.dat")[1], "FRESHWALLTIME")   # genuine
        self.assertEqual(st, "PASS", det)

    def test_without_a_clocktime_the_floor_is_on_the_iterations_solved(self):
        d, _ = self.run_case()
        log = d / "log.simpleFoam"
        log.write_text(re.sub(r"  ClockTime = \d+ s", "", log.read_text()))
        _table(d / "xr.dat", [1.0] * 12)
        st, det = _row(self.gate("freshcheck", d, 10, 2, "--qoi", "xr.dat")[1], "FRESHWALLTIME")
        self.assertEqual(st, "FAIL", det)              # 2 s for 300 solved iterations, though only 12 rows
        self.assertIn("300 iterations of the log's latest run", det)
        st, det = _row(self.gate("freshcheck", d, 10, 30, "--qoi", "xr.dat")[1], "FRESHWALLTIME")
        self.assertEqual(st, "PASS", det)

    # ---- finding 8 of the final review: `runApplication -s 2 <app>` logs a continuation in a new job as log.<app>.2 ----
    def test_a_continuation_in_a_suffixed_log_is_the_latest_run(self):
        d, _ = self.run_case()                     # log.simpleFoam: 300 iterations, ClockTime 312 s, the first job
        suite.DryRunGateFindings._age(d / "log.simpleFoam", 120)
        (d / "log.simpleFoam.2").write_text("Create time\n\nStarting time loop\n\n" + "".join(
            f"Time = {300 + i}\n\nGAMG:  Solving for p, Initial residual = 1e-06, Final residual = 1e-09, No Iterations 2\n"
            f"ExecutionTime = {0.5 * i:.1f} s  ClockTime = {i // 10} s\n\n" for i in range(1, 41)) + "\nEnd\n")
        (d / "log.simpleFoam.notes").write_text("restarted from 300 by hand\n")     # newer, but it ran no time loop
        st, det = _row(self.gate("freshcheck", d, 10, 6)[1], "FRESHWALLTIME")      # the continuation's 6 s job
        self.assertEqual(st, "PASS", det)
        self.assertIn("log.simpleFoam.2", det)


class PlancheckToolsNested(_Gate):
    """A8: TOOLS reads one nested level, `tools.reference = {name: path}` as cfd-plan has the architect write it."""

    def plan(self, staged):
        (self.td / "tools" / "reference").mkdir(parents=True)
        (self.td / "tools" / "gate.sh").write_text("#!/bin/bash\n")
        if staged:
            (self.td / "tools" / "reference" / "cf.csv").write_text("x,cf\n0,1\n")
        m = self.td / "run_manifest.json"
        m.write_text(json.dumps({"plan": {"environment": {"tools": {
            "gate_sh": "tools/gate.sh", "reference": {"cf": "tools/reference/cf.csv"}}}}}))
        return m

    def test_a_staged_nested_reference_passes(self):
        st, det = _row(self.gate("plancheck", self.plan(True))[1], "TOOLS")
        self.assertEqual(st, "PASS", det)
        self.assertIn("2 staged tool path(s)", det)

    def test_a_missing_nested_reference_is_named(self):
        st, det = _row(self.gate("plancheck", self.plan(False))[1], "TOOLS")
        self.assertEqual(st, "FAIL")
        self.assertIn("tools/reference/cf.csv", det)
        self.assertNotIn("{", det)


class PlateauWindowDefault(unittest.TestCase):
    """B27: the default window spans the 10 % the span guard asks for, on any evenly spaced history."""

    MD = SK / "cfd_worker" / "cfd-convergence" / "references" / "plateau-math.md"

    def test_the_default_passes_its_own_span_guard(self):
        """A flat series on evenly spaced writes is a plateau with the window the skill states as the default, and
        with the code's own default (an empty `<window_M>`), for N from 5 up and integer or float time steps."""
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy not installed")
        import contextlib
        import io
        import math
        core = (SK / "cfd_worker" / "cfd-convergence" / "SKILL.md").read_text()
        expr = re.search(r"`window_M` \(default `([^`]+)`", core).group(1)
        expr = expr.replace("·", "*").replace("−", "-").replace("ceil", "math.ceil")
        code = re.search(r"```python\n(.*?)```", self.MD.read_text(), re.S).group(1)
        code = code.replace("<QOI_COL>", "1").replace('"<qoi_tol>"', '"0.01"').replace("<qoi_name>", "q")
        bad = []
        with tempfile.TemporaryDirectory() as td:
            table = Path(td) / "q.dat"
            for dt, t0 in ((50, 50), (0.001, 0.001), (1e-4, 3e-4)):
                for n in [*range(5, 130), 401, 1001, 2001, 4999]:
                    np.savetxt(table, np.column_stack([t0 + dt * np.arange(n), np.ones(n)]))
                    for w in (str(int(eval(expr, {"math": math, "N": n}))), ""):
                        buf = io.StringIO()
                        try:
                            with contextlib.redirect_stdout(buf):
                                exec(code.replace("<QOI_TABLE>", str(table)).replace('"<window_M>"', repr(w)), {})
                        except SystemExit:
                            pass
                        except Exception as e:                       # noqa: BLE001 (a crash is a failure too)
                            bad.append((dt, n, w, repr(e)))
                            continue
                        res = json.loads(buf.getvalue())
                        if not res.get("qoi_plateau"):
                            bad.append((dt, n, w, res.get("reason")))
        stated = [b for b in bad if b[2]]
        self.assertEqual(stated[:6], [], f"the stated default fails {len(stated)} histories")
        self.assertEqual(bad[:6], [], f"the code's default fails {len(bad)} histories")

    def test_the_skill_states_the_same_default(self):
        core = (SK / "cfd_worker" / "cfd-convergence" / "SKILL.md").read_text()
        self.assertIn("`window_M` (default `max(5, ceil(0.1·(N−1)) + 1)`", core)
        self.assertNotIn("N//10", core)


class OneStatementOfWhatDecides(unittest.TestCase):
    """B28: the gates decide; the skill's table guides; the prompt points at the skill instead of restating numbers."""

    @staticmethod
    def flat(p):
        return " ".join(p.read_text().split())

    def test_the_prompt_restates_no_numbers(self):
        prompt = self.flat(REPO / "agent_teams" / "cfd" / "prompts" / "cfd_worker_system_prompt.aa.j2")
        line = re.search(r"- Dual-gate convergence:.*?never the signal\.", prompt).group(0)
        self.assertNotRegex(line, r"\d\s*%|last-\d")
        self.assertIn("`residualfloor` AND `converged`", line)
        self.assertIn("`cfd-convergence`", line)

    def test_the_skill_says_what_decides_and_what_only_guides(self):
        core = self.flat(SK / "cfd_worker" / "cfd-convergence" / "SKILL.md")
        self.assertIn("**What decides: two gates; run BOTH.** `gate.sh converged <case> <100·qoi_tol> <window_M>", core)
        self.assertIn("## Typical residual floors (guidance; `residualfloor` decides)", core)
        self.assertIn("never a FAIL of its own", core)
        for gone in ("spread under 5 %", "[tol% = 2] [window = 5]", "hold every solved field to the table's floor"):
            self.assertNotIn(gone, core)

    def test_cfd_stats_defers_to_the_gates(self):
        stats = self.flat(SK / "cfd_analyst" / "cfd-stats" / "SKILL.md")
        self.assertIn("It describes the tail and never decides convergence", stats)
        self.assertNotIn("last-5 drift **< 2%**", stats)


class CfdStatsDescribesAndTheGatesDecide(_Gate):
    """Findings 1 and 4 of the group B review. cfd-stats (installed for the analyst and the judge) printed a per-field
    "converged" verdict that is False on a run whose residualfloor passed, and its snippet crashed (`log.splitlines`,
    `hist.items` uncalled). Its Pattern 2 pointed at cfd-convergence, a skill those roles lack, and forbade 5 % although
    cfd-convergence sets 5 % for exploratory runs."""

    MD = SK / "cfd_analyst" / "cfd-stats" / "SKILL.md"

    def section(self, n):
        text = self.MD.read_text()
        a = text.index(f"## Pattern {n} ")
        return text[a:text.index("\n## Pattern ", a + 1)]

    def test_pattern_1_runs_and_judges_no_convergence(self):
        d = self.case("run")
        self.assertEqual(_row(self.gate("residualfloor", d)[1], "RESIDFLOOR")[0], "PASS")
        code = re.search(r"```python\n(.*?)```", self.section(1), re.S).group(1).replace("<LOG_TXT>", str(d / "log.simpleFoam"))
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exec(code, {})
        out = json.loads(buf.getvalue())
        self.assertEqual(sorted(out["residual_tails"]), ["Ux", "p"])
        self.assertNotIn('"converged"', buf.getvalue())
        self.assertIn("gate.sh residualfloor and gate.sh converged decide", out["convergence"])

    def test_pattern_1_use_when_names_the_gates(self):
        use = " ".join(self.section(1).split("**Source:**")[0].split())
        self.assertIn("`gate.sh residualfloor` and `gate.sh converged` decide", use)
        self.assertNotIn("asks whether the run reached steady-state", use)

    def test_pattern_2_grades_at_the_records_tolerance(self):
        sec = " ".join(self.section(2).split())
        self.assertNotIn("cfd-convergence", sec)                    # not installed for the analyst or the judge
        self.assertIn("Grade at the tolerance and window the record names", sec)
        self.assertIn("`verdict_converged.json` keeps in its `args`", sec)
        self.assertNotIn("NEVER grade convergence at a looser 5%", sec)
        self.assertNotRegex(sec, r"abs\(drift\) < 0\.0\d")         # no tolerance of its own in the snippet
        self.assertNotIn("cfd-convergence` Step", self.MD.read_text())


class WallShearBlockWritesNoFieldFolders(unittest.TestCase):
    """A1: the verified wall-shear block writes no time folder of its own, and keeps its dense timeStep history."""

    def test_objects_is_empty_and_the_cadence_stays(self):
        text = (SK / "cfd_worker" / "cfd-case-setup" / "references" / "qoi-function-objects.md").read_text()
        block = re.search(r"(?ms)^wallShearStress1\n\{\n(.*?)^\}", text).group(1)
        self.assertRegex(block, r"(?m)^\s*objects\s*\(\s*\)\s*;")
        self.assertRegex(block, r"(?m)^\s*writeControl\s+timeStep\s*;")
        self.assertNotIn("writeTime", block)


if __name__ == "__main__":
    unittest.main()
