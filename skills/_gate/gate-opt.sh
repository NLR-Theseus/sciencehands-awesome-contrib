#!/usr/bin/env bash
# gate.sh — mechanical integrity verifier for the optimizer agent.
#
# The executable "enforcement arm" of the optimizer skills: it does NOT advise, it CHECKS. It reads
# opt_manifest.json (+ the trace on $SCRATCH) and verifies the RESULT is STRUCTURALLY COMPLETE,
# PROVENANCED and SELF-CONSISTENT — the reported best is an actual row in the trace carrying that
# value, convergence is a criterion actually met rather than an iteration count, the declared
# constraints are recorded and re-checked at the final values, the chosen values lie inside the
# manifest's own declared bounds, and the task-declared validation depth is honored. The completion
# gate in the optimizer prompt forbids reporting "optimum_ready" while any row is FAIL; a requester
# reads the opt_verdict.json it writes, and a judge re-runs its own installed copy.
#
# WHAT THIS GATE DOES NOT DO — deliberately, and permanently:
#   It NEVER checks whether an objective value is GOOD, whether an improvement is large enough, or
#   whether a constraint margin is comfortable. No value bands, no domain constants. Those are the
#   agent's judgement to state and the judge's to review. Bounds are read FROM the manifest, never
#   hardcoded here.
#
# FAST STATIC check (parses artifacts, no compute) — run on a login node before returning
# "optimum_ready". On the cluster, stage this file in the study as tools/gate.sh (opt-results-package §6).
#
# Usage:
#   gate.sh optcheck <opt_manifest.json>   # provenance + real convergence + constraints + bounds + depth
#   gate.sh selftest                       # known-answer test of THIS gate (run once per study)
#   SKILLREAD (each declared skill recorded in skills_read.json beside the manifest) WARNs, never FAILs: the read
#   records are self-reported, so record only skills actually opened. A skills_required that is not a list FAILs.
#   ENVSELFCODED (skill environment): no `implementation` block WARNs; a `self_coded` one needs a reason and a passing
#   known_answer_test, else it FAILs.

set -uo pipefail

