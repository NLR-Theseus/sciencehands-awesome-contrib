#!/usr/bin/env python3
"""Generate the USAGE.md cards that agents read INSTEAD of library and gate source.

    python3 scripts/gen_usage_cards.py          # (re)write every card
    python3 scripts/gen_usage_cards.py --check  # exit 1 if a card is stale or names something that does not exist

Why: on the 2026-10-09 runs agents spent most of their steps learning our tools from source (one consult used 87% of
470 actions reading code and hit the step cap; a lead called a function that does not exist). A card lists every
command, every public function with its exact signature, and the record files each tool writes.

What is generated from the code (cannot drift): function signatures and first docstring lines, gate modes and the
rows each mode emits, the FAIL/WARN conditions of the ML and tuning gates. What is written here by hand (checked):
the command-line table and short recipes. --check verifies every listed command appears in the library's dispatcher
and every function a recipe names exists.
"""
from __future__ import annotations

import importlib.util
import inspect
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SK = REPO / "skills"
HEADER = ("Generated from the code by `scripts/gen_usage_cards.py`; do not edit by hand (a test fails if this card "
          "and the code disagree).\n**Read this card instead of the source.** Everything below is the exact interface.\n")

# ---------------------------------------------------------------------------------------------------------------
# Hand-written parts: command-line tables, recipes and function grouping. Everything else is read from the code.
# ---------------------------------------------------------------------------------------------------------------
LIBS = [
    dict(
        mod="campaign_lib", path=SK / "_common/cfd-campaign-lib/campaign_lib.py",
        purpose="the study record and campaign machinery: skill reads, results DB, state and phase files, lockbox, "
                "running a generation as a job array, the judge's deterministic runner, environment resolution.",
        cli=[
            ("selftest", "known-answer suite (no cluster, no OpenFOAM)"),
            ("record_skill_read <study_dir> <SKILL.md> [<SKILL.md> ...] --role <your_role> [--note <text>]",
             "record that you OPENED these skills (one call per phase, several paths at once)"),
            ("skills_read <study_dir>", "print skills_read.json"),
            ("read_db <results_db.jsonl>", "print every results-DB row as one JSON line"),
            ("judge-checks <study_root> [--manifest run_manifest.json] [--report report.md]",
             "deterministic judge runner -> verdicts/judge_checks.json (exit 1 if its floor is FAIL)"),
            ("resolve_env <study_root> <run_manifest.json>", "provision / resolve plan.environment; exit 1 if anything is unavailable"),
            ("lockbox-record <study_root> --purpose <text> --by <role> --phase <phase> --cases <a,b>",
             "record a held-out contact BEFORE it happens"),
            ("lockbox-status <study_root>", "print lockbox.json"),
        ],
        recipes="""- **Record the skills you opened** (once per phase):
  `python3 campaign_lib.py record_skill_read <study_dir> <path/SKILL.md> <path/SKILL.md> --role cfd_worker`
- **Read the results DB / find the best row:** `read_db(db_path)` returns the rows; `incumbent(db_rows, fidelity)`
  returns the best feasible row at that fidelity. (`db_rows` is a parameter name here, not a function.)
- **Append a result row:** `db_append(db_path, row)` (validated by `validate_db_row(row)`).
- **State and phase records:** `write_state(study_root, state)`, `read_state(study_root)`,
  `write_phase_result(study_root, phase, payload)`, `require_phase(study_root, phase)`.
- **Run one generation on the cluster as code:** `run_generation(...)` stages, submits one job array, waits and
  harvests into the DB; the pieces are `stage_generation`, `write_array_script`, `submit_array`, `wait_array`,
  `harvest_generation`.
- **Held-out data:** `lockbox_init(...)` once, then `lockbox_record(...)` before every contact.
- **Before the judge:** `python3 campaign_lib.py judge-checks <study_root> --report report.md`.""",
        groups=[
            ("Skill reads", ["record_skill_read", "record_skill_reads", "read_skills_read", "skills_read_problems"]),
            ("Results database (results_db.jsonl)", ["read_db", "db_append", "validate_db_row", "incumbent", "db_range",
                                                     "x0_from_db", "eval_basis", "migrate_legacy_db"]),
            ("State and phase records", ["read_state", "write_state", "write_phase_result", "phase_result_path",
                                         "require_phase", "record"]),
            ("Running a generation on the cluster", ["run_generation", "stage_generation", "warm_start_case",
                                                     "set_controldict", "write_run_script", "write_array_script",
                                                     "sbatch_directives", "site_env_lines", "launcher_cmd", "submit_array",
                                                     "wait_array", "array_states", "completed_task_ids", "harvest_scores",
                                                     "harvest_generation", "score_status", "checkpoint_write",
                                                     "checkpoint_read", "stop_check", "expand_design"]),
            ("Multi-case suites", ["load_suite", "validate_suite", "stage_suite_generation", "harvest_suite_generation",
                                   "aggregate_suite", "aggregate"]),
            ("Bounds, anchor and sensitivity", ["bound_report", "validate_anchor", "check_sensitivity", "sensitivity_report"]),
            ("Held-out data (lockbox)", ["lockbox_init", "lockbox_record", "lockbox_read", "lockbox_violations"]),
            ("Judge and verdicts", ["judge_checks", "verdict_evidence_problems", "verdict_valid"]),
            ("Environment", ["resolve_environment"]),
        ],
    ),
    dict(
        mod="tuning_lib", path=SK / "_common/cfd-tuning-lib/tuning_lib.py",
        purpose="the parameter-tuning specialist's machinery: the design contract, Morris+LHS screening, "
                "identifiability, CMA-ES ask/tell, stop rules and the near-bound report.",
        cli=[
            ("selftest", "known-answer suite"),
            ("deps", "install SALib / scipy / cma once (pip) and print versions"),
            ("contract-check <contract.json> [--baseline <handoffs/h-NNN.request.json>]",
             "validate a design contract (THE contract check; exit 2 on a problem)"),
            ("screen --contract <contract.json> [--out <design.json>]", "Morris + LHS design (+ anchor) from the contract"),
            ("identify --contract <contract.json> --db <results_db.jsonl> [--out <verdict.json>] [--phases <a,b>]",
             "identifiability verdict from the screen rows"),
            ("ask --contract <contract.json> --state <state.pkl> [--db <results_db.jsonl>] [--verdict <verdict.json>] [--array-width <n>]",
             "propose one CMA-ES generation (initialised from the DB incumbent when there is no state)"),
            ("tell --db <results_db.jsonl> --state <state.pkl> [--contract <contract.json>] [--baseline <b.json>] [--array-width <n>]",
             "feed the pending generation back from the DB, then evaluate the stop rules"),
            ("stop --contract <contract.json> --db <results_db.jsonl> [--state <state.pkl>] [--baseline <b.json>] [--out <o.json>]",
             "evaluate the stop rules against the DB"),
            ("bounds --contract <contract.json> --db <results_db.jsonl> [--out <o.json>]", "near-bound report over feasible rows"),
        ],
        recipes="""- **Write and check the design contract:** build the fields, call `write_contract(path, ...)` (it validates
  first), then `python3 tuning_lib.py contract-check contracts/design.contract.json --baseline handoffs/h-001.request.json`.
  This is the contract check; your own gate.sh has no contract mode. Field meanings: `STUDY_RECORD_SPEC.md` §6
  (in the cfd-study-record skill directory).
- **Screen:** `python3 tuning_lib.py screen --contract <c> --out phaseA_screen/design.json`, run the points, then
  `python3 tuning_lib.py identify --contract <c> --db results_db.jsonl --out identifiability_verdict.json`.
- **Optimize:** `ask` -> run the batch -> `tell` (which also checks the stop rules) -> repeat; `bounds` reports
  coefficients sitting on a bound.
- **Reading rows here:** `db_rows(db_path)` reads the DB in this library (in campaign_lib the reader is `read_db`).""",
        groups=[
            ("Dependencies", ["ensure_deps", "dep_versions"]),
            ("Design contract", ["write_contract", "validate_contract"]),
            ("Screening and identifiability", ["screen_design", "identifiability"]),
            ("CMA-ES (ask / tell)", ["cmaes_init", "cmaes_ask", "cmaes_tell", "cmaes_restart", "batch_size", "save_state",
                                     "load_state", "state_summary"]),
            ("Results and stopping", ["db_rows", "db_append", "incumbent", "stop_check", "bound_report"]),
        ],
        skip={"main"},
    ),
    dict(
        mod="ml_lib", path=SK / "_common/cfd-ml-lib/ml_lib.py",
        purpose="CFD+ML: features from fields, datasets, training, evaluation, the model contract, deployment and a-posteriori records.",
        cli=[
            ("selftest", "known-answer suite"),
            ("deps", "install optional packages once and print versions"),
            ("dataset <spec.json> <out_prefix> [role]", "build a dataset from case fields"),
            ("train <dataset.npz> <model_form> <out_model> [hyper]", "train a model"),
            ("evaluate <model> <dataset.npz> [model_b]", "evaluate one model, or compare two"),
            ("deploy <model> <dataset.npz> <out_field> [field_name] [clip_lo clip_hi]", "write the model's field for the solver"),
            ("coefficients <model> <out.json>", "export model coefficients"),
            ("contract-check <model.contract.json>", "validate a model contract (THE contract check for ML)"),
            ("aposteriori <study_root> <case_id> <qoi> <baseline> <corrected> <reference> [dataset.meta.json] [extra_json]",
             "record an a-posteriori (in-solver) evaluation"),
        ],
        recipes="""- **Contract:** `write_model_contract(...)`, then `python3 ml_lib.py contract-check contracts/model.contract.json`.
- **Data -> model -> score:** `dataset` -> `train` -> `evaluate` on the command line, or `build_dataset`, `train`,
  `evaluate` in Python; `check_split` guards the split.
- numpy is imported at load; on a machine without it run `python3 ml_lib.py deps` first.""",
        groups=[
            ("Dependencies", ["ensure_deps"]),
            ("Fields and data", ["read_openfoam_field", "read_cell_centres", "read_nu", "load_case_features",
                                 "features_from_gradients", "build_dataset", "save_dataset", "load_dataset", "check_split"]),
            ("Model", ["train", "evaluate", "paired_bootstrap_ci", "save_model", "load_model"]),
            ("Model contract", ["write_model_contract", "validate_model_contract", "validate_model_contract_dict"]),
            ("Deployment and a-posteriori", ["deploy_coefficients", "deploy_table", "write_openfoam_field", "aposteriori_record"]),
        ],
        skip={"main"},
    ),
    dict(
        mod="postprocess_lib", path=SK / "_common/cfd-postprocess-lib/postprocess_lib.py",
        purpose="extracting and checking quantities of interest: wall Cf / Cp, derived Cf from mean fields, "
                "reattachment, profiles, forces, stationarity, series checks and comparison plots.",
        cli=[
            ("extract_cf <wall_shear_sample> [Ubar=1.0] [out.csv]", "Cf along a wall from a wallShearStress sample"),
            ("extract_cp <wall_p_sample> [Ubar=1.0] [p_ref=0.0] [out.csv]", "Cp along a wall"),
            ("derive_cf <meanfield> <Re> <Ubar> <out.csv>", "Cf derived from a DNS/LES mean field"),
            ("reattach <cf.csv> [sep=0.5]", "reattachment / zero crossings of a Cf series"),
            ("sensitivity derive_cf <meanfield> <Re> <Ubar>", "how much the derived Cf depends on the near-wall stencil"),
            ("qoicheck <series.csv> [quantity=Cf]", "integrity check of one extracted series"),
            ("seriescheck <quantity> <a.csv> <b.csv> [...]", "conventions agree across series (header, normalisation)"),
            ("magnitude <a.csv> <b.csv> [...]", "magnitude advisory across curves"),
            ("plot_comparison <manifest.json> [out.png]", "comparison plot from the manifest"),
            ("plot_profiles <manifest.json> [out.png]", "profile plot from the manifest"),
            ("profile <field> <x_station> [col]", "sample a profile at one station"),
            ("reynolds <rms_field> <x_station> [component]", "Reynolds-stress profile at one station"),
            ("forces <forceCoeffs_dir> [coeff=Cd] [tol]", "force-coefficient summary"),
            ("stationary <forceCoeffs_dir|series.csv> [coeff_or_col=Cd] [tol]", "is an unsteady signal stationary"),
            ("selftest", "known-answer suite (no OpenFOAM, no cluster)"),
        ],
        recipes="""- **Cf on a wall:** `python3 postprocess_lib.py extract_cf <sample> <Ubar> cf.csv`, then `qoicheck cf.csv Cf`.
- **Compare curves fairly:** `seriescheck Cf model.csv reference.csv` before any RMSE.""",
        groups=[
            ("Wall quantities", ["extract_cf", "extract_cp", "derive_cf_from_meanfield", "derive_cp_from_meanfield",
                                 "read_convention", "recipe_sensitivity"]),
            ("Derived quantities", ["all_crossings", "main_reattachment", "sample_profile", "extract_reynolds",
                                    "extract_forces", "forces_summary", "assess_stationarity"]),
            ("Checks", ["qoicheck", "seriescheck", "magnitude_advisory"]),
            ("Output and plots", ["write_series_csv", "plot_comparison", "plot_profiles"]),
        ],
        skip={"main"},
    ),
    dict(
        mod="case_lib", path=SK / "cfd_worker/cfd-case-setup/case_lib.py",
        purpose="what a case's mesh topology requires of its setup (read from constant/polyMesh/boundary).",
        cli=[("selftest", "known-answer suite")],
        recipes="- `topology_requirements(read_boundary(<case>/constant/polyMesh/boundary))` lists what the setup must provide "
                "(e.g. a driving force for a streamwise-periodic domain).",
        groups=[("Topology", ["read_boundary", "topology_requirements"])],
        skip={"main"},
    ),
]

