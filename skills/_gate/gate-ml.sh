#!/usr/bin/env bash
# gate.sh — mechanical integrity verifier for the ml_scientist agent.
#
# The executable "enforcement arm" of the ML skills: it does NOT advise, it CHECKS. It reads
# ml_manifest.json (+ the study artifacts on $SCRATCH) and verifies the RESULT is STRUCTURALLY
# COMPLETE and PROVENANCED — every claimed number traces to a captured run, the split the
# deliverable is claimed on is not the split it was selected on, the declared constraints are
# recorded, and the task-declared validation depth is honored. The completion gate in the
# ml_scientist prompt forbids reporting "model_ready" while any row is FAIL; a requester reads the
# ml_verdict.json it writes, and a judge re-runs its own installed copy.
#
# WHAT THIS GATE DOES NOT DO — deliberately, and permanently:
#   It NEVER checks whether a number is GOOD. No value bands, no metric thresholds, no domain
#   constants. Whether an R^2, an error, or a violation rate is scientifically acceptable is the
#   agent's judgement to state and the judge's to review. Encoding a threshold here would bake a
#   domain into a domain-general agent, and would turn a judgement into a bypassable rule.
#
# FAST STATIC check (parses artifacts, no GPU) — run on a login node before returning
# "model_ready". On the cluster, stage this file in the study as tools/gate.sh (ml-results-package §6).
#
# Usage:
#   gate.sh mlcheck <ml_manifest.json>   # structure + provenance + split discipline + validation depth
#   gate.sh selftest                     # known-answer test of THIS gate (run once per study)
#   SKILLREAD (each declared skill recorded in skills_read.json beside the manifest) WARNs, never FAILs: the read
#   records are self-reported, so record only skills actually opened. A skills_required that is not a list FAILs.
#   ENVSELFCODED (skill environment): no `implementation` block WARNs; a `self_coded` one needs a reason and a passing
#   known_answer_test, else it FAILs.

set -uo pipefail