_optcheck_py() {
  python3 - "$1" <<'PY'
import json, sys, os, hashlib, re
try:
    m = json.load(open(sys.argv[1]))
except Exception as e:
    print(f"FAIL optcheck: manifest not valid JSON: {e}"); sys.exit(2)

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

# FIELD the manifest's containers (`problem_card`, `budget`, `budget_spent`, `objective`, `best`, `convergence`, `spec`, `chosen`, `chosen.constraints`, `chosen.multi_objective`, `domain`, …) | whenever the gate reads one of them | opt-results-package §2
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

# FIELD the verdict file beside `chosen.aposteriori.run_manifest` (`ml_verdict.json` or `opt_verdict.json` beside a specialist's manifest, `verdicts/judge_verdict.json` beside a lead's `run_manifest.json`) | when the a-posteriori mode is done and that manifest exists | opt-evaluate §Tier B; opt-results-package §6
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

ITER_FAKE = {"iterations", "iteration", "iteration_count", "max_iterations", "max_iter",
             "n_iter", "num_iterations", "evaluations", "n_evals", "budget", "budget_spent",
             "max_evals", "fixed_budget"}
# trace phases that hold held-out (lockbox) scores, taken once after the parameters are frozen: never the best; nor is a
# role-check row (phase validation, fidelity `<f>@validation` or `<f>@guardrail`), which scores another objective
HELD_OUT_PHASES = ("final", "aposteriori", "baseline_check", "test")
FAILED_STATUSES = ("failed", "timeout", "timed_out", "infeasible", "abandoned", "diverged", "error", "crashed", "killed",
                   "cancelled")    # a row with one of these is no evaluated result, whatever objective it carries
def _is_role(r):
    return (str(r.get("phase") or "").strip().lower() == "validation"
            or str(r.get("fidelity") or "").strip().lower().endswith(("@validation", "@guardrail")))
def _held_or_role(r):
    return (_is_role(r) or str(r.get("phase") or "").strip().lower() in HELD_OUT_PHASES
            or str(r.get("fidelity") or "").strip().lower().endswith("@test"))
def _dig(o, *ks):
    for k in ks:
        o = o.get(k) if isinstance(o, dict) else None
    return o
def _params_key(p):
    """One key per parameter set (values to 10 significant figures): a point evaluated again has the same key."""
    try:
        return json.dumps({k: (float(f"{v:.10g}") if num(v) else v) for k, v in p.items()} if isinstance(p, dict) else p,
                          sort_keys=True, default=str)
    except Exception:
        return repr(p)
def _sense_text(s, field=False):
    """'max' or 'min' from a direction in words; None when unclear. A `direction`/`sense`/`goal` value may be a bare
    word ("max", "higher"); a free text needs a verb or a comparison ("maximize the yield", "higher is better"), so
    "the maximum error over the cases" says nothing."""
    s = str(s or "").strip().lower()
    if field and re.match(r"(?:max\w*|high\w*|larg\w*|great\w*|increas\w*|ascend\w*|up)\b", s):
        return "max"
    if field and re.match(r"(?:min\w*|low\w*|small\w*|less|decreas\w*|descend\w*|down)\b", s):
        return "min"
    mx = bool(re.search(r"\bmaximi[sz]\w*|\b(?:higher|larger|greater|bigger) (?:is|=) better", s))
    mn = bool(re.search(r"\bminimi[sz]\w*|\b(?:lower|smaller|less) (?:is|=) better", s))
    return "max" if mx and not mn else "min" if mn and not mx else None
def _sense(o):
    """The objective's direction from a block (`direction`, `sense` or `goal`, else its `description`) or a free text."""
    if isinstance(o, dict):
        for k in ("direction", "sense", "goal"):
            if _sense_text(o.get(k), field=True):
                return _sense_text(o.get(k), field=True)
        return _sense_text(o.get("description"))
    return _sense_text(o) if isinstance(o, str) else None

# 0) honest degradation PASSES.
# FIELD `unavailable`, `gap` (or `reason`) | when `unavailable` is true | opt-results-package §9
if m.get("unavailable") is True:
    if not has(m.get("gap")) and not has(m.get("reason")):
        warns.append("unavailable:true with no 'gap'/'reason' field — say WHAT is missing and what would unblock it")
    # the record too, over any older one beside this manifest: a verdict an earlier attempt left (a PASS for a result
    # since withdrawn) must never stand beside the manifest that now declares the gap
    out = os.path.join(_base, "opt_verdict.json")
    try:
        open(out, "w").write(json.dumps({"gate": "optcheck", "pass": True, "fails": [], "warns": warns, "unavailable": True,
                                         "manifest_sha256": _file_sha256(sys.argv[1]),
                                         "gap": m.get("gap") or m.get("reason")}, indent=2))
    except Exception as e:
        print(f"WARN optcheck: could not write verdict file: {e}"); out = "(not written)"
    print("PASS optcheck: manifest declares unavailable:true (honest degradation) — not a fabricated result")
    for w in warns: print("WARN optcheck:", w)
    print(f"(verdict written to {out})")
    sys.exit(0)

# 1) method + budget declared, not exceeded.
# FIELD `method` | always | opt-results-package §2
if not has(m.get("method")):
    fails.append("optimization method not declared (name + library + settings + rationale)")
card = as_dict(m.get("problem_card"), "problem_card")
# FIELD `budget_spent.<k>` vs `budget.<k>` (or `problem_card.budget.<k>`) | for each numeric `budget_spent` entry with a numeric cap | opt-search-loop §9; opt-problem-triage §E
budget = as_dict(m.get("budget") or card.get("budget"), "budget")
spent  = as_dict(m.get("budget_spent"), "budget_spent")
for k, used in spent.items():
    cap = budget.get(k)
    if cap is not None and num(used) and num(cap) and used > cap:
        fails.append(f"budget exceeded: {k} {used} > cap {cap}")
# A declared gradient must have been VERIFIED. Keyed on the card's own `gradients` field, so a
# derivative-free run is asked for nothing. A wrong adjoint does not crash — it converges cleanly
# to the wrong place, which is why this is presence-required rather than advisory.
# FIELD `method.gradient_check` (or `gradient_check`) | when `problem_card.gradients` is not none | opt-method-select §3b
grad = str(card.get("gradients") or "none").strip().lower()
if grad not in ("none", "", "null"):
    meth = m.get("method")
    gc = (meth.get("gradient_check") if isinstance(meth, dict) else None) or m.get("gradient_check")
    if not has(gc):
        fails.append(f"problem_card.gradients='{grad}' but no gradient_check recorded (opt-method-select 3b) — run the finite-difference/Taylor sweep, or record {{\"status\":\"not_applicable\",\"reason\":...}}")

# FIELD `current_state` | always | opt-results-package §2; opt-search-loop §9
if not has(m.get("current_state")):
    warns.append("no current_state — a fresh instance cannot resume without re-deriving context")
# FIELD `stop_reason` | always | opt-search-loop §9
if not has(m.get("stop_reason")):
    warns.append("no stop_reason recorded — which rule actually ended the search?")

# 1b) OBJECTIVE construction, when the objective is built from more than one quantity. Structure only:
# an unnormalized sum of quantities in different units optimizes whichever has the largest numbers, and
# it does so with a clean trace and a convergent search. Single-quantity objectives are asked nothing.
# FIELD `objective.quantities[i]`, `objective.quantities[i].name` | when `objective.quantities` lists more than one quantity | opt-objective-design §10
obj = as_dict(m.get("objective"), "objective")
qs = obj.get("quantities") if isinstance(obj.get("quantities"), list) else None
if qs and len(qs) > 1:
    # FIELD `objective.quantities[i]`, `objective.quantities[i].name` | when `objective.quantities` lists more than one quantity | opt-objective-design §10
    for q in qs:
        # FIELD `objective.quantities[i]`, `objective.quantities[i].name` | when `objective.quantities` lists more than one quantity | opt-objective-design §10
        if not isinstance(q, dict):
            fails.append("objective.quantities entries must be named blocks, not bare values")
            continue
        nm = q.get("name") or "<unnamed>"
        # FIELD `objective.quantities[i]`, `objective.quantities[i].name` | when `objective.quantities` lists more than one quantity | opt-objective-design §10
        if not has(q.get("name")):
            fails.append("an objective.quantities entry has no name")
        # FIELD `objective.quantities[i].normalization` (`kind`, `value`, `source`) | when `objective.quantities` lists more than one quantity | opt-objective-design §3; opt-objective-design §10
        nz = q.get("normalization")
        if not has(nz):
            fails.append(f"objective quantity '{nm}' has no declared normalization (opt-objective-design 3) — summed raw, the largest-magnitude quantity is the only one being fitted")
        elif not isinstance(nz, dict):
            fails.append(f"objective quantity '{nm}' normalization must be a block with {{kind, value, source}} (opt-objective-design 10), not a bare value")
        elif not has(nz.get("source")):
            fails.append(f"objective quantity '{nm}' normalization has no source — a scale chosen silently is an undeclared weighting")
    # FIELD `objective.failure_policy` | when `objective.quantities` lists more than one quantity | opt-objective-design §7; opt-objective-design §10
    if not has(obj.get("failure_policy")):
        fails.append("multi-quantity objective with no failure_policy (opt-objective-design 7) — what a failed unit contributes to the aggregate must be stated, or the aggregate is partly meaningless")

# 2) the trace exists on disk (provenance for every objective value).
# FIELD `trace_path` (the trace file and its rows) | always | opt-search-loop §1; opt-results-package §3
tp = m.get("trace_path")
rows = []
if not has(tp) or not os.path.exists(_rel(tp)):
    fails.append("trace_path missing or not on disk -> objective values have no provenance")
else:
    try:
        with open(_rel(tp), "r", errors="ignore") as fh:
            for line in fh:
                line = line.strip()
                if not line: continue
                try: rows.append(json.loads(line))
                except Exception: pass
        if not rows:
            fails.append(f"trace at {tp} contains no parsable rows")
    except Exception as e:
        fails.append(f"trace at {tp} unreadable: {e}")

# 3) the reported best is a REAL row in the trace, carrying that value. A row a later row supersedes (its `supersedes`
#    list: tuning_lib.py confirm --rerun, once a case that ignored the parameters is fixed) is not a result: never the
#    best, and out of the range of evaluated values (campaign_lib.superseded_ids). No `supersedes` key: as before.
_gone = {str(x) for r in rows if isinstance(r, dict) and isinstance(r.get("supersedes"), list) for x in r["supersedes"]}
# FIELD `best.objective` (or `best.apriori_objective`) | always | opt-evaluate §Emit
best = as_dict(m.get("best"), "best")
if not has(best) or not has(best.get("objective", best.get("apriori_objective"))):
    fails.append("no best objective recorded")
else:
    bval = best.get("objective", best.get("apriori_objective"))
    # FIELD `best.eval_log` | when `best.eval_log` is set | opt-results-package §3
    el = best.get("eval_log")
    if has(el) and not os.path.exists(_rel(el)):
        fails.append(f"best objective references an eval_log that does not exist: {el}")
    # FIELD `best.eval_id`, `best.objective` vs that row of the trace | when the trace has rows | opt-search-loop §1; opt-results-package §3
    bid = best.get("eval_id")
    if rows:
        # FIELD `best.eval_id`, `best.objective` vs that row of the trace | when the trace has rows | opt-search-loop §1; opt-results-package §3
        if has(bid):
            match = [r for r in rows if str(r.get("eval_id")) == str(bid)]
            if not match:
                fails.append(f"best.eval_id '{bid}' is not a row in the trace -> the reported optimum has no provenance")
            elif str(bid) in _gone:
                # FIELD `best.eval_id` vs the trace rows' `supersedes` lists | when `best.eval_id` is a row in the trace | opt-search-loop §1
                fails.append(f"best.eval_id '{bid}' is superseded by a later row (its `supersedes` names it) -> not a result; take the best from the rows that replaced it")
            elif num(bval) and num(match[0].get("objective")) and abs(match[0]["objective"] - bval) > 1e-9 * max(1.0, abs(bval)):
                # FIELD `best.eval_id`, `best.objective` vs that row of the trace | when the trace has rows | opt-search-loop §1; opt-results-package §3
                fails.append(f"best.objective {bval} does not match trace row {bid} ({match[0].get('objective')}) -> reported value is not the evaluated value")
        else:
            fails.append("best.eval_id not recorded -> the reported optimum cannot be located in the trace")
        # FIELD `best.objective` vs the range of the trace's feasible, live `objective` values | when the trace has rows and `best.objective` is a number | opt-search-loop §1; opt-results-package §3
        if num(bval):
            objs = [r.get("objective") for r in rows if num(r.get("objective")) and r.get("feasible") is not False and str(r.get("eval_id")) not in _gone]
            if objs and (bval < min(objs) - 1e-9 * max(1.0, abs(bval)) or bval > max(objs) + 1e-9 * max(1.0, abs(bval))):
                fails.append(f"best.objective {bval} lies outside the range of feasible evaluated values in the trace -> not an evaluated result")
        # The best is the best evaluated point. Never a held-out row (scored once, after the parameters are frozen) or a
        # role-check row (another objective); and no other point evaluated at its fidelity (live, feasible tuning rows, a
        # point's repeats averaged) is better beyond the noise measured there: the recorded spread, that point's own
        # objective_spread and the spread of its repeats, the spread of the best's own repeats (never counted against it).
        # Exempt: a best the validation cases chose (`best.selection`, or a role-check row with its parameters) and a
        # front. With no direction recorded, only a best beaten both ways (neither the lowest nor the highest) FAILs.
        _brow = next((r for r in rows if isinstance(r, dict) and has(bid) and str(r.get("eval_id")) == str(bid)), None)
        _bheld = _brow is not None and _held_or_role(_brow)
        # FIELD `best.eval_id` vs its trace row's `phase` and `fidelity` (held out: phase final, aposteriori, baseline_check or test, or a fidelity `<f>@test`; role check: phase validation, or a fidelity `<f>@validation` or `<f>@guardrail`) | when `best.eval_id` is a row in the trace | opt-evaluate §Tier B
        if _bheld:
            fails.append(f"best.eval_id '{bid}' is a held-out or role-check row (phase {_brow.get('phase')!r}, fidelity "
                         f"{_brow.get('fidelity')!r}) — a held-out score is taken once, after the parameters are frozen, and a "
                         "role-check score is another objective: neither is the best; report the tuning row of those "
                         "parameters (opt-evaluate §Tier B)")
        _dir = _sense(obj) or _sense(_dig(m, "domain", "objective"))
        _noise = max([float(x) for x in (best.get("objective_spread"), _dig(m, "chosen", "robustness", "repeats", "objective_spread"),
                                         _dig(m, "problem_card", "noise", "spread"), _dig(m, "domain", "noise", "spread"),
                                         _dig(m, "problem_card", "noise"), _dig(m, "domain", "noise"))
                      if num(x) and 0 <= x < float("inf")] or [0.0])
        _bkey = _params_key(_brow.get("params")) if _brow is not None else None
        _byrole = str(_dig(best, "selection", "by") or "").strip().lower() in ("validation", "guardrail") or any(
            isinstance(r, dict) and _is_role(r) and _params_key(r.get("params")) == _bkey for r in rows)
        _front = str(_dig(m, "chosen", "multi_objective", "reading") or "").strip().lower() == "front"
        _bo = _brow.get("objective") if _brow is not None and num(_brow.get("objective")) else bval
        _mean = lambda g: sum(x["objective"] for x in g) / len(g)  # noqa: E731
        _spr = lambda g: max([max(x["objective"] for x in g) - min(x["objective"] for x in g)]  # noqa: E731
                             + [float(x["objective_spread"]) for x in g if num(x.get("objective_spread")) and 0 <= x["objective_spread"] < float("inf")])
        _beat, _bm, _bs = {"min": [], "max": []}, _bo, 0.0
        if _brow is not None and not _bheld and str(bid) not in _gone and num(_bo) and not _byrole and not _front:
            _grp = {}
            for r in rows:
                if (isinstance(r, dict) and r.get("feasible") is True and num(r.get("objective")) and abs(r["objective"]) < float("inf")
                        and r.get("fidelity") == _brow.get("fidelity") and str(r.get("eval_id")) not in _gone and not _held_or_role(r)
                        and str(r.get("status") or "ok").strip().lower() not in FAILED_STATUSES):
                    _grp.setdefault(_params_key(r.get("params")), []).append(r)
            _own = _grp.pop(_bkey, [])
            _bm, _bs = (_mean(_own), _spr(_own)) if _own else (_bo, 0.0)
            for g in _grp.values():
                _tol = max(1e-9 * max(1.0, abs(_bm)), _noise, _bs, _spr(g))
                if _bm - _mean(g) > _tol:
                    _beat["min"].append(g)
                if _mean(g) - _bm > _tol:
                    _beat["max"].append(g)
        _better = _beat[_dir] if _dir else (_beat["min"] if _beat["min"] and _beat["max"] else [])
        # FIELD `best.objective` vs the other points evaluated at the best's fidelity (live, feasible tuning rows; with the direction in `objective` or `domain.objective` (`direction`, `sense`, `goal`, or "maximize …" in words), the measured noise (`best.objective_spread`, the repeat spread, `noise.spread`, each point's `objective_spread` and repeats), and `best.selection`) | when `best.eval_id` is a row in the trace that is neither held out nor a role check | opt-evaluate §Robust final selection
        if _better:
            _bg = (max if _dir == "max" else min)(_better, key=_mean)
            _gt = max(1e-9 * max(1.0, abs(_bm)), _noise, _bs, _spr(_bg))
            fails.append(f"best.objective {_bo:.7g} is not the best evaluated value at fidelity {_brow.get('fidelity')!r}: the point "
                         f"of trace row {_bg[0].get('eval_id')} ({_bg[0].get('phase') or 'no phase'}) scores {_mean(_bg):.7g}"
                         f"{f' (mean of {len(_bg)})' if len(_bg) > 1 else ''} against {_bm:.7g}"
                         f"{' (the mean of its repeats)' if _bm != _bo else ''}, better by more than the noise measured there "
                         f"({_gt:.3g}) for {'a maximized objective' if _dir == 'max' else 'a minimized objective' if _dir else 'an objective with no recorded direction, and the best is neither the lowest nor the highest'} "
                         "— report the trace's best feasible tuning row, or record why another point was chosen: "
                         "`best.selection` when the validation cases chose it, the measured noise it ties within "
                         "(`best.objective_spread`), the objective's direction (`domain.objective.direction`) "
                         "(opt-evaluate §Robust final selection)")
# FIELD `initial` | always | opt-results-package §8
if not has(m.get("initial")):
    warns.append("no 'initial' entry — an optimum reported without the objective at the starting point is uninterpretable")

# 4) convergence is a REAL criterion, not an iteration/budget count (ITER_FAKE, or the stop-reason pattern above), and
#    a criterion recorded as met does not say the search did not converge.
# FIELD `convergence.criterion` (with `convergence.met`) | always | opt-evaluate §Convergence
conv = as_dict(m.get("convergence"), "convergence")
crit = str(conv.get("criterion", "")).strip().lower()
if not has(crit):
    fails.append("no convergence criterion recorded")
elif crit in ITER_FAKE or _count_only(crit):
    fails.append(f"convergence criterion '{crit}' is an iteration/budget count, not real convergence (\"ran N evals\" != "
                 "converged) — name the criterion and its tolerance or window (opt-evaluate §Convergence); a cap reached "
                 "first is met: false")
elif conv.get("met") is True and _says_unconverged(crit):
    fails.append(f"convergence.met is true but the criterion '{crit}' says the search did not converge — record met: "
                 "false and report the result as budget-limited and provisional (opt-evaluate §Convergence)")
# FIELD `convergence.value` | when `convergence.met` is true | opt-evaluate §Convergence
if conv.get("met") is True and not has(conv.get("value")):
    fails.append("convergence claimed MET but no measured value recorded (what was the improvement/step/window?)")
# FIELD `convergence.met` | when `convergence.met` is false | opt-evaluate §Convergence; opt-search-loop §9
if conv.get("met") is False:
    warns.append("optimizer did not converge (budget-limited) — honest, but the optimum is provisional")

# (4b) SPEC LEDGER: an explicitly specified item must be closed by an artifact, or appear as a
#      declared deviation. Structure only — the gate never judges whether the spec was wise, only
#      whether it was honoured or the departure was declared.
# FIELD `spec.ledger`, each row's `verbatim` | when `spec` is recorded | opt-spec-ledger §1; opt-spec-ledger §8
spec = as_dict(m.get("spec"), "spec")
if has(spec):
    led = spec.get("ledger")
    # FIELD `spec.ledger`, each row's `verbatim` | when `spec` is recorded | opt-spec-ledger §1; opt-spec-ledger §8
    if not isinstance(led, list) or not led:
        fails.append("spec block present but 'ledger' is empty — record each specified item verbatim")
    else:
        devs = {str(d.get("item")) for d in (spec.get("deviations") or []) if isinstance(d, dict)}
        for row in led:
            # FIELD `spec.ledger`, each row's `verbatim` | when `spec` is recorded | opt-spec-ledger §1; opt-spec-ledger §8
            if not isinstance(row, dict):
                fails.append("spec.ledger rows must be objects"); continue
            item = row.get("item", "?")
            # FIELD `spec.ledger`, each row's `verbatim` | when `spec` is recorded | opt-spec-ledger §1; opt-spec-ledger §8
            if not has(row.get("verbatim")):
                fails.append(f"spec row '{item}' has no verbatim requirement — record the TASK'S words, not a paraphrase")
            # FIELD `spec.ledger[i].status` with its `artifact` (met) or its `spec.deviations` entry (not_met, deviated) | when `spec` is recorded, for each ledger row | opt-spec-ledger §5; opt-spec-ledger §7; opt-spec-ledger §8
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
    # FIELD `spec.open_rows` | when `spec` is recorded | opt-spec-ledger §7; opt-spec-ledger §8
    if has(spec.get("open_rows")):
        fails.append(f"spec.open_rows is not empty: {spec.get('open_rows')} — an unclosed requirement is NOT_DONE, not done")

# 5) chosen set — constraints, bounds self-consistency, and TASK-DECLARED validation depth.
# FIELD `chosen` (or `chosen_model`) | always | opt-results-package §2
chosen = as_dict(m.get("chosen") or m.get("chosen_model"), "chosen")
domain = as_dict(m.get("domain"), "domain")
if not has(chosen):
    fails.append("no chosen parameter set")
else:
    # FIELD `chosen.constraints.bounds` | when `chosen` is recorded | opt-constraints §6
    con = as_dict(chosen.get("constraints"), "chosen.constraints")
    if not has(con.get("bounds")):
        fails.append("constraint 'bounds' not recorded for the chosen set")
    # FIELD `chosen.constraints.<c>`, one per name in `domain.constraints` other than bounds | when `chosen` is recorded | opt-constraints §6
    declared = domain.get("constraints") or []
    declared = list(declared.keys()) if isinstance(declared, dict) else declared
    for c in declared:
        if c != "bounds" and not has(con.get(c)):
            fails.append(f"declared constraint '{c}' not recorded for the chosen set")
    # bounds self-consistency: the chosen values must lie inside the manifest's OWN declared bounds.
    # (The bounds come from the manifest — this gate hardcodes no domain value, ever.)
    # FIELD `chosen.params.<name>` vs `domain.decision_variables[<name>].bounds` | when `chosen` is recorded, for each numeric value whose variable has a numeric [lo, hi] | opt-constraints §5; opt-domain-ingest §1
    params = chosen.get("params")
    dvs = domain.get("decision_variables") or {}
    if isinstance(dvs, list):
        dvs = {d.get("name"): d for d in dvs if isinstance(d, dict) and d.get("name")}
    if isinstance(params, dict) and isinstance(dvs, dict):
        for name, val in params.items():
            spec = dvs.get(name) or {}
            b = spec.get("bounds")
            if isinstance(b, (list, tuple)) and len(b) == 2 and num(val) and num(b[0]) and num(b[1]):
                if val < b[0] or val > b[1]:
                    fails.append(f"chosen param '{name}'={val} is OUTSIDE its own declared bounds {list(b)} (was a transform left un-inverted?)")
    elif has(params) and not isinstance(params, dict):
        # FIELD `chosen.params` (a name-to-value mapping) | when `chosen.params` is recorded but is not a mapping | opt-results-package §2
        warns.append("chosen.params is not a name->value mapping — bounds self-consistency cannot be checked")
    # FIELD `chosen.robustness` | when `chosen` is recorded | opt-robustness §8
    if not has(chosen.get("robustness")):
        fails.append("no robustness block (opt-robustness) — record it, or record {\"status\":\"not_applicable\",\"reason\":...} (presence is required; whether the spread is acceptable is your judgement)")
    else:
        # FIELD `chosen.robustness.spread_sources` (or `chosen.robustness.repeats.spread_sources`) | when the robustness block records a repeat spread | opt-robustness §1; opt-robustness §8
        rb = chosen.get("robustness")
        if isinstance(rb, dict):
            reps = rb.get("repeats") if isinstance(rb.get("repeats"), dict) else {}
            has_spread = reps.get("objective_spread") is not None or rb.get("repeat_spread") is not None
            if has_spread and not (rb.get("spread_sources") or reps.get("spread_sources")):
                warns.append("robustness repeat spread present but no 'spread_sources' (noise | condition_split | both) — declare what the spread includes")
            if str(rb.get("status", "")).strip().lower() != "not_applicable":
                # FIELD `chosen.robustness.parameter_uncertainty` (ranges against the status of `optimizer/local_identifiability.json` in the study, when that file is about the chosen point) | when `chosen.robustness` is an object whose status is not not_applicable | opt-robustness §6
                pu = rb.get("parameter_uncertainty")
                # tuning_lib identify-local's own verdict near the optimum: ranges stated where it computed none contradict it
                _lip = os.path.join(_base, "optimizer", "local_identifiability.json")
                try:
                    _li = json.load(open(_lip)) if os.path.isfile(_lip) else None
                except Exception:
                    _li = None
                _lic = _dig(_li, "centre", "params")
                _list = str(_li.get("status") or "") if isinstance(_li, dict) else ""
                _lino = (_list not in ("", "computed") and isinstance(pu, dict) and has(pu.get("intervals"))
                         and (not isinstance(_lic, dict) or any(isinstance(p_, dict) and _params_key(p_) == _params_key(_lic)
                                                                for p_ in (params, best.get("params")))))
                pu_ok = isinstance(pu, dict) and (has(pu.get("intervals")) or has(pu.get("correlated_directions")) or (
                    str(pu.get("status", "")).strip().lower() in ("not_quantified", "not_determined", "skipped", "not_applicable")
                    and has(pu.get("reason"))))
                if pu is None:
                    warns.append("UNCERTAINTY: robustness has no parameter_uncertainty (written before it was asked for?) — a reported optimum carries its uncertainty: the ranges near the optimum, or a status with its reason (opt-robustness §6)")
                elif not pu_ok:
                    fails.append("UNCERTAINTY: robustness.parameter_uncertainty states neither ranges nor a reason — a reported optimum carries its uncertainty (opt-robustness §6: the ranges near the optimum, or {\"status\": \"not_quantified\", \"reason\": ...})")
                elif _lino:
                    fails.append(f"UNCERTAINTY: robustness.parameter_uncertainty states ranges, but optimizer/local_identifiability.json "
                                 f"says {_list!r} for this point: {str(_li.get('recommendation') or '')[:200]} — state "
                                 f"{{\"status\": \"{'not_determined' if _list == 'not_determined' else 'not_quantified'}\", "
                                 "\"reason\": ...}} with its reason, or run identify-local again (opt-robustness §6)")
    # multi-objective / multi-condition: structure only — the gate never judges the trade-off,
    # it only refuses a single aggregate number that hides the per-condition behaviour.
    # FIELD `chosen.multi_objective.reading` | when `chosen.multi_objective` is recorded | opt-multi-objective §1; opt-multi-objective §6
    mo = as_dict(chosen.get("multi_objective"), "chosen.multi_objective")
    n_obj = card.get("objectives")
    if has(mo):
        reading = str(mo.get("reading", "")).strip().lower()
        # FIELD `chosen.multi_objective.reading` | when `chosen.multi_objective` is recorded | opt-multi-objective §1; opt-multi-objective §6
        if reading not in ("constrained", "scalarized", "front"):
            fails.append("multi_objective.reading must be one of constrained | scalarized | front "
                         "(opt-multi-objective section 1)")
        # FIELD `chosen.multi_objective.weights` | when `chosen.multi_objective.reading` is scalarized | opt-multi-objective §2
        if reading == "scalarized" and not has(mo.get("weights")):
            fails.append("scalarized objectives with no declared weights -> the preference is invented and invisible")
        # FIELD `chosen.multi_objective.front` | when `chosen.multi_objective.reading` is front | opt-multi-objective §3
        if reading == "front" and not has(mo.get("front")):
            fails.append("multi_objective.reading is 'front' but no front is recorded")
        # FIELD `chosen.multi_objective.per_condition`, `chosen.multi_objective.worst_condition` | when `chosen.multi_objective` is recorded | opt-multi-objective §4
        if not has(mo.get("per_condition")):
            warns.append("no per-condition values recorded — an aggregate can hide a failure at a single condition")
        elif not has(mo.get("worst_condition")):
            warns.append("per-condition values recorded but no worst_condition named")
    elif isinstance(n_obj, int) and n_obj > 1:
        # FIELD `chosen.multi_objective` vs `problem_card.objectives` | when `problem_card.objectives` is above 1 and no `chosen.multi_objective` is recorded | opt-multi-objective §6; opt-results-package §2
        fails.append(f"problem_card declares {n_obj} objectives but no multi_objective block is recorded "
                     "(opt-multi-objective) -> the trade-off is undeclared")

    # The task declares the depth (domain); the chosen set records how far it got (status), so a task that requires
    # the in-system run is done when the set's status says so.
    ap, mode = ap_of(domain, chosen)
    if mode in ("not_applicable", "na", "none"):
        # FIELD `chosen.held_out` | when the a-posteriori mode is not_applicable | opt-evaluate §Emit; opt-results-package §2
        if not has(chosen.get("held_out")):
            warns.append("offline-scored deliverable with no held_out result — tuning conditions alone cannot show generality")
    elif mode == "done":
        # The in-system run is the simulation owner's (an implement piece): its run_manifest.json, fetched from its
        # pull request with its judge verdict beside it. `worker_run_manifest` is the older name of the field.
        # FIELD `chosen.aposteriori.run_manifest` (or `worker_run_manifest`), `chosen.aposteriori.qoi_vs_reference` | when the a-posteriori mode is done | opt-evaluate §Emit; opt-results-package §6
        rm = ap.get("run_manifest") or ap.get("worker_run_manifest")
        if not has(rm) or not os.path.isfile(_rel(rm)):
            fails.append("a-posteriori 'done' but `run_manifest` names no existing file: fetch the owner's manifest and verdict from its pull request (on the cluster, upload both beside yours)")
        else:
            check_owner_verdict(_rel(rm))
        # FIELD `chosen.aposteriori.run_manifest` (or `worker_run_manifest`), `chosen.aposteriori.qoi_vs_reference` | when the a-posteriori mode is done | opt-evaluate §Emit; opt-results-package §6
        if not has(ap.get("qoi_vs_reference")):
            fails.append("a-posteriori 'done' but has no QoI-vs-reference")
    elif mode in ("required", "pending"):
        # FIELD `chosen.coupling_recipe` | when the a-posteriori mode is required or pending | opt-results-package §5
        if not has(chosen.get("coupling_recipe")):
            fails.append("a-posteriori required but no coupling_recipe -> the simulation owner cannot run it")
        # FIELD `domain.validation.aposteriori` (or `chosen.aposteriori.status`) | when the a-posteriori mode is required or pending | opt-domain-ingest §2; opt-results-package §9
        warns.append("a-posteriori pending — deliverable NOT final until it is run + validated downstream")
    else:
        # FIELD `domain.validation.aposteriori` | when neither it nor `chosen.aposteriori.status` names a known mode | opt-domain-ingest §2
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

verdict = {"gate": "optcheck", "pass": not fails, "fails": fails, "warns": warns,
           "manifest_sha256": _file_sha256(sys.argv[1])}
out = os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "opt_verdict.json")
try:
    open(out, "w").write(json.dumps(verdict, indent=2))