# Record files: who writes each one and with which call (checked: every function named must exist).
RECORD_FILES = [
    ("STATE.json", "lead", "`campaign_lib.write_state` / `read_state`", "§2"),
    ("skills_read.json", "every reader", "`campaign_lib.py record_skill_read ... --role <you>`", "§3.2"),
    ("results_db.jsonl", "worker (through the generation driver)", "`campaign_lib.db_append`, `read_db`, `validate_db_row`", "§4"),
    ("handoffs/h-NNN.request.json / .response.json", "lead / specialist",
     "no library writer yet: write per §5 and take every timestamp from `date -u +%Y-%m-%dT%H:%M:%SZ`, never type one", "§5"),
    ("contracts/design.contract.json", "parameter_tuning_agent", "`tuning_lib.write_contract`; check `tuning_lib.py contract-check`", "§6"),
    ("contracts/model.contract.json", "machine_learning_agent", "`ml_lib.write_model_contract`; check `ml_lib.py contract-check`", "§6"),
    ("phases/<phase>_result.json", "the producing sub-agent", "`campaign_lib.write_phase_result`; consumer: `require_phase`", "§7"),
    ("lockbox.json", "lead", "`campaign_lib.lockbox_init` once, `lockbox-record` before each contact", "§3.1"),
    ("verdicts/judge_checks.json", "judge (runner)", "`campaign_lib.py judge-checks <study_root>`", "§3.1"),
    ("verdicts/*_verdict.json", "analyst / judge / plan verifier", "written per the §3 schema; checked by `verdict_evidence_problems`", "§3"),
    ("provenance/overlay.json", "architect", "a copy of the installed skills/OVERLAY_MANIFEST.json", "§3.1"),
]