_mlcheck_py() {
  python3 - "$1" <<'PY'
import json, sys, os, hashlib, re
try:
    m = json.load(open(sys.argv[1]))
except Exception as e:
    print(f"FAIL mlcheck: manifest not valid JSON: {e}"); sys.exit(2)

def has(x): return x not in (None, "", [], {})
def num(x): return isinstance(x, (int, float)) and not isinstance(x, bool)
fails, warns = [], []
# A relative path in the manifest is relative to the MANIFEST's folder, never the cwd: the cosolver re-runs this gate
# from another folder, where a cwd-relative check fails a sound package or passes on a same-named file of its own.
_base = os.path.dirname(os.path.abspath(sys.argv[1]))
def _rel(p): p = str(p); return p if os.path.isabs(p) else os.path.join(_base, p)

# The stop-reason pattern, the same in gate-ml.sh (training.stopped_by) and gate-opt.sh (convergence.criterion): a
# COUNT or budget with no CRITERION is a budget statement, never convergence ("ran 200 epochs", "max_iter", "budget
# exhausted", "300 evaluations"), and a NEGATION says it did not converge ("before convergence", "ConvergenceWarning";
# "still decreasing" or "was improving" unless a threshold is named beside it). A measured quantity held to a threshold
# or window is a criterion ("early stopping on val loss after 200 epochs", "relative improvement < 1e-3 over 50
# evaluations", "unchanged for 10 epochs"); a negated criterion ("no convergence within 500 epochs") and a value
# reached ("improved to 0.12") are none.
def _stop_norm(t): return re.sub(r"[_-]", " ", str(t or ""))
_STOP_COUNT = re.compile(r"(?i)\b\d+\s*(?:epochs?|iter(?:ation)?s?|steps?|f?evals?|evaluations?|generations?|gens?|trials?)\b"
                         r"|\b(?:max|n|num|fixed)\s?(?:f?evals?|f?ev|epochs?|iter(?:ation)?s?|steps?|evaluations?|generations?|trials?)\b"
                         r"|\bmaxiter\b|\bmaxfev(?:als)?\b|\bepochs?\b|\biter(?:ation)?s?\b|\bevaluations?\b|\bgenerations?\b"
                         r"|\bbudget\b|\bcap\b|\btime\s?limit\b|\bwall\s?(?:clock|time)\b|\btimed?\s?out\b|\bdeadline\b")
_STOP_CRIT = re.compile(r"(?i)plateau|converg|\bconv\b|toleran|\b[xfg]?a?tol\b|\btol[a-z]*\b|patience|\bpat\b|early\s?stop|\bes\b"
                        r"|improv|stall|stagn|saturat|\bflat\b|unchanged|\bconstant\b|\bstable\b|level+(?:ed|ing)\b|levels?\s+off"
                        r"|worsen|rising|\brose\b|increas\w*\s+(?:for|over)|stopped\s+(?:decreas|improv|falling|dropping|chang)"
                        r"|no\s+longer|no\s+(?:better|new|gain)|without[^.;,]{0,20}gain|w/o|\bdelta\b|Δ|rel(?:ative)?\s?change"
                        r"|grad(?:ient)?\s?norm|step\s?size|spread|sigma|trust\s?radius|[<≤>≥]|\bbelow\b|threshold|target")
_STOP_NEG = re.compile(r"(?i)\bnot\b[^.;,:]{0,20}converg|n't[^.;,:]{0,20}converg|\bunconverged\b|\bwithout\s+converg"
                       r"|(?<!no\s)\bnon\s?converg|\bfail\w*\s+to\s+converg|before\s+converg|converg\w*\s+(?:not|never|failed)"
                       r"|\bno\s+converg(?!\w*\s+(?:warning|issue|problem|error))|convergencewarning")
_STOP_STILL = re.compile(r"(?i)\b(?:still|was)\s+(?:falling|decreasing|descending|improving|dropping)")
_STOP_THRESH = re.compile(r"(?i)[<≤]|\bbelow\b|toleran|\b[xfg]?a?tol\b|\btol[a-z]*\b|threshold|plateau|patience")
_STOP_VALUE = re.compile(r"(?i)improv\w*\s+to\s+[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?")
def _count_only(t):
    t = _STOP_NEG.sub(" ", _STOP_VALUE.sub(" ", _stop_norm(t)))
    return bool(_STOP_COUNT.search(t)) and not _STOP_CRIT.search(t)
def _says_unconverged(t):
    t = _stop_norm(t)
    return bool(_STOP_NEG.search(t)) or (bool(_STOP_STILL.search(t)) and not _STOP_THRESH.search(t))

# FIELD the manifest's containers (`problem_card`, `budget`, `budget_spent`, `data`, `data.split`, `handoff`, `chosen_model`, `domain`, `tuning`, `training`, `comparison`, `spec`, …) | whenever the gate reads one of them | ml-results-package §2
def as_dict(x, label):
    """Container fields must be objects. A non-object is a manifest error, reported as a FAIL
    rather than crashing the gate — the cosolver re-runs this, so it must never traceback."""
    if x is None: return {}
    if isinstance(x, dict): return x
    fails.append(f"manifest field '{label}' must be an object, got {type(x).__name__}")
    return {}

def ap_of(domain, chosen):
    """The a-posteriori record and its mode. The task declares the depth (domain.validation.aposteriori); the chosen
    result records how far it got (aposteriori.status, or a bare string that is the status). A task that requires
    the in-system run is done when the status says so."""
    ap = chosen.get("aposteriori")
    ap = ap if isinstance(ap, dict) else ({"status": ap} if isinstance(ap, str) else {})
    val = domain.get("validation")
    mode = str((val.get("aposteriori") if isinstance(val, dict) else None) or ap.get("status") or "unset").lower()
    if mode == "required" and str(ap.get("status") or "").lower() == "done":
        mode = "done"
    return ap, mode

def _file_sha256(p):
    with open(p, "rb") as f: return hashlib.sha256(f.read()).hexdigest()

# A number in a log is a manifest value when the two agree at the coarser of their printed precisions (scientific
# notation read; the manifest's precision is its shortest form, so 1235 and 12350.0 are rounded values, but at least 3
# significant figures, since a float drops trailing zeros: 0.9 may be round(0.9003, 3)), and the coarser precision is
# at most ~1 % of the value: "2.063e+00" and "2.06" are 2.0632452, "1234.5678" is 1235, "4.1" is never 1.0, and "r002"
# holds no number. Also read: a percentage ("92.34%" is 0.9234), thousands separators ("12,345.6") and a Unicode minus
# ("−0.51"); a decimal comma is not ("2,063" reads as 2063). An exact match always counts (0.25 printed "0.25").
_LOG_NUM = re.compile(r"(?<![\w.])([-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?)(\s*%)?")
_LOG_GROUPED = re.compile(r"(?<![\w.,])([-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?)(?![\d,])")
def _quantum(s):
    from decimal import Decimal
    return 10.0 ** Decimal(s).as_tuple().exponent
def _log_has_value(blob, v):
    from decimal import Decimal
    dv = Decimal(repr(float(v)))
    qv = 10.0 ** dv.normalize().as_tuple().exponent
    if v: qv = min(qv, 10.0 ** (dv.adjusted() - 2))    # a float drops trailing zeros: 0.9 may be round(0.9003, 3)
    blob = blob.replace("−", "-")
    cands = [(t.group(1), bool(t.group(2))) for t in _LOG_NUM.finditer(blob)]
    cands += [(g.replace(",", ""), False) for g in _LOG_GROUPED.findall(blob)]
    for tok, pct in cands:
        try: x, qt = float(tok), _quantum(tok)
        except Exception: continue
        for xx, qq in ((x, qt), (x / 100.0, qt / 100.0)) if pct else ((x, qt),):
            q = max(qq, qv)
            if xx == v or (abs(xx - v) <= q / 2 * (1 + 1e-9) and q <= 0.01 * max(abs(xx), abs(v))):
                return True
    return False

# FIELD the verdict file beside `chosen_model.aposteriori.run_manifest` (`ml_verdict.json` or `opt_verdict.json` beside a specialist's manifest, `verdicts/judge_verdict.json` beside a lead's `run_manifest.json`) | when the a-posteriori mode is done and that manifest exists | ml-evaluate §Tier B; ml-results-package §6
def check_owner_verdict(rm):
    """The verdict beside the in-system run's manifest `rm` must make that run a result; its layout follows the
    manifest. A CFD lead's run_manifest.json carries its judge's verdicts/judge_verdict.json (the CFD gate's VERDICTS
    rules: the judge wrote it, never its lead; it passes; subject.manifest_sha256 is this manifest's). A specialist's
    ml_manifest.json / opt_manifest.json carries the ml_verdict.json / opt_verdict.json its own gate wrote (a PASS on
    a result, not an `unavailable` one, whose manifest_sha256 is this manifest's). Each problem is a FAIL."""
    cur = _file_sha256(rm)
    base = os.path.basename(rm)
    if base in ("ml_manifest.json", "opt_manifest.json"):
        svp = os.path.join(os.path.dirname(rm), base.replace("_manifest.json", "_verdict.json"))
        try: sv = json.load(open(svp))
        except Exception: sv = None
        if not isinstance(sv, dict):
            fails.append(f"a-posteriori 'done' but the specialist's gate verdict beside its manifest ({svp}) is missing or not a JSON object")
        elif sv.get("pass") is not True or sv.get("unavailable") is True:
            fails.append(f"a-posteriori 'done' but the specialist's gate verdict ({svp}) is not a PASS on a result (pass={sv.get('pass')!r}, unavailable={sv.get('unavailable')!r})")
        elif sv.get("manifest_sha256") != cur:
            fails.append(f"a-posteriori 'done' but the specialist's gate verdict ({svp}) is about another manifest (manifest_sha256 {str(sv.get('manifest_sha256'))[:12]} != {cur[:12]}): re-run its gate")
        return
    jvp = os.path.join(os.path.dirname(rm), "verdicts", "judge_verdict.json")
    try: jv = json.load(open(jvp))
    except Exception: jv = None
    if not isinstance(jv, dict):
        fails.append(f"a-posteriori 'done' but the simulation owner's judge verdict beside its manifest ({jvp}) is missing or not a JSON object")
        return
    v = str(jv.get("verdict") or "")
    if v not in ("PASS", "PASS_WITH_LIMITATIONS"):
        fails.append(f"a-posteriori 'done' but the simulation owner's judge verdict ({jvp}) is {v!r}: only PASS or PASS_WITH_LIMITATIONS makes the in-system run a result")
        return
    if jv.get("role") != "judge" or jv.get("producer_kind") not in ("subagent", "human"):
        fails.append(f"a-posteriori 'done' but the verdict beside the simulation owner's manifest ({jvp}) has role={jv.get('role')!r}, producer_kind={jv.get('producer_kind')!r}: only its judge's own verdict counts, never one its lead wrote")
        return
    sub = jv.get("subject")
    sha = sub.get("manifest_sha256") if isinstance(sub, dict) else None
    if sha != cur:
        fails.append(f"a-posteriori 'done' but the judge verdict ({jvp}) is about another manifest (subject.manifest_sha256 {str(sha)[:12]} != {cur[:12]}): fetch both files unchanged from one pull request")

# 0) graceful degradation is honest, not a fabrication — an explicit unavailable manifest PASSES.
# FIELD `unavailable`, `gap` (or `reason`) | when `unavailable` is true | ml-results-package §9
if m.get("unavailable") is True:
    if not has(m.get("gap")) and not has(m.get("reason")):
        warns.append("unavailable:true with no 'gap'/'reason' field — say WHAT is missing and what would unblock it")
    # the record too, over any older one beside this manifest: a verdict an earlier attempt left (a PASS for a result
    # since withdrawn) must never stand beside the manifest that now declares the gap
    out = os.path.join(_base, "ml_verdict.json")
    try:
        open(out, "w").write(json.dumps({"gate": "mlcheck", "pass": True, "fails": [], "warns": warns, "unavailable": True,
                                         "manifest_sha256": _file_sha256(sys.argv[1]),
                                         "gap": m.get("gap") or m.get("reason")}, indent=2))
    except Exception as e:
        print(f"WARN mlcheck: could not write verdict file: {e}"); out = "(not written)"
    print("PASS mlcheck: manifest declares unavailable:true (honest degradation) — not a fabricated result")
    for w in warns: print("WARN mlcheck:", w)
    print(f"(verdict written to {out})")
    sys.exit(0)

# 1) mode/tier + budget declared, and not exceeded.
card = as_dict(m.get("problem_card"), "problem_card")
# FIELD `tier` (or `problem_card.tier`, `problem_card.mode`) | always | ml-problem-triage §B; ml-problem-triage §E
if not has(m.get("tier")) and not has(card.get("tier")) and not has(card.get("mode")):
    fails.append("effort tier / mode not declared (problem_card.tier or .mode)")
# FIELD `budget_spent.<k>` vs `budget.<k>` (or `problem_card.budget.<k>`) | for each numeric `budget_spent` entry with a numeric cap | ml-problem-triage §B
budget = as_dict(m.get("budget") or card.get("budget"), "budget")
spent  = as_dict(m.get("budget_spent"), "budget_spent")
for k, used in spent.items():
    cap = budget.get(k)
    if cap is not None and isinstance(used, (int, float)) and isinstance(cap, (int, float)) and used > cap:
        fails.append(f"budget exceeded: {k} {used} > cap {cap}")
# FIELD `current_state` | always | ml-results-package §2
if not has(m.get("current_state")):
    warns.append("no current_state — a fresh instance cannot resume without re-deriving context")

# 2) DATA CARD structure (the split IS the experiment; leakage is checked, not assumed).
# FIELD `data` | always | ml-data-discipline §8
data = as_dict(m.get("data"), "data")
if not has(data):
    fails.append("no data card recorded (ml-data-discipline) — split, leakage checks and controls are unauditable")
else:
    # FIELD `data.split.kind`, `data.split.counts` | when `data` is recorded | ml-data-discipline §2; ml-data-discipline §8
    split = as_dict(data.get("split"), "data.split")
    for k in ("kind", "counts"):
        if not has(split.get(k)):
            fails.append(f"data.split.{k} not recorded (how was the data partitioned?)")
    # FIELD `data.leakage_checks` | when `data` is recorded | ml-data-discipline §5
    if not has(data.get("leakage_checks")):
        fails.append("data.leakage_checks not recorded — each mode needs pass/fail/not_applicable+reason")
    # FIELD `data.controls.trivial_baseline`, `data.controls.shuffled_target` | when `data` is recorded | ml-data-discipline §6
    ctrl = data.get("controls") or {}
    for c in ("trivial_baseline", "shuffled_target"):
        if not has(ctrl.get(c)):
            fails.append(f"control '{c}' not recorded — run it, or record it as {{\"status\":\"not_applicable\",\"reason\":...}} (presence is required; whether its value is acceptable is your judgement)")
    # FIELD `data.controls.causality` (`max_abs_diff`, `tol`, `tol_reason`) | when `data.split.kind` is temporal, time, time_series or forecast | ml-data-discipline §6
    if str(split.get("kind", "")).strip().lower() in ("temporal", "time", "time_series", "forecast"):
        _cz = ctrl.get("causality")
        if not has(_cz):
            fails.append("control 'causality' not recorded — a temporal split needs the truncation test (ml-data-discipline §6): features recomputed from the series cut at the prediction time must equal the ones the pipeline used")
        elif isinstance(_cz, dict) and isinstance(_cz.get("max_abs_diff"), (int, float)) and not isinstance(_cz.get("max_abs_diff"), bool) and abs(_cz["max_abs_diff"]) > 0:
            _ctol = _cz.get("tol")
            if not (isinstance(_ctol, (int, float)) and not isinstance(_ctol, bool) and _ctol >= 0 and has(_cz.get("tol_reason"))):
                fails.append(f"control 'causality' found differences (max_abs_diff {_cz['max_abs_diff']}) and records no tolerance — if they are rounding (e.g. float32 features), record causality.tol with tol_reason; otherwise features use the future: fix the leak before any score counts")
            elif abs(_cz["max_abs_diff"]) > _ctol:
                fails.append(f"control 'causality' found differences beyond its recorded tolerance (max_abs_diff {_cz['max_abs_diff']} > tol {_ctol}): features use the future — fix the leak before any score counts")
    # FIELD `data.split.test_ids_path` | when `data.split.test_ids_path` is set | ml-data-discipline §3
    tip = split.get("test_ids_path")
    if has(tip) and not os.path.exists(_rel(tip)):
        fails.append(f"data.split.test_ids_path does not exist on disk: {tip} (the locked partition is unverifiable)")
    # FIELD `lockbox.json` beside the manifest | when `data.split.test_ids_path` is set | ml-data-discipline §3; benchmark-evaluation §5
    if has(tip) and not os.path.isfile(os.path.join(_base, "lockbox.json")):
        warns.append("LOCKBOX: data.split.test_ids_path names a locked test partition, but there is no lockbox.json beside "
                     "the manifest, so no look at it is on record — `campaign_lib.py lockbox-init` once, then "
                     "`lockbox-record` before each look; an extra look needs the person's go-ahead first (`lockbox-extend`)")
    # Under a CV protocol there is no locked test file — the realized FOLDS are the lockbox analogue.
    # FIELD `data.split.folds_path` | when `data.split.protocol` is kfold, repeated_kfold or nested_cv | ml-data-discipline §3b
    proto = (split.get("protocol") or "").strip().lower()
    if proto in ("kfold", "repeated_kfold", "nested_cv"):
        fp = split.get("folds_path")
        if not has(fp):
            fails.append(f"protocol '{proto}' but data.split.folds_path not recorded — the realized folds are the lockbox on this route and every candidate must be scored on the same ones")
        elif not os.path.exists(_rel(fp)):
            fails.append(f"data.split.folds_path does not exist on disk: {fp} (the folds are unverifiable, so equal-footing across candidates is unverifiable)")

# 2b) HAND-OFF to the optimizer, when present: structure only. The whole point of the block is that the
# other agent's gate can read it, so a hand-off in the wrong shape is worse than none — it looks handed off
# and silently disables the bounds check on the far side.
ho = (as_dict(m.get("handoff"), "handoff") or {}).get("to_optimizer")
if has(ho):
    ho = as_dict(ho, "handoff.to_optimizer")
    # FIELD `handoff.to_optimizer.decision_variables` (each entry's `name`, `type`, `bounds`, `source`) | when `handoff.to_optimizer` is present | ml-results-package §5b
    dvs = ho.get("decision_variables")
    if not isinstance(dvs, list) or not dvs:
        fails.append("handoff.to_optimizer has no decision_variables list (ml-results-package 5b) — a prose hand-off is not a hand-off")
    else:
        for i, dv in enumerate(dvs):
            if not isinstance(dv, dict) or not has(dv.get("name")):
                fails.append(f"handoff decision_variables[{i}] is not a named entry")
                continue
            b = dv.get("bounds")
            kind = str(dv.get("type") or "continuous").strip().lower()
            if not has(b):
                fails.append(f"handoff decision_variable '{dv.get('name')}' has no bounds — the optimizer's bounds check reads this field")
            elif kind in ("continuous", "integer"):
                # Numeric variables need a real [lo, hi]; categorical/ordinal carry a value set instead.
                if not (isinstance(b, (list, tuple)) and len(b) == 2 and num(b[0]) and num(b[1])):
                    fails.append(f"handoff decision_variable '{dv.get('name')}' is {kind} but its bounds are not a numeric [lo,hi]")
                elif b[0] >= b[1]:
                    fails.append(f"handoff decision_variable '{dv.get('name')}' bounds {list(b)} are not lo<hi")
            if not has(dv.get("source")):
                fails.append(f"handoff decision_variable '{dv.get('name')}' has no bounds source (ref_id|assumed) — an assumed bound must not be laundered across the hand-off")
    # FIELD `handoff.to_optimizer.split.selection_split`, `handoff.to_optimizer.split.deliverable_split` | when `handoff.to_optimizer` is present | ml-results-package §5b
    sp = as_dict(ho.get("split"), "handoff.to_optimizer.split")
    if not (has(sp.get("selection_split")) and has(sp.get("deliverable_split"))):
        fails.append("handoff.to_optimizer.split must name BOTH selection_split and deliverable_split — carrying the split is what stops the optimizer tuning on your deliverable partition")
    elif sp.get("selection_split") == sp.get("deliverable_split"):
        fails.append(f"handoff split names the same partition for selection and deliverable ('{sp.get('selection_split')}') — that hands the far side a licence to select on the test set")
    # FIELD `handoff.to_optimizer.evaluation_interface.measured_cost_s` | when `handoff.to_optimizer` is present | ml-results-package §5b
    ei = as_dict(ho.get("evaluation_interface"), "handoff.to_optimizer.evaluation_interface")
    cost = ei.get("measured_cost_s")
    if not has(cost):
        fails.append("handoff.to_optimizer.evaluation_interface.measured_cost_s not recorded — the optimizer sizes its whole budget from that number, and an estimate becomes an unfinishable campaign")
    elif not num(cost) or cost <= 0:
        fails.append(f"handoff measured_cost_s must be a positive number of seconds, got {cost!r} — a budget cannot be sized from prose")

# 3) every candidate's selection metric traces to a real run_log on disk (no orphan numbers).
# FIELD `candidates` | always | ml-results-package §2
cands = m.get("candidates") or []
if not cands:
    fails.append("no candidates recorded")
# FIELD `candidates[i].run_log` | for each candidate that records a `selection_metric` (or `apriori_metric`) | ml-results-package §3
for c in cands:
    cid = c.get("id")
    val = c.get("selection_metric", c.get("apriori_metric"))
    # FIELD `candidates[i].run_log` | for each candidate that records a `selection_metric` (or `apriori_metric`) | ml-results-package §3
    if has(val):
        log = c.get("run_log")
        if not has(log) or not os.path.exists(_rel(log)):
            fails.append(f"candidate {cid}: metric with no existing run_log (provenance) -> possible fabrication")
    # FIELD `candidates[i].seed_ref` (or `candidates[i].uncited`) | for each candidate | ml-tree-search §1
    if not has(c.get("seed_ref")) and not (c.get("uncited_ok") or c.get("uncited")):
        warns.append(f"candidate {cid}: model form has no literature seed_ref (un-cited)")

# 4) chosen model — VALIDATION DEPTH IS TASK-DECLARED (domain.validation.aposteriori), never assumed.
#    The gate is domain-agnostic: it checks the constraints the DOMAIN CONTRACT declared, by name.
# FIELD `chosen_model` (or `chosen`) | always | ml-results-package §2
chosen = as_dict(m.get("chosen_model") or m.get("chosen"), "chosen_model")
domain = as_dict(m.get("domain"), "domain")
if not has(chosen):
    fails.append("no chosen_model")
else:
    # (a) the deliverable metric exists, is in the documented OBJECT form, AND is provenanced.
    #     A bare scalar is refused: it is exactly the shape a fabricated number takes, since it
    #     carries no run_log and no split. See ml-evaluate "Emit" for the required object.
    # FIELD `chosen_model.deliverable_metric` (or `chosen_model.apriori_metric`) and its `value` | when `chosen_model` is recorded | ml-evaluate §Emit
    _, ap_mode_early = ap_of(domain, chosen)
    dm = chosen.get("deliverable_metric")
    dsplit = ""   # the deliverable's partition; stays empty unless the metric is an object (the tuning check reads it)
    if not has(dm):
        dm = chosen.get("apriori_metric")
    if not has(dm):
        fails.append("chosen model has no deliverable metric (the score the deliverable is judged on)")
    elif not isinstance(dm, dict):
        fails.append("deliverable metric is a bare value with no provenance — use the documented object "
                     "{value, name, split, n, direction, run_log, baseline} (ml-evaluate 'Emit')")
    # FIELD `chosen_model.deliverable_metric` (or `chosen_model.apriori_metric`) and its `value` | when `chosen_model` is recorded | ml-evaluate §Emit
    if isinstance(dm, dict):
        # FIELD `chosen_model.deliverable_metric` (or `chosen_model.apriori_metric`) and its `value` | when `chosen_model` is recorded | ml-evaluate §Emit
        if not has(dm.get("value")):
            fails.append("chosen model deliverable_metric has no value")
        # FIELD `chosen_model.deliverable_metric.run_log`, and the metric's `value` found in it | when the deliverable metric is an object | ml-results-package §3
        log = dm.get("run_log")
        if not has(log) or not os.path.exists(_rel(log)):
            fails.append("deliverable_metric has no existing run_log (provenance) -> possible fabrication")
        elif num(dm.get("value")) and dm["value"] == dm["value"] and abs(dm["value"]) != float("inf"):
            try:
                blob = open(_rel(log), "r", errors="ignore").read()
                v = dm["value"]
                if not _log_has_value(blob, v):
                    fails.append(f"deliverable_metric value {v!r} is not in its run_log {log} at the log's printed precision "
                                 "(at least 3 significant figures in both; scientific notation, a percentage and thousands "
                                 "separators are read, a decimal comma is not) — a number traces to the "
                                 "captured run that produced it: copy it from that log, or point run_log at the log that "
                                 "prints it (ml-results-package §3)")
            except Exception:
                pass
        # (b) the deliverable must NOT be claimed on the data it was selected on.
        # FIELD `chosen_model.deliverable_metric.split` | when the deliverable metric is an object (a WARN, not a FAIL, when the a-posteriori mode is done) | ml-evaluate §Emit
        dsplit = str(dm.get("split", "")).strip().lower()
        ssplit = str(((data.get("split") or {}).get("selection_split") or "")).strip().lower()
        if not dsplit:
            # once the in-system result IS the deliverable, an offline split may not apply — warn, don't fail.
            if ap_mode_early == "done":
                warns.append("deliverable_metric.split not named (a-posteriori done) — name the partition anyway if this number is an offline score")
            else:
                fails.append("deliverable_metric.split not named — which partition is this number from?")
        # FIELD `chosen_model.deliverable_metric.spread_sources` | when the deliverable metric records a `spread` or `std` | ml-data-discipline §3b
        if (dm.get("spread") is not None or dm.get("std") is not None) and not dm.get("spread_sources"):
            warns.append("deliverable_metric has a spread but no 'spread_sources' (seed | split | both) — "
                         "on few independence units a spread that omits split variance understates uncertainty")
        # the split checks stand on their own: the spread warning above must never skip them
        # FIELD `chosen_model.deliverable_metric.split` vs `data.split.selection_split` and `data.split.deliverable_split` | when the deliverable metric is an object | ml-data-discipline §3
        if "train" in dsplit:
            fails.append(f"deliverable claimed on a training partition ('{dsplit}') — that is not a generalisation estimate")
        elif ssplit and dsplit == ssplit:
            fails.append(f"deliverable split '{dsplit}' is the SAME partition the search selected on — select, freeze, then score a different partition")
        elif not ssplit and dsplit:
            # a deliverable claimed on a named partition with no selection partition beside it switched this guard off
            fails.append(f"data.split.selection_split not declared, but the deliverable is claimed on '{dsplit}' — name the "
                         "partition the model was selected on (for a model from an earlier turn or another maker, the one "
                         "it was selected on there), or `none` only when nothing was ever selected, so the gate can check "
                         "the two differ (ml-data-discipline §3)")
        elif not ssplit:
            warns.append("data.split.selection_split not declared — cannot verify the deliverable split differs from the selection split")
        dsplit_declared = str(((data.get("split") or {}).get("deliverable_split") or "")).strip().lower()
        # FIELD `chosen_model.deliverable_metric.split` vs `data.split.selection_split` and `data.split.deliverable_split` | when the deliverable metric is an object | ml-data-discipline §3
        if dsplit and dsplit_declared and dsplit != dsplit_declared:
            warns.append(f"deliverable_metric.split '{dsplit}' differs from the declared data.split.deliverable_split '{dsplit_declared}' — say which partition the number is actually from")
        # FIELD `chosen_model.deliverable_metric.baseline` | when the deliverable metric is an object | ml-data-discipline §6
        if not has(dm.get("baseline")):
            warns.append("deliverable_metric has no baseline beside it — a score without its trivial baseline is uninterpretable")
        # FIELD `chosen_model.deliverable_metric.produced_by` | when the deliverable metric is an object (a FAIL when it names no existing file) | ml-evaluate §Emit; ml-results-package §7
        pb = dm.get("produced_by")
        if not pb:
            warns.append("deliverable_metric has no 'produced_by' (the committed script that computed it) — "
                         "an unverifiable computation; commit the code and name it here")
        elif not os.path.exists(_rel(pb)):
            fails.append(f"deliverable_metric.produced_by '{pb}' does not exist — the computing code is not committed")
    # every filename the manifest lists as an artifact must actually exist (catches phantom references)
    # FIELD `artifacts` (or `artifacts.available`) | when `chosen_model` is recorded and `artifacts` is a list | ml-results-package §2
    arts = m.get("artifacts")
    if isinstance(arts, dict):
        arts = arts.get("available", arts)
    if isinstance(arts, (list, tuple)):
        for aa in arts:
            fn = aa.get("path") if isinstance(aa, dict) else aa
            if isinstance(fn, str) and fn and not os.path.exists(_rel(fn)):
                fails.append(f"manifest lists artifact '{fn}' which does not exist -> phantom reference")
    # (b2) tuning is SELECTION: the split it ran on may not be the split the deliverable is claimed on.
    #      Structure only — the gate never asks whether the tuning helped, only where it looked.
    # FIELD `tuning.split` vs `chosen_model.deliverable_metric.split` | when `chosen_model` and `tuning` are recorded and `tuning.performed` is not false | ml-tune-hyperparameters §5
    tun = as_dict(m.get("tuning"), "tuning")
    if has(tun) and tun.get("performed") is not False:
        tsplit = str(tun.get("split", "")).strip().lower()
        # FIELD `tuning.split` vs `chosen_model.deliverable_metric.split` | when `chosen_model` and `tuning` are recorded and `tuning.performed` is not false | ml-tune-hyperparameters §5
        if not tsplit:
            warns.append("tuning recorded with no 'split' — say which partition the trials were selected on")
        elif dsplit and tsplit == dsplit:
            fails.append(f"hyperparameters were tuned on '{tsplit}', the SAME partition the deliverable is claimed on -> selection leakage (ml-tune-hyperparameters section 5)")
        # FIELD `tuning.trial_table` (or `tuning.trials_run`) | when `chosen_model` and `tuning` are recorded and `tuning.performed` is not false | ml-tune-hyperparameters §6; ml-tune-hyperparameters §9
        if not has(tun.get("trial_table")) and not has(tun.get("trials_run")):
            warns.append("tuning recorded with neither a trial_table nor a trial count — the sweep has no provenance")
        # same-footing self-consistency: a tuned selection score far better than the deliverable score is the
        # classic in-sample-refit-vs-held-out confusion. Internal consistency only — never a value judgment.
        # FIELD `tuning.tuned_metric` (or `tuning.best_score`) vs `chosen_model.deliverable_metric.value` | when `chosen_model` and `tuning` are recorded, not `performed: false`, and both are numbers | ml-tune-hyperparameters §SAME
        try:
            tv = float(tun.get("tuned_metric", tun.get("best_score", "nan")))
            dv = float(dm.get("value")) if isinstance(dm, dict) else float("nan")
            if tv == tv and dv == dv and dv != 0 and abs(tv) < abs(dv) / 2.0:
                warns.append(f"tuning score ({tv:g}) is far better than the deliverable score ({dv:g}) — "
                             "check the SAME-FOOTING rule (ml-tune-hyperparameters): a post-refit score on a "
                             "partition inside the refit is not comparable to a held-out score")
        except Exception:
            pass

    # (b3) a fit not recorded undertrained or did_not_converge must name the criterion that stopped it, not a count or
    #      budget (the stop-reason pattern above): a count is the honest stop of an undertrained or unconverged fit only.
    # FIELD `training.status`, `training.stopped_by` | when `chosen_model` and `training` are recorded | ml-train-loop §4; ml-train-loop §8
    tr = as_dict(m.get("training"), "training")
    if has(tr):
        st = str(tr.get("status", "")).strip().lower()
        if not st:
            warns.append("training block present with no 'status' (converged | undertrained | did_not_converge)")
        elif st not in ("converged", "undertrained", "did_not_converge"):
            warns.append(f"training.status '{st}' is not one of converged/undertrained/did_not_converge")
        sb = str(tr.get("stopped_by", "")).strip().lower()
        _as = f"with training.status {st!r}" if st else "with no training.status"
        if st not in ("undertrained", "did_not_converge") and _count_only(sb):
            fails.append(f"training.stopped_by '{sb}' is a count or budget, not a convergence criterion, on a fit {_as} "
                         "(ml-train-loop §4: loss plateau AND validation plateau, each over a stated window) — name the "
                         "criterion met and its value, or record status undertrained")
        elif st not in ("undertrained", "did_not_converge") and _says_unconverged(sb):
            fails.append(f"training.stopped_by '{sb}' says the fit did not converge, on a fit {_as} — record status "
                         "undertrained or did_not_converge (ml-train-loop §4)")

    # (b4) a MODE C comparison is void without a declared protocol and equal budgets. Structure only —
    #      the gate never looks at who won.
    # FIELD `comparison.protocol` | when `chosen_model` and `comparison` are recorded | ml-compare-models §1
    cmp_ = as_dict(m.get("comparison"), "comparison")
    if has(cmp_):
        # FIELD `comparison.protocol` | when `chosen_model` and `comparison` are recorded | ml-compare-models §1
        if not has(as_dict(cmp_.get("protocol"), "comparison.protocol")):
            fails.append("comparison recorded with no 'protocol' — the protocol must be fixed BEFORE any candidate runs")
        # FIELD `comparison.equal_budget`, `comparison.budget_currency` | when `chosen_model` and `comparison` are recorded | ml-compare-models §2
        if cmp_.get("equal_budget") is None:
            fails.append("comparison does not declare 'equal_budget' — unequal tuning budgets are what void a comparison")
        elif cmp_.get("equal_budget") is False:
            warns.append("comparison declares equal_budget:false — the ranking is a budget artifact and must be reported as one, not as a model ranking")
        # FIELD `comparison.equal_budget`, `comparison.budget_currency` | when `chosen_model` and `comparison` are recorded | ml-compare-models §2
        if not has(cmp_.get("budget_currency")):
            warns.append("comparison does not name its budget currency (trials | compute | wallclock)")
        # FIELD `comparison.results`, `comparison.baseline` | when `chosen_model` and `comparison` are recorded | ml-compare-models §8
        res = cmp_.get("results")
        if not isinstance(res, list) or len(res) < 2:
            fails.append("comparison needs at least two candidate results")
        # FIELD `comparison.results`, `comparison.baseline` | when `chosen_model` and `comparison` are recorded | ml-compare-models §8
        if not has(cmp_.get("baseline")):
            warns.append("comparison has no trivial baseline row — a ranking with no floor is uninterpretable")

    # (b5) SPEC LEDGER: an explicitly specified item must be closed by an artifact, or appear as a
    #      declared deviation. Structure only — the gate never judges whether the spec was wise, only
    #      whether it was honoured or the departure was declared.
    # FIELD `spec.ledger`, each row's `verbatim` | when `chosen_model` and `spec` are recorded | ml-spec-ledger §1; ml-spec-ledger §8
    spec = as_dict(m.get("spec"), "spec")
    if has(spec):
        led = spec.get("ledger")
        # FIELD `spec.ledger`, each row's `verbatim` | when `chosen_model` and `spec` are recorded | ml-spec-ledger §1; ml-spec-ledger §8
        if not isinstance(led, list) or not led:
            fails.append("spec block present but 'ledger' is empty — record each specified item verbatim")
        else:
            devs = {str(d.get("item")) for d in (spec.get("deviations") or []) if isinstance(d, dict)}
            for row in led:
                # FIELD `spec.ledger`, each row's `verbatim` | when `chosen_model` and `spec` are recorded | ml-spec-ledger §1; ml-spec-ledger §8
                if not isinstance(row, dict):
                    fails.append("spec.ledger rows must be objects"); continue
                item = row.get("item", "?")
                # FIELD `spec.ledger`, each row's `verbatim` | when `chosen_model` and `spec` are recorded | ml-spec-ledger §1; ml-spec-ledger §8
                if not has(row.get("verbatim")):
                    fails.append(f"spec row '{item}' has no verbatim requirement — record the TASK'S words, not a paraphrase")
                # FIELD `spec.ledger[i].status` with its `artifact` (met) or its `spec.deviations` entry (not_met, deviated) | when `chosen_model` and `spec` are recorded, for each ledger row | ml-spec-ledger §5; ml-spec-ledger §7; ml-spec-ledger §8
                st = str(row.get("status", "")).strip().lower()
                if st == "met":
                    art = row.get("artifact")
                    if not has(art):
                        fails.append(f"spec row '{item}' is marked met with no artifact naming where it was realized")
                elif st in ("not_met", "deviated"):
                    if str(item) not in devs:
                        fails.append(f"spec row '{item}' is '{st}' but has no entry in spec.deviations -> an undeclared substitution")
                else:
                    fails.append(f"spec row '{item}' has no status (met | not_met | deviated)")
        # FIELD `spec.open_rows` | when `chosen_model` and `spec` are recorded | ml-spec-ledger §7; ml-spec-ledger §8
        if has(spec.get("open_rows")):
            fails.append(f"spec.open_rows is not empty: {spec.get('open_rows')} — an unclosed requirement is NOT_DONE, not done")

    # (c) constraints: one validity entry per constraint the CONTRACT declared (any science).
    # FIELD `chosen_model.validity.<c>`, one per name in `domain.constraints` | when `chosen_model` is recorded | ml-evaluate §Admissibility; ml-domain-ingest §1
    declared = domain.get("constraints") or []
    declared = list(declared.keys()) if isinstance(declared, dict) else declared
    val = chosen.get("validity") or {}
    for c in declared:
        if not has(val.get(c)):
            fails.append(f"declared constraint '{c}' not recorded in chosen model validity")
    # (d) robustness evidence present (structure only — never a threshold).
    # FIELD `chosen_model.robustness` | when `chosen_model` is recorded | ml-robustness §9
    if not has(chosen.get("robustness")):
        fails.append("no robustness block (ml-robustness) — record it, or record {\"status\":\"not_applicable\",\"reason\":...} (presence is required; whether the spread is acceptable is your judgement)")
    # (e) a-posteriori: three TASK-declared modes. The task declares the depth (domain); the chosen model records how
    #     far it got (status), so a task that requires the in-system run is done when the model's status says so.
    ap, mode = ap_of(domain, chosen)
    if mode in ("not_applicable", "na", "none"):
        pass  # offline-scored deliverable — nothing further required.
    elif mode == "done":
        # The in-system run is the simulation owner's (an implement piece): its run_manifest.json, fetched from its
        # pull request with its judge verdict beside it. `worker_run_manifest` is the older name of the field.
        # FIELD `chosen_model.aposteriori.run_manifest` (or `worker_run_manifest`), `chosen_model.aposteriori.qoi_vs_reference` | when the a-posteriori mode is done | ml-evaluate §Emit; ml-results-package §6
        rm = ap.get("run_manifest") or ap.get("worker_run_manifest")
        if not has(rm) or not os.path.isfile(_rel(rm)):
            fails.append("a-posteriori 'done' but `run_manifest` names no existing file: fetch the owner's manifest and verdict from its pull request (on the cluster, upload both beside yours)")
        else:
            check_owner_verdict(_rel(rm))
        # FIELD `chosen_model.aposteriori.run_manifest` (or `worker_run_manifest`), `chosen_model.aposteriori.qoi_vs_reference` | when the a-posteriori mode is done | ml-evaluate §Emit; ml-results-package §6
        if not has(ap.get("qoi_vs_reference")):
            fails.append("a-posteriori 'done' but has no QoI-vs-reference")
    elif mode in ("required", "pending"):
        # FIELD `chosen_model.coupling_recipe` | when the a-posteriori mode is required or pending | ml-results-package §5
        if not has(chosen.get("coupling_recipe")):
            fails.append("a-posteriori required but no coupling_recipe -> the simulation owner cannot run it")
        # FIELD `domain.validation.aposteriori` (or `chosen_model.aposteriori.status`) | when the a-posteriori mode is required or pending | ml-domain-ingest §2; ml-results-package §9
        warns.append("a-posteriori pending — deliverable NOT final until it is run + validated downstream")
    else:
        # FIELD `domain.validation.aposteriori` | when neither it nor `chosen_model.aposteriori.status` names a known mode | ml-domain-ingest §2
        warns.append("validation depth not declared (domain.validation.aposteriori) — the grounding should READ IT FROM THE TASK; defaulting to an offline-only deliverable")

# --- SKILLREAD / OVERLAYPROV: the study-record rows the CFD gate also runs (gate-cfd.sh _provenance_rows, plancheck);
# same rules there; this block is byte-identical in gate-ml.sh and gate-opt.sh (tests/test_offline_suites.py checks it).
# Declared -> OPENED: each skill in skills_required must appear in skills_read.json
# next to this manifest (written by campaign_lib.py record_skill_read). `role:name` must be opened by THAT reader, a
# bare `name` by anyone. Nothing declared -> WARN: the row is then not checkable, which is not the same as passing.
# A declared skill with no read record WARNs too, never FAILs: the records are self-reported, and a FAIL here pushed two
# agents of a live run into writing read records for skills never opened. A malformed declaration still FAILs.
# FIELD `skills_required` (or `plan.skills_required`, `problem_card.skills_required`) | always | ml-results-package §2; opt-results-package §2
def _obj(x): return x if isinstance(x, dict) else {}
_sqr = m.get("skills_required") or _obj(m.get("plan")).get("skills_required") or _obj(m.get("problem_card")).get("skills_required") or []
if not isinstance(_sqr, list):
    fails.append("SKILLREAD: skills_required must be a list of `role:name` or `name` entries"); _sqr = []
_sqr = [str(x) for x in _sqr]
_srp = os.path.join(_base, "skills_read.json"); _srd = None
if os.path.isfile(_srp):
    try: _srd = json.load(open(_srp))
    except Exception: _srd = "INVALID"
if not _sqr:
    # FIELD `skills_required` (or `plan.skills_required`, `problem_card.skills_required`) | always | ml-results-package §2; opt-results-package §2
    warns.append("SKILLREAD: no skills_required declared — list the step skills you follow as `<your role>:<skill>` so the gate can check each was opened")
elif _srd is None:
    # FIELD `skills_read.json` (a `read` record for each `skills_required` entry) | when `skills_required` is declared | ml-results-package §1; opt-results-package §1
    warns.append(f"SKILLREAD: {len(_sqr)} skill(s) declared but no skills_read.json next to the manifest — the records are self-reported: record only skills actually opened (campaign_lib.py record_skill_read); an untriggered skill is LISTED, never injected, so open the ones whose steps you follow")
elif not isinstance(_srd, dict):
    # FIELD `skills_read.json` (a `read` record for each `skills_required` entry) | when `skills_required` is declared | ml-results-package §1; opt-results-package §1
    warns.append("SKILLREAD: skills_read.json is not valid JSON, so it shows no read — the records are self-reported: repair it, keeping only skills actually opened")
else:
    # FIELD `skills_read.json` (a `read` record for each `skills_required` entry) | when `skills_required` is declared | ml-results-package §1; opt-results-package §1
    _reads = [(str(r.get("role", "")), str(r.get("name"))) for r in (_srd.get("read") or []) if isinstance(r, dict)]
    _unread = [q for q in _sqr if not any(n == q.rpartition(":")[2] and (not q.rpartition(":")[0] or rr == q.rpartition(":")[0]) for rr, n in _reads)]
    _seen = {q: sorted({rr for rr, n in _reads if n == q.rpartition(":")[2]}) for q in _unread}
    if _unread:
        warns.append("SKILLREAD: declared but never opened: " + str([q + (f" (opened only by: {', '.join(_seen[q])})" if _seen[q] else "") for q in _unread])
                     + " — the records are self-reported: record only skills actually opened; open one a step still needs, or say in the report why it was not needed")
# FIELD `provenance/overlay.json` (`variation_id`, `files`) | always | ml-results-package §1; opt-results-package §1
_ovp = os.path.join(_base, "provenance", "overlay.json")
if not os.path.isfile(_ovp):
    warns.append("OVERLAYPROV: no provenance/overlay.json — copy the installed OVERLAY_MANIFEST.json there, or the record cannot show which prompt and skill versions ran")
else:
    try:
        _ov = json.load(open(_ovp)); _of = _obj(_ov).get("files")
        if not (isinstance(_of, dict) and _of and _obj(_ov).get("variation_id")):
            fails.append("OVERLAYPROV: provenance/overlay.json lacks variation_id or file hashes")
    except Exception as e:
        fails.append(f"OVERLAYPROV: provenance/overlay.json not valid JSON: {e}")

# --- LOCKBOX / EVALANCHOR (skill benchmark-evaluation; the same rules as CAMPLOCKBOX and the CFD deliverable gate):
# lockbox.json next to the manifest counts every look at a held-out or hidden test, a benchmark submission included;
# a result judged by an official or hidden scorer needs a reproduced evaluation_anchor before its numbers count.
# FIELD `lockbox.json` (`contacts` vs `max_contacts`) | when `lockbox.json` is beside the manifest | benchmark-evaluation §5
_lbp = os.path.join(_base, "lockbox.json")
if os.path.isfile(_lbp):
    try:
        _lb = _obj(json.load(open(_lbp))); _ln = len(_lb.get("contacts") or []); _lmx = _lb.get("max_contacts")
        if isinstance(_lmx, int) and not isinstance(_lmx, bool) and _ln > _lmx:
            fails.append(f"LOCKBOX: {_ln} held-out contacts recorded, budget {_lmx} — every look at a held-out or hidden test counts, a submission included")
    except Exception as e:
        fails.append(f"LOCKBOX: lockbox.json not valid JSON: {e}")
# FIELD `evaluation_anchor` (top level, or in `domain` or `plan`) | when `evaluation_protocol.scorer` is official or hidden | benchmark-evaluation §2
_ep = _obj(m.get("evaluation_protocol")) or _obj(_obj(m.get("domain")).get("evaluation_protocol")) or _obj(_obj(m.get("plan")).get("evaluation_protocol"))
if str(_ep.get("scorer", "")).strip().lower() in ("official", "hidden"):
    _ea = _obj(m.get("evaluation_anchor")) or _obj(_obj(m.get("domain")).get("evaluation_anchor")) or _obj(_obj(m.get("plan")).get("evaluation_anchor"))
    if not _ea:
        fails.append("EVALANCHOR: the result is judged by an official or hidden scorer but no evaluation_anchor is recorded — reproduce a known score with that metric before any model work (skill benchmark-evaluation)")
    elif _ea.get("status") == "reproduced" and _ea.get("run_log"):
        # FIELD `evaluation_anchor.status` with `run_log`, `expected`, `got`, `tol` (or `tol_frac`, `abs_tol`) when reproduced, or `reason` and `accepted` when unanchored or mismatch | when `evaluation_protocol.scorer` is official or hidden and an `evaluation_anchor` is recorded | benchmark-evaluation §2
        _rl = str(_ea.get("run_log"))
        _tk = "tol" if _ea.get("tol") is not None else "tol_frac"   # anchor-check's phases/anchor_result.json says tol_frac
        _ex, _go, _tl, _at = _ea.get("expected"), _ea.get("got"), _ea.get(_tk), _ea.get("abs_tol")
        _nm = lambda x: (isinstance(x, float) and x == x and abs(x) != float("inf")) or (isinstance(x, int) and not isinstance(x, bool) and abs(x) < 1e300)  # noqa: E731
        _miss = ([k for k, v in (("expected", _ex), ("got", _go)) if not _nm(v)]
                 + [k for k in ("tol", "tol_frac", "abs_tol") if _ea.get(k) is not None and not (_nm(_ea.get(k)) and _ea.get(k) >= 0)]
                 + (["tol (or abs_tol)"] if _tl is None and _at is None else []))
        _bd = None if _miss else max((_tl * abs(_ex) if _ex else _tl) if _nm(_tl) else 0.0, _at if _nm(_at) else 0.0)
        if not os.path.isfile(_rl if os.path.isabs(_rl) else os.path.join(_base, _rl)):
            fails.append(f"EVALANCHOR: the anchor's run_log {_rl} is not a file (a path relative to the manifest, or absolute) — a reproduced anchor points at the run that reproduced it")
        elif _miss:
            fails.append(f"EVALANCHOR: the anchor says reproduced, but {', '.join(_miss)} {'is' if len(_miss) == 1 else 'are'} not recorded as {'a number' if len(_miss) == 1 else 'numbers'} (finite; a tolerance >= 0) — record expected and got as numbers, with tol (relative; tol_frac is read when tol is absent) or abs_tol, so the claim can be checked (benchmark-evaluation §2)")
        elif not abs(_go - _ex) <= _bd:
            fails.append(f"EVALANCHOR: the anchor says reproduced, but got {_go} vs expected {_ex} is beyond its own tolerance ({_bd}): it is a mismatch — find the cause first (benchmark-evaluation §2)")
    elif _ea.get("status") in ("unanchored", "mismatch") and str(_ea.get("reason") or "").strip() and str(_ea.get("accepted") or "").startswith(("http://", "https://")):
        # FIELD `evaluation_anchor.status` with `run_log`, `expected`, `got`, `tol` (or `tol_frac`, `abs_tol`) when reproduced, or `reason` and `accepted` when unanchored or mismatch | when `evaluation_protocol.scorer` is official or hidden and an `evaluation_anchor` is recorded | benchmark-evaluation §2
        warns.append(f"EVALANCHOR: the scorer is {_ea.get('status')} ({str(_ea.get('reason'))[:120]}), accepted by the owner ({_ea.get('accepted')}): the report must say so")
    else:
        # FIELD `evaluation_anchor.status` with `run_log`, `expected`, `got`, `tol` (or `tol_frac`, `abs_tol`) when reproduced, or `reason` and `accepted` when unanchored or mismatch | when `evaluation_protocol.scorer` is official or hidden and an `evaluation_anchor` is recorded | benchmark-evaluation §2
        fails.append(f"EVALANCHOR: evaluation_anchor is {_ea.get('status')!r} — it needs status 'reproduced' with its run_log, or 'unanchored'/'mismatch' with a reason and the link to the owner's acceptance; a scorer that does not reproduce a known answer makes every later number suspect")

# --- IMPORTCHECK (the same rule as the CFD deliverable gate): an imported piece is trusted after one check here
# FIELD `phases/<piece>_result.json` (`producer`, `verified`) | when a `phases/` folder beside the manifest holds a piece whose producer is import | STUDY_RECORD_SPEC.md §6
_pdir = os.path.join(_base, "phases"); _imp = []
for _fn in (sorted(os.listdir(_pdir)) if os.path.isdir(_pdir) else []):
    if not _fn.endswith("_result.json"):
        continue
    try:
        _pd = json.load(open(os.path.join(_pdir, _fn)))
    except Exception:
        continue
    if isinstance(_pd, dict) and _pd.get("producer") == "import" and not _pd.get("verified"):
        _imp.append(_fn[:-len("_result.json")])
if _imp:
    warns.append(f"IMPORTCHECK: imported piece(s) {_imp} never checked in this study: re-evaluate them once and record it (campaign_lib.py verify-import --eval-id <its row in results_db.jsonl, opt_trace.jsonl or trace.jsonl>, or --reproduced <values> --run-log <log>), or say in the report that they are taken on trust")

# --- ENVSELFCODED (the same rule as the CFD deliverable gate; skill `environment`): a piece the run computes with
# code it wrote, not a maintained library or a site module, is declared `implementation: {method: self_coded,
# reason, known_answer_test: {path, result}}`. No `implementation` block at all WARNs (the row is not checkable).
# FIELD an `implementation` block anywhere in the manifest (e.g. `method.implementation`) | always | environment §Choosing; ml-results-package §2; opt-results-package §2
_impl = []
def _collect_impl(o, path="manifest"):
    if isinstance(o, dict):
        if isinstance(o.get("implementation"), dict):
            _impl.append((path, o["implementation"]))
        for _ck, _cv in o.items():
            _collect_impl(_cv, f"{path}.{_ck}")
    elif isinstance(o, list):
        for _ci, _cv in enumerate(o):
            _collect_impl(_cv, f"{path}[{_ci}]")
_collect_impl(m)
if not _impl:
    warns.append("ENVSELFCODED: no `implementation` block declared — state module | library | self_coded for what this run computes (skill environment)")
for _q, _i in _impl:
    if str(_i.get("method", "")).lower() != "self_coded":
        continue
    # FIELD `<block>.implementation.reason`, `<block>.implementation.known_answer_test` (`path`, a `result` with PASS) | for each `implementation` block whose method is self_coded | environment §Choosing
    if not str(_i.get("reason", "")).strip():
        fails.append(f"ENVSELFCODED: {_q} is self_coded with no `reason` — say which method no maintained library implements")
    _kat = _i.get("known_answer_test") or {}
    # FIELD `<block>.implementation.reason`, `<block>.implementation.known_answer_test` (`path`, a `result` with PASS) | for each `implementation` block whose method is self_coded | environment §Choosing
    if not (isinstance(_kat, dict) and _kat.get("path") and "PASS" in str(_kat.get("result", "")).upper()):
        fails.append(f"ENVSELFCODED: {_q} is self_coded with no PASSING `known_answer_test` {{path, result}} — a hand-written routine without one is an untested result")

verdict = {"gate": "mlcheck", "pass": not fails, "fails": fails, "warns": warns,
           "manifest_sha256": _file_sha256(sys.argv[1])}
out = os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "ml_verdict.json")
try:
    open(out, "w").write(json.dumps(verdict, indent=2))