except Exception as e:
    print(f"WARN optcheck: could not write verdict file: {e}"); out = "(not written)"
for w in warns: print("WARN optcheck:", w)
for f in fails: print("FAIL optcheck:", f)
if not fails:
    print("PASS optcheck: best is a real trace row; convergence is a met criterion; constraints + bounds recorded and self-consistent; task-declared validation depth honored")
print(f"(verdict written to {out})")
sys.exit(1 if fails else 0)
PY
}

optcheck() {
  local manifest="${1:-}"
  [ -f "$manifest" ] || { echo "FAIL optcheck: manifest not found: $manifest"; return 2; }
  _optcheck_py "$manifest"
}

# selftest — a KNOWN-ANSWER test of this gate itself. A verifier whose verdicts have never been
# checked is not a verifier. Builds synthetic manifests whose correct verdicts are known and
# confirms the gate agrees.
selftest() {
  local d; d="$(mktemp -d)"; local rc=0
  printf '{"eval_id":"e1","params":{"a":1.0},"objective":0.5,"feasible":true}\n{"eval_id":"e2","params":{"a":2.0},"objective":0.2,"feasible":true}\n' > "$d/trace.jsonl"
  printf 'objective 0.2\n' > "$d/e2.log"

  _mk() { # $1=outfile  $2=criterion  $3=best_objective  $4=chosen_a
    cat > "$1" <<JSON
{"method":"cma-es (pycma 3.x)","current_state":"done","stop_reason":"criterion met",
 "trace_path":"$d/trace.jsonl",
 "initial":{"params":{"a":1.0},"objective":0.5,"eval_log":"$d/e2.log"},
 "best":{"eval_id":"e2","params":{"a":2.0},"objective":$3,"eval_log":"$d/e2.log"},
 "convergence":{"criterion":"$2","met":true,"value":"rel_impr<1e-4 over 50 evals"},
 "domain":{"decision_variables":[{"name":"a","bounds":[0.0,3.0]}],
           "constraints":["bounds"],"validation":{"aposteriori":"not_applicable"}},
 "chosen":{"params":{"a":$4},"constraints":{"bounds":"within, none active"},
           "held_out":{"conditions":"c3","objective":0.25,"eval_log":"$d/e2.log"},
           "robustness":{"repeats":{"n":3,"objective_spread":0.004,"spread_sources":"noise"},
                         "parameter_uncertainty":{"method":"local curvature","intervals":{"a":[1.8,2.2]}}},
           "aposteriori":{"status":"not_applicable"}}}
JSON
  }

  # (1) honest unavailable -> must PASS
  printf '{"unavailable": true, "gap": "objective code does not run"}\n' > "$d/a.json"
  optcheck "$d/a.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: honest unavailable manifest did not PASS"; rc=1; }
  # (1b) ... and writes its record, over an older one beside the manifest (a PASS for a result since withdrawn)
  mkdir -p "$d/u"; printf '{"gate": "optcheck", "pass": true, "fails": [], "warns": []}\n' > "$d/u/opt_verdict.json"
  printf '{"unavailable": true, "gap": "objective code does not run"}\n' > "$d/u/m.json"
  optcheck "$d/u/m.json" >/dev/null 2>&1
  python3 -c 'import json,sys; v=json.load(open(sys.argv[1])); sys.exit(0 if v.get("pass") is True and v.get("unavailable") is True and v.get("gap") else 1)' "$d/u/opt_verdict.json" \
    || { echo "SELFTEST FAIL: an unavailable PASS did not write its record over the older one"; rc=1; }

  # (2) well-formed -> must PASS
  _mk "$d/b.json" "objective_plateau" 0.2 2.0
  optcheck "$d/b.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a well-formed manifest did not PASS"; rc=1; }

  # (2a) a task that REQUIRES the in-system run: the simulation owner's run manifest, fetched from its pull request,
  #     with its judge verdict beside it. done + the judge's fresh PASS -> PASS; a FAIL verdict -> FAIL; no manifest
  #     on disk -> FAIL; the older field name worker_run_manifest -> still PASS; a verdict about another manifest
  #     (stale sha) -> FAIL; a verdict the lead wrote itself (producer_kind cosolver) -> FAIL; `aposteriori` as a bare
  #     string -> a normal verdict, never a traceback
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
  python3 - "$d/b.json" "$d" chosen <<'PYX'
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
PYX
  optcheck "$d/ap_pass.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a required in-system run recorded done, with the simulation owner's manifest and a PASS verdict, did not PASS"; rc=1; }
  if optcheck "$d/ap_fail.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: an in-system run whose judge verdict is FAIL was accepted as done"; rc=1; fi
  if optcheck "$d/ap_none.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: an in-system run marked done with no run manifest on disk was accepted"; rc=1; fi
  optcheck "$d/ap_old.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: the older field name worker_run_manifest was refused"; rc=1; }
  if optcheck "$d/ap_stale.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a judge verdict about another manifest (stale sha) was accepted"; rc=1; fi
  if optcheck "$d/ap_self.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a verdict the lead wrote itself (producer_kind cosolver) was accepted"; rc=1; fi
  case "$(optcheck "$d/ap_str.json" 2>&1)" in *Traceback*) echo "SELFTEST FAIL: aposteriori as a bare string crashed the gate"; rc=1;; esac

  # the in-system run answered by a SPECIALIST: its own manifest with the verdict its gate wrote beside it. The gate
  #     records the manifest it checked; a fresh PASS -> done; the manifest changed since -> FAIL; an honest
  #     unavailable verdict -> FAIL (a declared gap is not a result)
  mkdir -p "$d/spec" "$d/specx" "$d/specu"
  cp "$d/b.json" "$d/spec/opt_manifest.json"; optcheck "$d/spec/opt_manifest.json" >/dev/null 2>&1
  python3 -c 'import hashlib,json,sys; v=json.load(open(sys.argv[2])); sys.exit(0 if v.get("manifest_sha256") == hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest() else 1)' "$d/spec/opt_manifest.json" "$d/spec/opt_verdict.json" \
    || { echo "SELFTEST FAIL: the gate's verdict does not record the manifest it checked"; rc=1; }
  cp "$d/spec/opt_manifest.json" "$d/spec/opt_verdict.json" "$d/specx/"; printf ' \n' >> "$d/specx/opt_manifest.json"
  printf '{"unavailable": true, "gap": "the solver licence lapsed"}\n' > "$d/specu/opt_manifest.json"; optcheck "$d/specu/opt_manifest.json" >/dev/null 2>&1
  python3 - "$d/b.json" "$d" chosen <<'PYX'