GATES = [("gate-cfd.sh", "CFD (lead, architect, worker, analyst, judge, plan verifier)"),
         ("gate-ml.sh", "machine_learning_agent"), ("gate-opt.sh", "parameter_tuning_agent")]


# ---------------------------------------------------------------------------------------------------------------
def _load(mod, path):
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(mod, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _short(v, n=24):
    r = repr(v)
    return r if len(r) <= n else r[: n - 3] + "..."


def _sig(f):
    try:
        sig = inspect.signature(f)
    except (TypeError, ValueError):
        return "(...)"
    parts, star = [], False
    for p in sig.parameters.values():
        if p.kind == p.KEYWORD_ONLY and not star:
            parts.append("*"); star = True
        if p.kind == p.VAR_POSITIONAL:
            parts.append("*" + p.name); star = True; continue
        if p.kind == p.VAR_KEYWORD:
            parts.append("**" + p.name); continue
        parts.append(p.name if p.default is p.empty else f"{p.name}={_short(p.default)}")
    return "(" + ", ".join(parts) + ")"


_CASEREF = re.compile(r"\s*\((?:issue|PR|pull|job)?\s*#?\d{2,8}\)|\s*\b(?:issues?|PRs?|pull|jobs?|arrays?)\s*#?\d{2,8}\b|\s*#\d{2,4}\b", re.I)


def _clean(t):
    """Cards live on the general skill surface: keep the mechanism, drop case/issue/job numbers (check_skill_loading)."""
    return re.sub(r"\s+", " ", _CASEREF.sub("", t)).strip()


def _doc1(f):
    d = (f.__doc__ or "").strip()
    return _clean(d.split("\n\n")[0])[:200] if d else "(no docstring)"


def lib_card(cfg):
    m = _load(cfg["mod"], cfg["path"])
    fns = {n: f for n, f in inspect.getmembers(m, inspect.isfunction)
           if not n.startswith("_") and f.__module__ == cfg["mod"] and n not in cfg.get("skip", set())}
    out = [f"# {cfg['mod']}.py — usage card\n", HEADER, f"**What it is for:** {cfg['purpose']}\n",
           f"## Command line: `python3 {cfg['mod']}.py <command> ...`\n", "| Command | What it does |", "|---|---|"]
    out += [f"| `{c}` | {w} |" for c, w in cfg["cli"]]
    out += ["", "## Common recipes\n", cfg["recipes"].strip(), "", "## Functions by task (Python: `import " + cfg["mod"] + "`)"]
    seen = set()
    for title, names in cfg["groups"]:
        out += ["", f"### {title}"]
        for n in names:
            if n in fns:
                out.append(f"- `{n}{_sig(fns[n])}` — {_doc1(fns[n])}"); seen.add(n)
    rest = sorted(set(fns) - seen)
    if rest:
        out += ["", "### Other public functions"] + [f"- `{n}{_sig(fns[n])}` — {_doc1(fns[n])}" for n in rest]
    return "\n".join(out) + "\n", m, fns


def _gate_cfd_modes(src):
    usage = re.search(r'\*\) echo "usage: (gate\.sh .*?)"; exit 2', src).group(1)
    items = [x.strip() for x in re.split(r"\s\|\s(?=gate\.sh )", usage)]
    args = {}
    for it in items:
        m = re.match(r"gate\.sh (\S+)\s*(.*)", it)
        if m:
            args[m.group(1)] = m.group(2)
    disp = re.findall(r"^\s+([a-z]+)\)\s+(check_\w+) \"\$@\"", src, re.M)
    starts = [(mm.group(1), mm.start()) for mm in re.finditer(r"^(\w+)\(\) \{", src, re.M)]
    end_all = src.find('\nmode="${1:-}"')
    bodies = {}
    for i, (name, st) in enumerate(starts):
        en = starts[i + 1][1] if i + 1 < len(starts) else end_all
        bodies[name] = src[st:en]
    rx = re.compile(r'\brow ([A-Z][A-Z0-9_]+)\b|(?:emit|warn|add)\(\s*"([A-Z][A-Z0-9_]+)"|print\(f?"([A-Z][A-Z0-9_]+)(?:\\t|\|)'
                    r'|rows\.append\(\(\s*"([A-Z][A-Z0-9_]+)"|"([A-Z][A-Z0-9_]{2,})\|(?:PASS|FAIL|WARN)')
    out = []
    for mode, fn in disp:
        names = []
        for g in rx.findall(bodies.get(fn, "")):
            n = next(x for x in g if x)
            if n not in ("PASS", "FAIL", "WARN", "INFO", "NA") and n not in names:
                names.append(n)
        out.append((mode, args.get(mode, ""), names))
    return out


def _gate_conditions(src):
    def grab(kind):
        seen, res = set(), []
        for mm in re.finditer(kind + r'\.append\(\s*f?"((?:[^"\\]|\\.)*)"', src):
            t = re.sub(r"\{[^}]*\}", "…", mm.group(1)).replace("\\n", " ")
            t = _clean(t)[:170]
            if t and t not in seen:
                seen.add(t); res.append(t)
        return res
    return grab("fails"), grab("warns")


def study_record_card():
    out = ["# The study record and the gates — usage card\n", HEADER,
           "The spec, `STUDY_RECORD_SPEC.md`, is in this directory; the section is given for each file.\n",
           "## Record files: who writes each, and with which call\n", "| File | Written by | How | Spec |", "|---|---|---|---|"]
    out += [f"| `{f}` | {w} | {h} | {s} |" for f, w, h, s in RECORD_FILES]
    out += ["", "## Gates", "", "Every pack has its own `gate.sh` (a copy of one of the files below). Run `bash gate.sh <mode> ...`. "
            "The last line is the verdict: `GATE PASS`, `GATE N/A`, `GATE INCONCLUSIVE` (exit 3, nothing verified) or "
            "`GATE FAIL` (exit 1). Only `GATE PASS` is a pass."]
    for gfile, who in GATES:
        src = (SK / "_gate" / gfile).read_text()
        out += ["", f"### `{gfile}` — {who}"]
        if gfile == "gate-cfd.sh":
            out += ["", "| Mode | Arguments | Rows it can emit |", "|---|---|---|"]
            for mode, a, names in _gate_cfd_modes(src):
                a = a.replace("|", "\\|")
                out.append(f"| `{mode}` | {a} | {', '.join(names) if names else '(see output)'} |")
        else:
            mode = "mlcheck" if "ml" in gfile else "optcheck"
            fails, warns = _gate_conditions(src)
            out += ["", f"`bash gate.sh {mode} <manifest.json>` and `bash gate.sh selftest`. It FAILs when:", ""]
            out += [f"- {t}" for t in fails]
            out += ["", "It WARNs (does not fail) when:", ""] + [f"- {t}" for t in warns]
    return "\n".join(out) + "\n"


CARDS = [(cfg["path"].parent / "USAGE.md", cfg) for cfg in LIBS] + [(SK / "_common/cfd-study-record/USAGE.md", None)]


def build():
    texts, problems, modules = {}, [], {}
    for path, cfg in CARDS:
        if cfg is None:
            texts[path] = study_record_card(); continue
        text, m, fns = lib_card(cfg)
        texts[path] = text; modules[cfg["mod"]] = set(fns)
        src = cfg["path"].read_text()
        for c, _ in cfg["cli"]:
            word = c.split()[0]
            if not re.search(r"""["']""" + re.escape(word) + r"""["']""", src):
                problems.append(f"{cfg['mod']}: listed command {word!r} is not in the dispatcher")
    for path, cfg in CARDS:
        body = cfg["recipes"] if cfg else "\n".join(h for _, _, h, _ in RECORD_FILES)
        own = cfg["mod"] if cfg else None
        for mod, fn in re.findall(r"`(?:(\w+)\.)?(\w+)\(", body):
            target = mod if mod in modules else own
            if target and fn not in modules.get(target, set()):
                problems.append(f"{path.relative_to(REPO)}: recipe names {target}.{fn}(), which does not exist")
        for mod, fn in re.findall(r"`(\w+_lib)\.(\w+)`", body):
            if mod in modules and fn not in modules[mod]:
                problems.append(f"{path.relative_to(REPO)}: names {mod}.{fn}, which does not exist")
    return texts, problems


def main(argv):
    texts, problems = build()
    if "--check" in argv:
        stale = [p for p, t in texts.items() if not p.is_file() or p.read_text() != t]
        for p in stale:
            problems.append(f"stale card: {p.relative_to(REPO)} (run python3 scripts/gen_usage_cards.py)")
        for pr in problems:
            print("FAIL", pr)
        print(f"{'FAIL' if problems else 'PASS'} usage cards: {len(texts)} checked, {len(problems)} problem(s)")
        return 1 if problems else 0
    for p, t in texts.items():
        p.write_text(t)
        print("wrote", p.relative_to(REPO), f"({len(t.splitlines())} lines)")
    for pr in problems:
        print("WARN", pr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