except Exception as e:
    print(f"WARN mlcheck: could not write verdict file: {e}"); out = "(not written)"
for w in warns: print("WARN mlcheck:", w)
for f in fails: print("FAIL mlcheck:", f)
if not fails:
    print("PASS mlcheck: deliverable metric has provenance and a distinct split; declared constraints recorded; task-declared validation depth honored")
print(f"(verdict written to {out})")
sys.exit(1 if fails else 0)
PY
}

mlcheck() {
  local manifest="${1:-}"
  [ -f "$manifest" ] || { echo "FAIL mlcheck: manifest not found: $manifest"; return 2; }
  _mlcheck_py "$manifest"
}

# selftest — a KNOWN-ANSWER test of this gate itself. A verifier whose verdicts have never been
# checked is not a verifier (the house rule: give any validator one known-answer test before its
# verdicts count). Builds three synthetic manifests whose correct verdicts are known and confirms
# the gate agrees.
selftest() {
  local d; d="$(mktemp -d)"; local rc=0
  printf 'metric 0.25\n' > "$d/run.log"

  # (1) honest unavailable -> must PASS
  cat > "$d/a.json" <<JSON
{"unavailable": true, "gap": "no ground-truth data was provided"}
JSON
  mlcheck "$d/a.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: honest unavailable manifest did not PASS"; rc=1; }
  # (1b) ... and writes its record, over an older one beside the manifest (a PASS for a result since withdrawn)
  mkdir -p "$d/u"; printf '{"gate": "mlcheck", "pass": true, "fails": [], "warns": []}\n' > "$d/u/ml_verdict.json"
  printf '{"unavailable": true, "gap": "no ground-truth data was provided"}\n' > "$d/u/m.json"
  mlcheck "$d/u/m.json" >/dev/null 2>&1
  python3 -c 'import json,sys; v=json.load(open(sys.argv[1])); sys.exit(0 if v.get("pass") is True and v.get("unavailable") is True and v.get("gap") else 1)' "$d/u/ml_verdict.json" \
    || { echo "SELFTEST FAIL: an unavailable PASS did not write its record over the older one"; rc=1; }

  # (2) a metric with no run_log on disk -> must FAIL (provenance)
  cat > "$d/b.json" <<JSON
{"tier":"implementation","current_state":"done",
 "data":{"split":{"kind":"grouped","counts":{"train":8,"val":1,"test":1},"selection_split":"val"},
         "leakage_checks":{"pooled_preprocessing":"pass"}},
 "candidates":[{"id":"n1","selection_metric":0.25,"run_log":"$d/does_not_exist.log","seed_ref":"r1"}],
 "domain":{"constraints":[],"validation":{"aposteriori":"not_applicable"}},
 "chosen_model":{"model_path":"m.pt","deliverable_metric":{"value":0.25,"split":"test","run_log":"$d/run.log","baseline":0.9}}}