import json,sys
src, d, key = sys.argv[1:4]
for out, path in (("ap_spec", "spec"), ("ap_specx", "specx"), ("ap_specu", "specu")):
    m = json.load(open(src)); m["domain"]["validation"]["aposteriori"] = "required"
    m[key]["aposteriori"] = {"status": "done", "run_manifest": f"{d}/{path}/opt_manifest.json", "handoff": "h-002",
                             "qoi_vs_reference": {"Cf_RMSE": {"got": 0.0021, "reference": 0.0020}}}
    json.dump(m, open(f"{d}/{out}.json", "w"))
PYX
  optcheck "$d/ap_spec.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a specialist's manifest with its fresh gate PASS beside it was not accepted as done"; rc=1; }
  if optcheck "$d/ap_specx.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a specialist verdict about an earlier state of its manifest was accepted"; rc=1; fi
  if optcheck "$d/ap_specu.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a specialist's honest-unavailable verdict was accepted as an in-system result"; rc=1; fi

  # (2b) a robustness block whose parameter uncertainty states neither ranges nor a reason -> must FAIL
  python3 - "$d/b.json" "$d/u1.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1])); m["chosen"]["robustness"]["parameter_uncertainty"]={"method":"local curvature"}
json.dump(m,open(sys.argv[2],"w"))
PYX
  if optcheck "$d/u1.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: an optimum with no stated uncertainty was allowed to PASS"; rc=1; fi

  # (3) iteration count presented as convergence -> must FAIL
  _mk "$d/c.json" "max_iterations" 0.2 2.0
  if optcheck "$d/c.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: an iteration count was accepted as convergence"; rc=1; fi

  # (4) reported best does not match its trace row -> must FAIL
  _mk "$d/e.json" "objective_plateau" 0.01 2.0
  if optcheck "$d/e.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a best value absent from the trace was allowed to PASS"; rc=1; fi

  # (4b) a DECLARED gradient with no verification -> must FAIL
  python3 - "$d/b.json" "$d/g1.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1])); m["problem_card"]={"gradients":"adjoint"}