JSON
  if mlcheck "$d/b.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a metric with a missing run_log was allowed to PASS"; rc=1; fi

  # (3) the deliverable claimed on the SAME split it was selected on -> must FAIL
  cat > "$d/c.json" <<JSON
{"tier":"implementation","current_state":"done",
 "data":{"split":{"kind":"grouped","counts":{"train":8,"val":1,"test":1},"selection_split":"val"},
         "leakage_checks":{"pooled_preprocessing":"pass"}},
 "candidates":[{"id":"n1","selection_metric":0.25,"run_log":"$d/run.log","seed_ref":"r1"}],
 "domain":{"constraints":[],"validation":{"aposteriori":"not_applicable"}},
 "chosen_model":{"model_path":"m.pt","deliverable_metric":{"value":0.25,"split":"val","run_log":"$d/run.log","baseline":0.9}}}
JSON
  if mlcheck "$d/c.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: deliverable on the selection split was allowed to PASS"; rc=1; fi

  # (3c) a bare-number metric beside a tuning block -> must FAIL cleanly, never crash (a crash writes no verdict)
  python3 - "$d/c.json" "$d/c3.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1]))
m["chosen_model"]["deliverable_metric"]=0.25
m["tuning"]={"performed":True,"split":"val","trials_run":5}
json.dump(m,open(sys.argv[2],"w"))
PYX
  out="$(mlcheck "$d/c3.json" 2>&1)"; st=$?
  if [ "$st" -eq 0 ] || [[ $out == *Traceback* ]]; then echo "SELFTEST FAIL: a bare-number metric beside a tuning block crashed or PASSED"; rc=1; fi

  # (4) the same manifest with a distinct, provenanced deliverable split -> must PASS
  cat > "$d/e.json" <<JSON
{"tier":"implementation","current_state":"done",
 "data":{"split":{"kind":"grouped","counts":{"train":8,"val":1,"test":1},"selection_split":"val"},
         "leakage_checks":{"pooled_preprocessing":"pass"},
         "controls":{"trivial_baseline":{"value":0.9,"run_log":"$d/run.log"},
                     "shuffled_target":{"value":0.98,"run_log":"$d/run.log"}}},
 "candidates":[{"id":"n1","selection_metric":0.25,"run_log":"$d/run.log","seed_ref":"r1"}],
 "domain":{"constraints":["symmetry"],"validation":{"aposteriori":"not_applicable"}},
 "chosen_model":{"model_path":"m.pt","validity":{"symmetry":{"mechanism":"by construction"}},
   "deliverable_metric":{"value":0.25,"split":"test","run_log":"$d/run.log","baseline":0.9},
   "robustness":{"seeds":{"n":3,"mean":0.25,"sd":0.01,"min":0.24,"max":0.26}}}}
JSON
  mlcheck "$d/e.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a well-formed manifest did not PASS"; rc=1; }

  # (4a) the well-formed manifest claimed on its SELECTION split, with a spread but no spread_sources -> must FAIL
  #      (the spread warning shares nothing with the split checks; it must never skip them)
  python3 - "$d/e.json" "$d/e2.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1]))
m["chosen_model"]["deliverable_metric"].update(split="val", spread=0.01)
json.dump(m,open(sys.argv[2],"w"))
PYX
  if mlcheck "$d/e2.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a spread without spread_sources let the selection-split claim PASS"; rc=1; fi

  # (4b) a well-formed TUNING HAND-OFF -> must PASS
  python3 - "$d/e.json" "$d/h1.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1]))
m["handoff"]={"to_optimizer":{
  "decision_variables":[{"name":"c1","type":"continuous","bounds":[0.0,1.0],
                         "transform":"none","unit":"-","source":"ref:smith2020","status":"free"}],
  "evaluation_interface":{"entry_point":"eval.py","measured_cost_s":3.2},
  "split":{"selection_split":"val","deliverable_split":"test"}}}
json.dump(m,open(sys.argv[2],"w"))
PYX
  mlcheck "$d/h1.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a well-formed tuning hand-off did not PASS"; rc=1; }

  # (4c-4j) a task that REQUIRES the in-system run: the simulation owner's run manifest, fetched from its pull request,
  #     with its judge verdict beside it. done + the judge's fresh PASS -> PASS; a FAIL verdict -> FAIL; no manifest
  #     on disk -> FAIL; the older field name worker_run_manifest -> still PASS; a verdict about another manifest
  #     (stale sha) -> FAIL; a verdict the lead wrote itself (producer_kind cosolver) -> FAIL; `aposteriori` as a bare
  #     string -> a normal verdict, never a traceback; done with no offline split -> PASS (the split is then a WARN)
  for s in sim simf sims simc; do mkdir -p "$d/$s/verdicts"; printf '{"plan": {}}\n' > "$d/$s/run_manifest.json"; done
  python3 - "$d" <<'PYX'