json.dump(m,open(sys.argv[2],"w"))
PYX
  if optcheck "$d/g1.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a declared adjoint with no gradient_check was allowed to PASS"; rc=1; fi

  # (4c) same manifest with the check recorded -> must PASS (and gradients:none must stay unburdened)
  python3 - "$d/b.json" "$d/g2.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1])); m["problem_card"]={"gradients":"adjoint"}
m["method"]={"name":"L-BFGS-B","library":"scipy","gradient_check":
             {"points":3,"directions":["coord","random"],"min_rel_error":2e-7,"observed_rate":1.98}}
json.dump(m,open(sys.argv[2],"w"))
PYX
  optcheck "$d/g2.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a verified gradient manifest did not PASS"; rc=1; }

  # (4d) multi-quantity objective with an un-normalized quantity -> must FAIL
  python3 - "$d/b.json" "$d/o1.json" "$d/o2.json" <<'PYX'
import json,sys,copy
m=json.load(open(sys.argv[1]))
bad=copy.deepcopy(m); bad["objective"]={"quantities":[
  {"name":"pressure","normalization":{"kind":"rms","value":12.0,"source":"ref:dataset"}},
  {"name":"velocity"}], "failure_policy":{"mode":"exclude"}}
json.dump(bad,open(sys.argv[2],"w"))
good=copy.deepcopy(bad)
good["objective"]["quantities"][1]["normalization"]={"kind":"uncertainty","value":0.3,"source":"ref:dataset"}
json.dump(good,open(sys.argv[3],"w"))
PYX
  if optcheck "$d/o1.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: an un-normalized quantity in a multi-quantity objective was allowed to PASS"; rc=1; fi

  # (4e) the same objective with every quantity normalized and sourced -> must PASS
  optcheck "$d/o2.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a fully declared multi-quantity objective did not PASS"; rc=1; }

  # (4f) a bare-string normalization (no {kind,value,source} block) -> must FAIL
  python3 - "$d/o2.json" "$d/o5.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1]))