import hashlib,json,sys
d = sys.argv[1]
h = hashlib.sha256(open(f"{d}/sim/run_manifest.json", "rb").read()).hexdigest()
for s, verdict, kind, sha in (("sim", "PASS", "subagent", h), ("simf", "FAIL", "subagent", h),
                              ("sims", "PASS", "subagent", "0" * 64), ("simc", "PASS", "cosolver", h)):
    json.dump({"role": "judge", "producer_kind": kind, "verdict": verdict, "subject": {"manifest_sha256": sha}},
              open(f"{d}/{s}/verdicts/judge_verdict.json", "w"))
PYX
  python3 - "$d/e.json" "$d" chosen_model <<'PYX'
import json,sys
src, d, key = sys.argv[1:4]
for out, field, path in (("ap_pass", "run_manifest", "sim"), ("ap_fail", "run_manifest", "simf"),
                         ("ap_none", "run_manifest", "nosuch"), ("ap_old", "worker_run_manifest", "sim"),
                         ("ap_stale", "run_manifest", "sims"), ("ap_self", "run_manifest", "simc")):
    m = json.load(open(src)); m["domain"]["validation"]["aposteriori"] = "required"
    m[key]["aposteriori"] = {"status": "done", field: f"{d}/{path}/run_manifest.json", "handoff": "h-001",
                             "qoi_vs_reference": {"Cf_RMSE": {"got": 0.0021, "reference": 0.0020}}}
    json.dump(m, open(f"{d}/{out}.json", "w"))
m = json.load(open(src)); m["domain"]["validation"]["aposteriori"] = "required"; m[key]["aposteriori"] = "pending"
json.dump(m, open(f"{d}/ap_str.json", "w"))
m = json.load(open(f"{d}/ap_pass.json")); dm = m[key].get("deliverable_metric")
if isinstance(dm, dict): dm.pop("split", None)
json.dump(m, open(f"{d}/ap_nosplit.json", "w"))
PYX
  mlcheck "$d/ap_pass.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a required in-system run recorded done, with the simulation owner's manifest and a PASS verdict, did not PASS"; rc=1; }
  if mlcheck "$d/ap_fail.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: an in-system run whose judge verdict is FAIL was accepted as done"; rc=1; fi
  if mlcheck "$d/ap_none.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: an in-system run marked done with no run manifest on disk was accepted"; rc=1; fi
  mlcheck "$d/ap_old.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: the older field name worker_run_manifest was refused"; rc=1; }
  if mlcheck "$d/ap_stale.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a judge verdict about another manifest (stale sha) was accepted"; rc=1; fi
  if mlcheck "$d/ap_self.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a verdict the lead wrote itself (producer_kind cosolver) was accepted"; rc=1; fi
  case "$(mlcheck "$d/ap_str.json" 2>&1)" in *Traceback*) echo "SELFTEST FAIL: aposteriori as a bare string crashed the gate"; rc=1;; esac
  mlcheck "$d/ap_nosplit.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a required in-system run recorded done failed for want of an offline split"; rc=1; }

  # the in-system run answered by a SPECIALIST: its own manifest with the verdict its gate wrote beside it. The gate
  #     records the manifest it checked; a fresh PASS -> done; the manifest changed since -> FAIL; an honest
  #     unavailable verdict -> FAIL (a declared gap is not a result)
  mkdir -p "$d/spec" "$d/specx" "$d/specu"
  cp "$d/e.json" "$d/spec/ml_manifest.json"; mlcheck "$d/spec/ml_manifest.json" >/dev/null 2>&1
  python3 -c 'import hashlib,json,sys; v=json.load(open(sys.argv[2])); sys.exit(0 if v.get("manifest_sha256") == hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest() else 1)' "$d/spec/ml_manifest.json" "$d/spec/ml_verdict.json" \
    || { echo "SELFTEST FAIL: the gate's verdict does not record the manifest it checked"; rc=1; }
  cp "$d/spec/ml_manifest.json" "$d/spec/ml_verdict.json" "$d/specx/"; printf ' \n' >> "$d/specx/ml_manifest.json"
  printf '{"unavailable": true, "gap": "the solver licence lapsed"}\n' > "$d/specu/ml_manifest.json"; mlcheck "$d/specu/ml_manifest.json" >/dev/null 2>&1
  python3 - "$d/e.json" "$d" chosen_model <<'PYX'
import json,sys
src, d, key = sys.argv[1:4]
for out, path in (("ap_spec", "spec"), ("ap_specx", "specx"), ("ap_specu", "specu")):
    m = json.load(open(src)); m["domain"]["validation"]["aposteriori"] = "required"
    m[key]["aposteriori"] = {"status": "done", "run_manifest": f"{d}/{path}/ml_manifest.json", "handoff": "h-002",
                             "qoi_vs_reference": {"Cf_RMSE": {"got": 0.0021, "reference": 0.0020}}}
    json.dump(m, open(f"{d}/{out}.json", "w"))
PYX
  mlcheck "$d/ap_spec.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a specialist's manifest with its fresh gate PASS beside it was not accepted as done"; rc=1; }
  if mlcheck "$d/ap_specx.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a specialist verdict about an earlier state of its manifest was accepted"; rc=1; fi
  if mlcheck "$d/ap_specu.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a specialist's honest-unavailable verdict was accepted as an in-system result"; rc=1; fi

  # (4c) a hand-off whose split hands the optimizer the deliverable partition -> must FAIL
  python3 - "$d/h1.json" "$d/h2.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1]))
m["handoff"]["to_optimizer"]["split"]={"selection_split":"test","deliverable_split":"test"}
json.dump(m,open(sys.argv[2],"w"))
PYX
  if mlcheck "$d/h2.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a hand-off licensing selection on the deliverable split was allowed to PASS"; rc=1; fi

  # (4d) a hand-off with an un-sourced bound -> must FAIL (an assumed bound must not be laundered)
  python3 - "$d/h1.json" "$d/h3.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1]))
del m["handoff"]["to_optimizer"]["decision_variables"][0]["source"]
json.dump(m,open(sys.argv[2],"w"))
PYX
  if mlcheck "$d/h3.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a hand-off bound with no source was allowed to PASS"; rc=1; fi

  # (4e) a CATEGORICAL hand-off variable carries a value set, not [lo,hi] -> must PASS
  python3 - "$d/h1.json" "$d/h6.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1]))
m["handoff"]["to_optimizer"]["decision_variables"]=[
  {"name":"solver","type":"categorical","bounds":["cg","gmres","bicgstab"],"source":"ref:smith2020"}]
json.dump(m,open(sys.argv[2],"w"))
PYX
  mlcheck "$d/h6.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a categorical hand-off variable was rejected"; rc=1; }

  # (4f) a CONTINUOUS variable whose bounds are not numeric -> must FAIL
  python3 - "$d/h1.json" "$d/h7.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1]))
m["handoff"]["to_optimizer"]["decision_variables"][0]["bounds"]=["lo","hi"]
json.dump(m,open(sys.argv[2],"w"))
PYX
  if mlcheck "$d/h7.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a continuous variable with non-numeric bounds was allowed to PASS"; rc=1; fi

  # (4g) measured_cost_s as prose instead of a number -> must FAIL
  python3 - "$d/h1.json" "$d/h8.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1]))
m["handoff"]["to_optimizer"]["evaluation_interface"]["measured_cost_s"]="about 3 seconds"
json.dump(m,open(sys.argv[2],"w"))
PYX
  if mlcheck "$d/h8.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a non-numeric measured_cost_s was allowed to PASS"; rc=1; fi

  # (5) a bare scalar deliverable metric (no run_log, no split) -> must FAIL
  cat > "$d/f.json" <<JSON
{"tier":"implementation","current_state":"done",
 "data":{"split":{"kind":"grouped","counts":{"train":8,"val":1,"test":1},"selection_split":"val"},
         "leakage_checks":{"pooled_preprocessing":"pass"}},
 "candidates":[{"id":"n1","selection_metric":0.25,"run_log":"$d/run.log","seed_ref":"r1"}],
 "domain":{"constraints":[],"validation":{"aposteriori":"not_applicable"}},
 "chosen_model":{"model_path":"m.pt","deliverable_metric":0.25}}
JSON
  if mlcheck "$d/f.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a bare scalar deliverable metric (no provenance) was allowed to PASS"; rc=1; fi

  # (6) hyperparameters tuned on the SAME split the deliverable is claimed on -> must FAIL
  cat > "$d/g.json" <<JSON
{"tier":"adaptation","current_state":"done",
 "data":{"split":{"kind":"grouped","counts":{"train":8,"val":1,"test":1},"selection_split":"val"},
         "leakage_checks":{"pooled_preprocessing":"pass"}},
 "tuning":{"performed":true,"method":"random","split":"test","trials_run":20},
 "candidates":[{"id":"n1","selection_metric":0.25,"run_log":"$d/run.log","seed_ref":"r1"}],
 "domain":{"constraints":[],"validation":{"aposteriori":"not_applicable"}},
 "chosen_model":{"model_path":"m.pt","deliverable_metric":{"value":0.25,"split":"test","run_log":"$d/run.log","baseline":0.9}}}
JSON
  if mlcheck "$d/g.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: tuning on the deliverable split was allowed to PASS"; rc=1; fi

  # (7) a comparison with no declared protocol / equal-budget flag -> must FAIL
  cat > "$d/h.json" <<JSON
{"tier":"adaptation","current_state":"done",
 "data":{"split":{"kind":"random-iid","counts":{"train":8,"val":1,"test":1},"selection_split":"val"},
         "leakage_checks":{"pooled_preprocessing":"pass"}},
 "comparison":{"results":[{"candidate":"rf","metric_mean":0.3},{"candidate":"nn","metric_mean":0.2}]},
 "candidates":[{"id":"n1","selection_metric":0.25,"run_log":"$d/run.log","seed_ref":"r1"}],
 "domain":{"constraints":[],"validation":{"aposteriori":"not_applicable"}},
 "chosen_model":{"model_path":"m.pt","deliverable_metric":{"value":0.25,"split":"test","run_log":"$d/run.log","baseline":0.9}}}
JSON
  if mlcheck "$d/h.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a comparison with no protocol/equal-budget was allowed to PASS"; rc=1; fi

  # (8) a fit stopped by an epoch count presented as convergence -> must FAIL
  cat > "$d/i.json" <<JSON
{"tier":"adaptation","current_state":"done",
 "data":{"split":{"kind":"random-iid","counts":{"train":8,"val":1,"test":1},"selection_split":"val"},
         "leakage_checks":{"pooled_preprocessing":"pass"}},
 "training":{"optimizer":"adamw","status":"converged","stopped_by":"max_epochs"},
 "candidates":[{"id":"n1","selection_metric":0.25,"run_log":"$d/run.log","seed_ref":"r1"}],
 "domain":{"constraints":[],"validation":{"aposteriori":"not_applicable"}},
 "chosen_model":{"model_path":"m.pt","deliverable_metric":{"value":0.25,"split":"test","run_log":"$d/run.log","baseline":0.9}}}
JSON
  if mlcheck "$d/i.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: an epoch count was accepted as fit convergence"; rc=1; fi

  # (9) a spec row marked deviated with no declared deviation -> must FAIL (silent substitution)
  cat > "$d/j.json" <<JSON
{"tier":"implementation","current_state":"done",
 "data":{"split":{"kind":"random-iid","counts":{"train":8,"val":1,"test":1},"selection_split":"val"},
         "leakage_checks":{"pooled_preprocessing":"pass"}},
 "spec":{"ledger":[{"item":"activation","verbatim":"tanh","status":"deviated","artifact":"models/net.py"}],
         "deviations":[]},
 "candidates":[{"id":"n1","selection_metric":0.25,"run_log":"$d/run.log","seed_ref":"r1"}],
 "domain":{"constraints":[],"validation":{"aposteriori":"not_applicable"}},
 "chosen_model":{"model_path":"m.pt","deliverable_metric":{"value":0.25,"split":"test","run_log":"$d/run.log","baseline":0.9}}}
JSON
  if mlcheck "$d/j.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: an undeclared spec substitution was allowed to PASS"; rc=1; fi

  # (10) STUDY-RECORD rows shared with the CFD gate. Each FAIL case must fail ON ITS ROW: a crash or an unrelated
  # FAIL also exits nonzero, and a test that accepts any nonzero exit passes for the wrong reason.
  _fails_with() { # _fails_with <manifest> <needle> <what>
    local o; if o="$(mlcheck "$1" 2>&1)"; then echo "SELFTEST FAIL: $3 was allowed to PASS"; rc=1
    elif ! printf '%s\n' "$o" | grep -qF -- "$2"; then echo "SELFTEST FAIL: $3 failed, but not on '$2'"; rc=1; fi
  }
  # SKILLREAD on a declared skill without a read record only WARNs (the records are self-reported): the gate must pass
  # AND print the WARN, since a passing exit alone cannot tell a WARN from a silent pass.
  _warns_with() { # _warns_with <manifest> <needle> <what>
    local o; if ! o="$(mlcheck "$1" 2>&1)"; then echo "SELFTEST FAIL: $3 FAILed; it must only WARN"; rc=1
    elif ! printf '%s\n' "$o" | grep -F -- "WARN mlcheck:" | grep -qF -- "$2"; then echo "SELFTEST FAIL: $3 passed without a WARN on '$2'"; rc=1; fi
  }
  mkdir -p "$d/sr/provenance"
  python3 - "$d/e.json" "$d/sr/m.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1])); m["skills_required"]=["machine_learning_agent:ml-data-discipline"]
json.dump(m,open(sys.argv[2],"w"))
PYX
  _warns_with "$d/sr/m.json" "SKILLREAD: 1 skill(s) declared but no skills_read.json next to the manifest — the records are self-reported" "a declared skill with no read record"
  printf '{not json\n' > "$d/sr/skills_read.json"
  _warns_with "$d/sr/m.json" "SKILLREAD: skills_read.json is not valid JSON" "an unreadable skills_read.json"
  printf '{"schema":1,"read":[{"name":"ml-data-discipline","role":"ml_scientist","path":"x","sha256":"0"}]}\n' > "$d/sr/skills_read.json"
  _warns_with "$d/sr/m.json" "(opened only by: ml_scientist)'] — the records are self-reported" "a skill opened only under a misspelled role"
  python3 - "$d/sr/m.json" "$d/sr/bad.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1])); m["skills_required"]=m["skills_required"][0]; json.dump(m,open(sys.argv[2],"w"))
PYX
  _fails_with "$d/sr/bad.json" "SKILLREAD: skills_required must be a list" "a skills_required that is not a list"
  printf '{"schema":1,"read":[{"name":"ml-data-discipline","role":"machine_learning_agent","path":"x","sha256":"0"}]}\n' > "$d/sr/skills_read.json"
  mlcheck "$d/sr/m.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a declared skill opened by its own role did not PASS"; rc=1; }
  echo '{}' > "$d/sr/provenance/overlay.json"
  _fails_with "$d/sr/m.json" "OVERLAYPROV: provenance/overlay.json lacks" "an overlay record with no hashes"
  echo '{"variation_id":"V","files":{"a.j2":"0"}}' > "$d/sr/provenance/overlay.json"
  mlcheck "$d/sr/m.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a complete overlay record did not PASS"; rc=1; }

  # (11) a relative path in the manifest is relative to the MANIFEST's folder, never the cwd: the cosolver re-runs the
  #      gate from another folder, so a sound package must PASS from anywhere and a file in the cwd must not count
  mkdir -p "$d/rel" "$d/rel2" "$d/away"
  cp "$d/run.log" "$d/rel/run.log"; echo "print(0.25)" > "$d/rel/score.py"
  python3 - "$d/e.json" "$d/rel/m.json" "$d/run.log" <<'PYX'
import json,sys
def rel(x): return {k: rel(v) for k, v in x.items()} if isinstance(x, dict) else [rel(v) for v in x] if isinstance(x, list) else ("run.log" if x == sys.argv[3] else x)
m=rel(json.load(open(sys.argv[1]))); m["chosen_model"]["deliverable_metric"]["produced_by"]="score.py"; m["artifacts"]=["run.log","score.py"]
json.dump(m,open(sys.argv[2],"w"))
PYX
  ( cd "$d/away" && mlcheck "$d/rel/m.json" >/dev/null 2>&1 ) || { echo "SELFTEST FAIL: manifest-relative paths did not PASS when the gate ran from another folder"; rc=1; }
  cp "$d/rel/m.json" "$d/rel2/m.json"
  if out="$(cd "$d/rel" && mlcheck "$d/rel2/m.json" 2>&1)"; then echo "SELFTEST FAIL: files found only in the gate's cwd were accepted as the manifest's"; rc=1
  elif [[ $out != *"produced_by 'score.py' does not exist"* ]]; then echo "SELFTEST FAIL: a manifest with files only in the cwd failed, but not on its missing produced_by"; rc=1; fi

  # (ENVSELFCODED) a self-coded piece with no known-answer test FAILs; with a reason and a passing one it PASSes
  python3 - "$d/e.json" "$d/sc1.json" "$d/sc2.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1]))
m["implementation"]={"method":"self_coded","reason":"no library implements this kernel"}
json.dump(m,open(sys.argv[2],"w"))
m["implementation"]["known_answer_test"]={"path":"kat.py","result":"PASS, 3 cases"}
json.dump(m,open(sys.argv[3],"w"))
PYX
  if out="$(mlcheck "$d/sc1.json" 2>&1)"; then echo "SELFTEST FAIL: a self-coded piece with no known-answer test PASSED"; rc=1
  elif [[ $out != *"ENVSELFCODED"* ]]; then echo "SELFTEST FAIL: a self-coded piece with no known-answer test failed, but not on ENVSELFCODED"; rc=1; fi
  mlcheck "$d/sc2.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a self-coded piece with a reason and a passing known-answer test did not PASS"; rc=1; }
  _warns_with "$d/e.json" "ENVSELFCODED: no" "a manifest that declares no implementation block"
  python3 - "$d/e.json" "$d/sc3.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1]))
m["chosen_model"]["implementation"]={"method":"self_coded","known_answer_test":{"path":"kat.py","result":"PASS, 3 cases"}}
json.dump(m,open(sys.argv[2],"w"))
PYX
  _fails_with "$d/sc3.json" "manifest.chosen_model is self_coded with no" "a nested self-coded piece with no reason"

  # (12) the split guard does not switch off when selection_split is missing: a named deliverable split with no selection
  #      split FAILs; `none` (MODE E, nothing selected) PASSes; a-posteriori done with no offline split still only WARNs
  python3 - "$d/e.json" "$d/ap_nosplit.json" "$d" <<'PYX'