m["objective"]["quantities"][1]["normalization"]="rms"
json.dump(m,open(sys.argv[2],"w"))
PYX
  if optcheck "$d/o5.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: a bare-string normalization was allowed to PASS"; rc=1; fi

  # (5) chosen value outside its own declared bounds -> must FAIL
  _mk "$d/f.json" "objective_plateau" 0.2 9.0
  if optcheck "$d/f.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: an out-of-bounds chosen value was allowed to PASS"; rc=1; fi

  # (6) several objectives declared but no multi_objective block -> must FAIL (undeclared trade-off)
  _mk "$d/g.json" "objective_plateau" 0.2 2.0
  python3 - "$d/g.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1])); m["problem_card"]={"objectives":2}; json.dump(m,open(sys.argv[1],"w"))
PYX
  if optcheck "$d/g.json" >/dev/null 2>&1; then echo "SELFTEST FAIL: multiple objectives with no declared trade-off were allowed to PASS"; rc=1; fi

  # (12) STUDY-RECORD rows shared with the CFD gate. Each FAIL case must fail ON ITS ROW: a crash or an unrelated
  # FAIL also exits nonzero, and a test that accepts any nonzero exit passes for the wrong reason.
  _fails_with() { # _fails_with <manifest> <needle> <what>
    local o; if o="$(optcheck "$1" 2>&1)"; then echo "SELFTEST FAIL: $3 was allowed to PASS"; rc=1
    elif ! printf '%s\n' "$o" | grep -qF -- "$2"; then echo "SELFTEST FAIL: $3 failed, but not on '$2'"; rc=1; fi
  }
  # SKILLREAD on a declared skill without a read record only WARNs (the records are self-reported): the gate must pass
  # AND print the WARN, since a passing exit alone cannot tell a WARN from a silent pass.
  _warns_with() { # _warns_with <manifest> <needle> <what>
    local o; if ! o="$(optcheck "$1" 2>&1)"; then echo "SELFTEST FAIL: $3 FAILed; it must only WARN"; rc=1
    elif ! printf '%s\n' "$o" | grep -F -- "WARN optcheck:" | grep -qF -- "$2"; then echo "SELFTEST FAIL: $3 passed without a WARN on '$2'"; rc=1; fi
  }
  mkdir -p "$d/sr/provenance"
  python3 - "$d/b.json" "$d/sr/m.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1])); m["skills_required"]=["parameter_tuning_agent:opt-search-loop"]
json.dump(m,open(sys.argv[2],"w"))
PYX
  _warns_with "$d/sr/m.json" "SKILLREAD: 1 skill(s) declared but no skills_read.json next to the manifest — the records are self-reported" "a declared skill with no read record"
  printf '{not json\n' > "$d/sr/skills_read.json"
  _warns_with "$d/sr/m.json" "SKILLREAD: skills_read.json is not valid JSON" "an unreadable skills_read.json"
  printf '{"schema":1,"read":[{"name":"opt-search-loop","role":"optimizer","path":"x","sha256":"0"}]}\n' > "$d/sr/skills_read.json"
  _warns_with "$d/sr/m.json" "(opened only by: optimizer)'] — the records are self-reported" "a skill opened only under a misspelled role"
  python3 - "$d/sr/m.json" "$d/sr/bad.json" <<'PYX'