import json,sys
src, apn, d = sys.argv[1:4]
m=json.load(open(src)); del m["data"]["split"]["selection_split"]; json.dump(m,open(f"{d}/ns1.json","w"))
m["data"]["split"]["selection_split"]="none"; json.dump(m,open(f"{d}/ns2.json","w"))
m=json.load(open(apn)); del m["data"]["split"]["selection_split"]; json.dump(m,open(f"{d}/ns3.json","w"))
PYX
  _fails_with "$d/ns1.json" "data.split.selection_split not declared, but the deliverable is claimed on 'test'" "a deliverable split with no selection split"
  mlcheck "$d/ns2.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: selection_split 'none' (MODE E, nothing selected) did not PASS"; rc=1; }
  _warns_with "$d/ns3.json" "data.split.selection_split not declared — cannot verify" "a-posteriori done with neither an offline split nor a selection split"

  # (13) a fit recorded converged names its criterion, not a count or budget (the stop-reason pattern): each count-only
  #      text FAILs, each real criterion PASSes; a count is the honest stop of an undertrained or unconverged fit
  mkdir -p "$d/stop"
  python3 - "$d/e.json" "$d/stop" <<'PYX'
import json,sys
src, out = sys.argv[1:3]
count_only = ["ran 200 epochs", "max_iter", "maxiter", "budget exhausted", "300 evaluations", "20 iterations",
              "ran 20 generations", "max_generations reached", "STOP-B budget", "max_epochs", "epochs", "n_epochs",
              "fixed_epochs", "iteration_count", "max_iterations", "n_evals", "max_evals", "fixed_budget", "budget",
              "budget_spent", "Maximum number of function evaluations has been exceeded.",
              "ran 200 epochs (final loss 0.01)", "{'maxfevals': 300}",
              "Maximum iterations (200) reached and the optimization hasn't converged yet.",
              "walltime", "lbfgs failed to converge (status=1): STOP: TOTAL NO. of ITERATIONS REACHED LIMIT", "max_trials",
              "max_iter reached before convergence", "no convergence within 500 epochs",
              "convergence not reached after 200 epochs", "max_iter=100 (ConvergenceWarning)",
              "ran 200 epochs; loss was decreasing", "200 epochs, val loss improved to 0.12", "increased max_iter to 500"]
criteria = ["early stopping on val loss after 200 epochs", "val loss plateau (patience 20 epochs)",
            "val RMSE plateau over n_estimators 50-800 (within 0.06 mm)",
            "Nelder-Mead fatol 1e-4 and xatol 1e-4 (simplex spread)",
            "relative improvement < 1e-3 over a window of 50 evaluations",
            "no improvement beyond the measured noise over K=30 evaluations",
            "gradient norm < 1e-6 at iteration 312", "CMA-ES sigma below 1e-8 after 3000 evaluations",
            "pycma termination {'tolfun': 1e-11}", "lbfgs CONVERGENCE: REL_REDUCTION_OF_F_<=_FACTR*EPSMCH",
            "loss plateau AND validation plateau over the last 50 epochs",
            "STOP-C: incumbent improved 0.00% (< 0.1%) over the last 3 generations",
            "early_stopping", "converged after 200 epochs", "patience 20 epochs", "STOP-A target_met after 120 evaluations",
            "val loss no better for 10 epochs", "unchanged for 10 epochs", "loss stable over the last 50 epochs",
            "levelled off after 300 epochs", "target accuracy reached at epoch 40", "val acc >= 0.95 at epoch 30",
            "val accuracy ≥ 0.95 after 30 epochs", "val loss rising for 10 epochs", "conv after 37 epochs",
            "ES at epoch 37 (pat=10)", "10 epochs without val gain", "no new incumbent in 20 generations",
            "incumbent unchanged over 30 evals", "target objective 0.01 reached after 120 evaluations",
            "objective threshold met after 50 evals", "front stable over 10 generations",
            "converged; loss still decreasing slowly (1e-7/epoch, below tol)",
            "validation loss stopped decreasing for 10 epochs", "converged (no non-convergence warnings)"]
def put(name, text, status="converged"):
    m=json.load(open(src)); m["training"]={"optimizer":"adamw","stopped_by":text}
    if status is not None: m["training"]["status"]=status
    json.dump(m,open(f"{out}/{name}.json","w")); open(f"{out}/{name}.txt","w").write(text)
for i, t in enumerate(count_only): put(f"f{i:02d}", t)
for i, t in enumerate(criteria): put(f"p{i:02d}", t)
put("u1", "max_epochs", "undertrained"); put("u2", "ran 200 epochs", "did_not_converge"); put("u3", "max_epochs", None)
put("n1", "loss still decreasing when stopped")
for st in ("trained", "done", "early_stopped"): put(f"s_{st}", "max_epochs", st)
PYX
  for f in "$d"/stop/f*.json; do _fails_with "$f" "FAIL mlcheck: training.stopped_by" "the count-only stop reason '$(cat "${f%.json}.txt")' on a converged fit"; done
  for f in "$d"/stop/p*.json; do mlcheck "$f" >/dev/null 2>&1 || { echo "SELFTEST FAIL: the stop criterion '$(cat "${f%.json}.txt")' was refused"; rc=1; }; done
  mlcheck "$d/stop/u1.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: an honest undertrained fit stopped by max_epochs was refused"; rc=1; }
  mlcheck "$d/stop/u2.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a did_not_converge fit stopped by its epoch count was refused"; rc=1; }
  _fails_with "$d/stop/u3.json" "training.stopped_by 'max_epochs' is a count or budget" "an epoch count on a fit with no status"
  _fails_with "$d/stop/n1.json" "says the fit did not converge" "a converged fit whose stop reason says it was still descending"
  for st in trained done early_stopped; do
    _fails_with "$d/stop/s_$st.json" "training.stopped_by 'max_epochs' is a count or budget" "an epoch count on a fit with status '$st'"
  done

  # (14) the deliverable value is a number in its run_log at the log's printed precision: a typo FAILs, a value found
  #      only as a substring of another number ("1.0" in "4.1") FAILs, scientific notation and a value the manifest
  #      rounds (2.063 for the log's 2.0632452...) PASS
  mkdir -p "$d/v"
  printf 'final test rmse 4.1 mm; 7.9 mm\n' > "$d/v/coin.log"; printf 'final test rmse = 2.063e+00\n' > "$d/v/sci.log"
  printf '{"rmse": 2.0632452461635933}\n' > "$d/v/full.log"
  printf 'test mse 1234.5678\nmse 12345.67\n' > "$d/v/big.log"; printf 'test accuracy: 92.34%%\n' > "$d/v/pct.log"
  printf 'mse 12,345.6\nr2 \xe2\x88\x920.51\nRMSE: 2,063\n' > "$d/v/fmt.log"; printf 'rmse 0.2063\n' > "$d/v/r3.log"
  printf 'test accuracy 0.9003\nval loss 12.03\n' > "$d/v/z.log"; printf 'test accuracy 0.9006\n' > "$d/v/z6.log"
  python3 - "$d/e.json" "$d" <<'PYX'
import json,sys
src, d = sys.argv[1:3]
for out, value, log in (("v1", 0.26, f"{d}/run.log"), ("v2", 1.0, f"{d}/v/coin.log"),
                        ("v3", 2.0632452461635933, f"{d}/v/sci.log"), ("v4", 2.063, f"{d}/v/full.log"),
                        ("v5", 1235, f"{d}/v/big.log"), ("v6", 12350.0, f"{d}/v/big.log"), ("v7", 0.9234, f"{d}/v/pct.log"),
                        ("v8", 12345.6, f"{d}/v/fmt.log"), ("v9", -0.51, f"{d}/v/fmt.log"), ("v10", 2.063, f"{d}/v/fmt.log"),
                        ("v11", 0.21, f"{d}/v/r3.log"), ("v12", 0.9, f"{d}/v/z.log"), ("v13", 12.0, f"{d}/v/z.log"),
                        ("v14", 0.9, f"{d}/v/z6.log")):
    m=json.load(open(src)); m["chosen_model"]["deliverable_metric"].update(value=value, run_log=log)
    json.dump(m,open(f"{d}/v/{out}.json","w"))
PYX
  _fails_with "$d/v/v1.json" "deliverable_metric value 0.26 is not in its run_log" "a deliverable value its log does not hold (a typo)"
  _fails_with "$d/v/v2.json" "deliverable_metric value 1.0 is not in its run_log" "a deliverable value found only inside another number (1.0 in 4.1)"
  mlcheck "$d/v/v3.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a deliverable value printed in scientific notation was not found"; rc=1; }
  mlcheck "$d/v/v4.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a deliverable value the manifest rounds to 4 figures was not found"; rc=1; }
  mlcheck "$d/v/v5.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a deliverable value the manifest rounds to whole units (1235 for 1234.5678) was not found"; rc=1; }
  mlcheck "$d/v/v6.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a deliverable value the manifest rounds to tens (12350.0 for 12345.67) was not found"; rc=1; }
  mlcheck "$d/v/v7.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a deliverable fraction printed as a percentage (92.34%) was not found"; rc=1; }
  mlcheck "$d/v/v8.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a deliverable value printed with thousands separators (12,345.6) was not found"; rc=1; }
  mlcheck "$d/v/v9.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a deliverable value printed with a Unicode minus was not found"; rc=1; }
  _fails_with "$d/v/v10.json" "deliverable_metric value 2.063 is not in its run_log" "a value printed with a decimal comma (not read: 2,063 is 2063)"
  _fails_with "$d/v/v11.json" "deliverable_metric value 0.21 is not in its run_log" "a manifest value with fewer than 3 significant figures"
  mlcheck "$d/v/v12.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a value rounded to 3 figures whose last is 0 (0.9 for 0.9003) was not found"; rc=1; }
  mlcheck "$d/v/v13.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a value rounded to 3 figures whose last is 0 (12.0 for 12.03) was not found"; rc=1; }
  _fails_with "$d/v/v14.json" "deliverable_metric value 0.9 is not in its run_log" "0.9 for a logged 0.9006 (which rounds to 0.901)"

  # (15) a locked test partition with no lockbox.json beside the manifest WARNs (no look at it is on record: the file
  #      was never made, or was deleted); with the file the WARN is gone
  mkdir -p "$d/lb"; echo '["u7", "u9"]' > "$d/lb/test_ids.json"
  python3 - "$d/e.json" "$d/lb/m.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1])); m["data"]["split"]["test_ids_path"]="test_ids.json"; json.dump(m,open(sys.argv[2],"w"))
PYX
  _warns_with "$d/lb/m.json" "LOCKBOX: data.split.test_ids_path names a locked test partition, but there is no lockbox.json" "a locked test partition with no lockbox.json"
  printf '{"schema":1,"max_contacts":1,"test_cases":["test"],"allowed_phases":["final"],"contacts":[]}\n' > "$d/lb/lockbox.json"
  if mlcheck "$d/lb/m.json" 2>&1 | grep -qF "no lockbox.json"; then echo "SELFTEST FAIL: the no-lockbox WARN stayed after lockbox.json was made"; rc=1; fi

  rm -rf "$d"
  [ "$rc" -eq 0 ] && echo "PASS selftest: mlcheck agrees with all 138 known-answer cases" \
                  || echo "FAIL selftest: mlcheck disagrees with a known answer — do NOT trust its verdicts"
  return "$rc"
}

cmd="${1:-}"; shift || true
case "$cmd" in
  mlcheck)  mlcheck "$@" ;;
  selftest) selftest ;;
  *) echo "usage: gate.sh mlcheck <ml_manifest.json> | gate.sh selftest"; exit 2 ;;
esac