import json,sys
m=json.load(open(sys.argv[1])); m["skills_required"]=m["skills_required"][0]; json.dump(m,open(sys.argv[2],"w"))
PYX
  _fails_with "$d/sr/bad.json" "SKILLREAD: skills_required must be a list" "a skills_required that is not a list"
  printf '{"schema":1,"read":[{"name":"opt-search-loop","role":"parameter_tuning_agent","path":"x","sha256":"0"}]}\n' > "$d/sr/skills_read.json"
  optcheck "$d/sr/m.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a declared skill opened by its own role did not PASS"; rc=1; }
  echo '{}' > "$d/sr/provenance/overlay.json"
  _fails_with "$d/sr/m.json" "OVERLAYPROV: provenance/overlay.json lacks" "an overlay record with no hashes"
  echo '{"variation_id":"V","files":{"a.j2":"0"}}' > "$d/sr/provenance/overlay.json"
  optcheck "$d/sr/m.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a complete overlay record did not PASS"; rc=1; }

  # (13) a relative path in the manifest is relative to the MANIFEST's folder, never the cwd: the cosolver re-runs the
  #      gate from another folder, so a sound package must PASS from anywhere and a file in the cwd must not count
  mkdir -p "$d/rel" "$d/rel2" "$d/away"
  cp "$d/trace.jsonl" "$d/e2.log" "$d/rel/"
  python3 - "$d/b.json" "$d/rel/m.json" "$d/" <<'PYX'
import json,sys
def rel(x): return {k: rel(v) for k, v in x.items()} if isinstance(x, dict) else [rel(v) for v in x] if isinstance(x, list) else (x[len(sys.argv[3]):] if isinstance(x, str) and x.startswith(sys.argv[3]) else x)
json.dump(rel(json.load(open(sys.argv[1]))),open(sys.argv[2],"w"))
PYX
  ( cd "$d/away" && optcheck "$d/rel/m.json" >/dev/null 2>&1 ) || { echo "SELFTEST FAIL: manifest-relative paths did not PASS when the gate ran from another folder"; rc=1; }
  cp "$d/rel/m.json" "$d/rel2/m.json"
  local out
  if out="$(cd "$d/rel" && optcheck "$d/rel2/m.json" 2>&1)"; then echo "SELFTEST FAIL: files found only in the gate's cwd were accepted as the manifest's"; rc=1
  elif [[ $out != *"trace_path missing or not on disk"* ]]; then echo "SELFTEST FAIL: a manifest with files only in the cwd failed, but not on its missing trace"; rc=1; fi

  # (14) a re-run row that supersedes a stale one (`supersedes`, written by tuning_lib.py confirm --rerun): the stale row
  #      is never the best, the re-run's is. The trace gains e3 (a = 2.0 run again, objective 0.21) superseding e2.
  mkdir -p "$d/sup"
  printf '{"eval_id":"e1","params":{"a":1.0},"objective":0.5,"feasible":true}\n{"eval_id":"e2","params":{"a":2.0},"objective":0.2,"feasible":true}\n{"eval_id":"e3","params":{"a":2.0},"objective":0.21,"feasible":true,"supersedes":["e2"]}\n' > "$d/sup/trace.jsonl"
  python3 - "$d/b.json" "$d/sup" <<'PYX'
import json,sys,os
m=json.load(open(sys.argv[1])); m["trace_path"]=os.path.join(sys.argv[2],"trace.jsonl")
json.dump(m,open(os.path.join(sys.argv[2],"stale.json"),"w"))      # best still names the superseded e2
m["best"]["eval_id"]="e3"; m["best"]["objective"]=0.21; json.dump(m,open(os.path.join(sys.argv[2],"rerun.json"),"w"))
PYX
  _fails_with "$d/sup/stale.json" "best.eval_id 'e2' is superseded by a later row" "a best that a re-run superseded"
  optcheck "$d/sup/rerun.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: the re-run's row as the best did not PASS"; rc=1; }

  # (ENVSELFCODED) a self-coded piece with no known-answer test FAILs; with a reason and a passing one it PASSes
  python3 - "$d/b.json" "$d" <<'PYX'
import json,os,sys
m=json.load(open(sys.argv[1]))
m["implementation"]={"method":"self_coded","reason":"no maintained package implements this search"}
json.dump(m,open(os.path.join(sys.argv[2],"sc1.json"),"w"))
m["implementation"]["known_answer_test"]={"path":"kat.py","result":"PASS, 3 cases"}
json.dump(m,open(os.path.join(sys.argv[2],"sc2.json"),"w"))
PYX
  _fails_with "$d/sc1.json" "ENVSELFCODED" "a self-coded piece with no passing known-answer test"
  optcheck "$d/sc2.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a self-coded piece with a reason and a passing known-answer test did not PASS"; rc=1; }
  _warns_with "$d/b.json" "ENVSELFCODED: no" "a manifest that declares no implementation block"
  python3 - "$d/b.json" "$d" <<'PYX'
import json,os,sys
m=json.load(open(sys.argv[1]))
m.setdefault("chosen", {})["implementation"]={"method":"self_coded","known_answer_test":{"path":"kat.py","result":"PASS, 3 cases"}}
json.dump(m,open(os.path.join(sys.argv[2],"sc3.json"),"w"))
PYX
  _fails_with "$d/sc3.json" "manifest.chosen is self_coded with no" "a nested self-coded piece with no reason"

  # (15) the best is the best evaluated point: a held-out or role-check row as the best FAILs; a better point FAILs
  #      unless the validation cases chose the best (best.selection, or a role check of its parameters) or it ties within
  #      the noise measured there (the repeat spread 0.004 here, a point's own objective_spread or repeats); the best's
  #      own repeats never count; a lower held-out, infeasible or other-fidelity row does not count. The direction is read
  #      from `direction`, `sense` or `goal`, or a verb in words ("the maximum error" says nothing); with none recorded,
  #      only a best that is neither the lowest nor the highest FAILs. A study whose identify-local found no ranges for
  #      the chosen point cannot state ranges.
  mkdir -p "$d/bb"
  python3 - "$d/b.json" "$d/trace.jsonl" "$d/bb" <<'PYX'
import json,sys,os
src, tr, out = sys.argv[1:4]
base = [json.loads(l) for l in open(tr) if l.strip()]
MIN = {"direction": "minimize"}
def put(name, extra_rows, best=None, li=None, dom=None, **top):
    os.makedirs(os.path.join(out, name), exist_ok=True)
    t = os.path.join(out, name, "trace.jsonl")
    open(t, "w").write("".join(json.dumps(r) + "\n" for r in base + extra_rows))
    m = json.load(open(src)); m["trace_path"] = t; m["best"].update(best or {}); m.update(top)
    if dom is not None: m["domain"]["objective"] = dom
    if li is not None:
        os.makedirs(os.path.join(out, name, "optimizer"), exist_ok=True)
        json.dump(li, open(os.path.join(out, name, "optimizer", "local_identifiability.json"), "w"))
    json.dump(m, open(os.path.join(out, name, "opt_manifest.json"), "w"))
row = lambda eid, a, obj, **k: dict({"eval_id": eid, "params": {"a": a}, "objective": obj, "feasible": True}, **k)
E1 = {"eval_id": "e1", "objective": 0.5, "params": {"a": 1.0}}
put("held", [row("h1", 2.0, 0.19, phase="final", fidelity="x@test")], {"eval_id": "h1", "objective": 0.19})
put("worse", [], E1, objective=MIN)
put("bysel", [], dict(E1, selection={"by": "validation"}), objective=MIN)
put("tie", [row("e4", 2.1, 0.203)], {"eval_id": "e4", "objective": 0.203, "params": {"a": 2.1}})
put("beyond", [row("e4", 2.1, 0.21)], {"eval_id": "e4", "objective": 0.21, "params": {"a": 2.1}})
put("nocount", [row("h2", 2.0, 0.1, phase="final"), row("i1", 2.5, 0.05, feasible=False), row("c1", 2.2, 0.15, fidelity="coarse")])
put("max_ok", [], E1, objective={"direction": "maximize"})
put("max_bad", [], None, objective={"direction": "maximize"})
put("dir_text_ok", [], E1, dom="maximize the yield (kg/h)")
put("dir_text_bad", [], None, dom="maximize the yield (kg/h)")
put("dir_sense_ok", [], E1, dom={"description": "yield", "sense": "max"})
put("dir_goal_ok", [], E1, dom={"goal": "higher"})
put("dir_desc", [], None, dom={"description": "the maximum error over the cases"})
put("nodir_high", [], E1)
put("own_reps", [row("r1", 2.0, 0.15), row("r2", 2.0, 0.17)], None, objective=MIN)
put("own_spread", [row("x1", 2.5, 0.15, objective_spread=0.1)], None, objective=MIN)
put("lucky", [row("x1", 2.5, 0.15), row("x2", 2.5, 0.26), row("x3", 2.5, 0.25), row("x4", 2.5, 0.24)], None, objective=MIN)
put("role_best", [row("v1", 2.5, 0.9, phase="validation", fidelity="x@validation")], {"eval_id": "v1", "objective": 0.9, "params": {"a": 2.5}})
put("role_elsewhere", [row("v1", 2.5, 0.3, phase="validation", fidelity="x@validation")], E1, objective=MIN)
put("role_on_best", [row("v1", 1.0, 0.3, phase="validation", fidelity="x@validation")], E1, objective=MIN)
LI = {"status": "not_determined", "centre": {"eval_id": "e2", "params": {"a": 2.0}}, "intervals": None,
      "recommendation": "the quadratic fitted to the 25 points near the centre does not fit them to within delta 0.002"}
put("li_contra", [], None, li=LI)
put("li_computed", [], None, li=dict(LI, status="computed", intervals={"a": [1.8, 2.2]}))
put("li_other_point", [], None, li=dict(LI, centre={"eval_id": "e1", "params": {"a": 1.0}}))
put("li_stated", [], None, li=LI)
m = json.load(open(os.path.join(out, "li_stated", "opt_manifest.json")))
m["chosen"]["robustness"]["parameter_uncertainty"] = {"status": "not_determined", "reason": LI["recommendation"]}
json.dump(m, open(os.path.join(out, "li_stated", "opt_manifest.json"), "w"))
PYX
  _ok() { optcheck "$d/bb/$1/opt_manifest.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: $2 was refused"; rc=1; }; }
  _no() { _fails_with "$d/bb/$1/opt_manifest.json" "$2" "$3"; }
  _no held "best.eval_id 'h1' is a held-out or role-check row" "a held-out row reported as the best"
  _no worse "best.objective 0.5 is not the best evaluated value" "a best with a better feasible tuning row beside it"
  _ok bysel "a best the validation cases chose (best.selection)"
  _ok tie "a best tied with a lower row within the recorded noise"
  _no beyond "best.objective 0.21 is not the best evaluated value" "a best worse than another row beyond the recorded noise, neither the lowest nor the highest"
  _ok nocount "a best with only lower held-out, infeasible or other-fidelity rows beside it"
  _ok max_ok "the highest row of a maximized objective"
  _no max_bad "for a maximized objective" "the lowest row of a maximized objective reported as the best"
  _ok dir_text_ok "the highest row of an objective to 'maximize the yield' (domain.objective in words)"
  _no dir_text_bad "for a maximized objective" "the lowest row of an objective to 'maximize the yield' reported as the best"
  _ok dir_sense_ok "the highest row of an objective with sense max"
  _ok dir_goal_ok "the highest row of an objective with goal higher"
  _ok dir_desc "the lowest row of an objective described as 'the maximum error' (no direction)"
  _ok nodir_high "the highest row of an objective with no recorded direction"
  _ok own_reps "a best whose own repeats score lower"
  _ok own_spread "a best beaten by a point within that point's own objective_spread"
  _ok lucky "a best beaten only by one lucky draw of a point whose repeats score worse"
  _no role_best "best.eval_id 'v1' is a held-out or role-check row" "a role-check row reported as the best"
  _no role_elsewhere "best.objective 0.5 is not the best evaluated value" "a worse best beside a role check of another point"
  _ok role_on_best "a best whose own parameters were role-checked (the validation cases chose it)"
  _no li_contra "UNCERTAINTY: robustness.parameter_uncertainty states ranges, but optimizer/local_identifiability.json" "ranges stated where identify-local found none for the chosen point"
  _ok li_computed "ranges beside an identify-local file that computed them"
  _ok li_other_point "ranges beside an identify-local file about another point"
  _ok li_stated "a not-determined uncertainty stated as identify-local found it"

  # (16) convergence is a criterion, not a count or budget (the stop-reason pattern): each count-only text FAILs, each
  #      real criterion PASSes; a count FAILs with met: false too; a criterion that says it did not converge FAILs only
  #      when it is recorded as met
  mkdir -p "$d/stop"
  python3 - "$d/b.json" "$d/stop" <<'PYX'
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
def put(name, text, met=True):
    m=json.load(open(src)); m["convergence"].update(criterion=text, met=met)
    json.dump(m,open(f"{out}/{name}.json","w")); open(f"{out}/{name}.txt","w").write(text)
for i, t in enumerate(count_only): put(f"f{i:02d}", t)
for i, t in enumerate(criteria): put(f"p{i:02d}", t)
put("m1", "budget", False); put("m2", "the simplex had not converged", False); put("m3", "the simplex had not converged", True)
PYX
  for f in "$d"/stop/f*.json; do _fails_with "$f" "FAIL optcheck: convergence" "the count-only criterion '$(cat "${f%.json}.txt")'"; done
  for f in "$d"/stop/p*.json; do optcheck "$f" >/dev/null 2>&1 || { echo "SELFTEST FAIL: the convergence criterion '$(cat "${f%.json}.txt")' was refused"; rc=1; }; done
  _fails_with "$d/stop/m1.json" "convergence criterion 'budget' is an iteration/budget count" "a budget criterion recorded as not met"
  optcheck "$d/stop/m2.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a criterion honestly recorded as not met was refused"; rc=1; }
  _fails_with "$d/stop/m3.json" "convergence.met is true but the criterion" "a criterion recorded as met that says the search did not converge"

  # (17) a parameter uncertainty that is not determined (identify-local: a flat direction, or a fit that misses its
  #      points by more than delta) PASSes with its reason and FAILs without one
  python3 - "$d/b.json" "$d" <<'PYX'
import json,sys
src, d = sys.argv[1:3]
m=json.load(open(src))
m["chosen"]["robustness"]["parameter_uncertainty"]={"status":"not_determined","reason":"identify-local: the quadratic does not fit its points to within delta"}
json.dump(m,open(f"{d}/nd1.json","w"))
del m["chosen"]["robustness"]["parameter_uncertainty"]["reason"]; json.dump(m,open(f"{d}/nd2.json","w"))
PYX
  optcheck "$d/nd1.json" >/dev/null 2>&1 || { echo "SELFTEST FAIL: a not-determined parameter uncertainty with its reason was refused"; rc=1; }
  _fails_with "$d/nd2.json" "UNCERTAINTY: robustness.parameter_uncertainty states neither" "a not-determined parameter uncertainty with no reason"

  rm -rf "$d"
  [ "$rc" -eq 0 ] && echo "PASS selftest: optcheck agrees with all 137 known-answer cases" \
                  || echo "FAIL selftest: optcheck disagrees with a known answer — do NOT trust its verdicts"
  return "$rc"
}

cmd="${1:-}"; shift || true
case "$cmd" in
  optcheck) optcheck "$@" ;;
  selftest) selftest ;;
  *) echo "usage: gate.sh optcheck <opt_manifest.json> | gate.sh selftest"; exit 2 ;;
esac
