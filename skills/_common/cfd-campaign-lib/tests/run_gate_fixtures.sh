#!/usr/bin/env bash
# run_gate_fixtures.sh — drive gate-cfd.sh over the #208 defect twin and its corrected twin.
#
#   bash skills/_common/cfd-campaign-lib/tests/run_gate_fixtures.sh        # from anywhere
#   GATE=/path/to/gate.sh bash .../run_gate_fixtures.sh                     # a different gate copy
# Without GATE it drives the source tree's skills/_gate/cfd/gate-cfd.sh, or in an installed pack (where that path does
# not exist) the pack's own gate.sh beside cfd-campaign-lib/, when that is the CFD gate.
#
# Asserts (exit 1 on any miss):
#   study_defective : plancheck     CAMPSTOPFID FAIL (threshold 0.00249 labelled coarse; 0.9 x 0.002736 = 0.0024624)
#                     campaigncheck CAMPDBMIN FAIL (best 2.4179e-3 while screen_morris_06 = 2.1303e-3 in the DB)
#                                   CAMPBOUNDS FAIL (that screen row sits on Cb1/Cb2/Cs upper bounds, no bounds_decision)
#                     deliverable   VERDICTS FAIL (cosolver-written judge, stale sha) + JUDGECHECKS FAIL
#                     reportcheck   IDENTCLAIM FAIL (claims all 7 jointly identifiable; verdict modelled 5)
#                                   REPORTCAMP FAIL (the campaign numbers are hand-typed: no block rendered by `gate.sh render`)
#   study_corrected : plancheck, campaigncheck, deliverable all GATE PASS; the three rows above PASS; IDENTCLAIM PASS;
#                     REPORTCAMP PASS (report.md carries the rendered Campaign result block, matching the record)
#                     JUDGECHECKS PASS with verdicts/judge_checks.json present (§3.1: inputs sha matches, no PASS over a FAILed check, claims[] present)
#   study_cwd_db    : campaigncheck run from another folder that holds the relative results_db: CAMPDB FAIL, and
#                     CAMPDBMIN + CAMPBOUNDS WARN (a DB found only in the gate's cwd is never read)
#   study_sup       : a stale row below the best, superseded by a re-run row (`supersedes`): CAMPDBMIN PASS with the
#                     re-run's row as the best; the same DB without the key: CAMPDBMIN FAIL naming the stale row
#   python < 3.8    : plancheck under python3.7/3.6 (OLD_PYTHON=<interpreter>, else the first on PATH; skipped when none),
#                     where a number parses as ast.Num: CAMPSTOPFID PASS on the corrected twin, FAIL on the defective one
#                     for its threshold, not for the parse (a cluster's default python 3.6 FAILed a valid basis)
# The fixtures are COPIED to a temp dir first (the gate writes *_verdict.json next to the manifest) and the corrected
# twin's verdict shas are re-stamped from the copied manifest so a checkout's line-ending policy cannot fake a stale verdict.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -z "${GATE:-}" ]; then
  GATE="$HERE/../../../_gate/cfd/gate-cfd.sh"
  if [ ! -f "$GATE" ] && grep -q '^check_campaigncheck()' "$HERE/../../gate.sh" 2>/dev/null; then GATE="$HERE/../../gate.sh"; fi
fi
[ -f "$GATE" ] || { echo "gate not found: $GATE (in an installed pack the CFD gate is the pack's gate.sh; give GATE=<path to it>)"; exit 2; }
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
cp -r "$HERE/fixtures/study_defective" "$HERE/fixtures/study_corrected" "$TMP/"
python3 - "$TMP/study_corrected" <<'PY'
import hashlib, json, sys, os
root = sys.argv[1]
sha = hashlib.sha256(open(os.path.join(root, "run_manifest.json"), "rb").read()).hexdigest()
for role in ("analyst", "judge"):
    p = os.path.join(root, "verdicts", f"{role}_verdict.json")
    d = json.load(open(p)); d["subject"]["manifest_sha256"] = sha
    json.dump(d, open(p, "w"), indent=2, sort_keys=True)
print(f"re-stamped corrected verdicts with manifest sha {sha[:12]}")
# §3.1: re-run the deterministic runner on the COPY (its inputs_sha256 covers the copied bytes) and stamp it into the judge verdict
PY
python3 - "$TMP/study_corrected" "$HERE/.." <<'PY'
import json, os, sys
root, libdir = sys.argv[1], sys.argv[2]
sys.path.insert(0, libdir)
import campaign_lib
doc = campaign_lib.judge_checks(root, report="report.md")
p = os.path.join(root, "verdicts", "judge_verdict.json")
d = json.load(open(p)); d.setdefault("subject", {})["inputs_sha256"] = doc["inputs_sha256"]
json.dump(d, open(p, "w"), indent=2, sort_keys=True)
print(f"judge_checks on the corrected copy: {doc['summary']} floor={doc['verdict_floor']}; verdict stamped with inputs {doc['inputs_sha256'][:12]}")
PY

FAILS=0
run() { # run <study_dir> <gate args...>  -> OUT, RC
  local d="$1"; shift
  OUT="$(cd "$d" && bash "$GATE" "$@" 2>&1)"; RC=$?
  printf '%s\n' "$OUT"
}
expect_row() { # expect_row <ROW> <PASS|FAIL|WARN>   (on $OUT)
  if printf '%s\n' "$OUT" | grep -qE "^  $1[[:space:]]+$2([[:space:]]|$)"; then echo "  ok: $1 is $2"
  else echo "  ASSERTION FAILED: $1 expected $2"; printf '%s\n' "$OUT" | grep -E "^  $1[[:space:]]" || echo "    (row $1 absent)"; FAILS=$((FAILS+1)); fi
}
expect_rc() { # expect_rc <0|1>
  if [ "$RC" -eq "$1" ]; then echo "  ok: exit $RC"; else echo "  ASSERTION FAILED: exit $RC, expected $1"; FAILS=$((FAILS+1)); fi
}

echo "================ study_defective (the #208 record) ================"
D="$TMP/study_defective"
run "$D" plancheck run_manifest.json;     expect_row CAMPSTOPFID FAIL; expect_row CAMPCONTRACT PASS; expect_row HANDOFFSEQ FAIL; expect_row TOOLS WARN; expect_rc 1
run "$D" campaigncheck run_manifest.json; expect_row CAMPDBMIN FAIL; expect_row CAMPBOUNDS FAIL; expect_row CAMPPHASES PASS; expect_row CAMPLOCKBOX FAIL; expect_rc 1
run "$D" deliverable run_manifest.json report.md; expect_row VERDICTS FAIL; expect_row JUDGECHECKS FAIL; expect_row IDENTCLAIM FAIL; expect_row REPORTCAMP FAIL; expect_rc 1

echo
echo "================ study_corrected (per docs/shared-source-of-truth/STUDY_RECORD_SPEC.md) ================"
C="$TMP/study_corrected"
run "$C" plancheck run_manifest.json;     expect_row TOOLS PASS; expect_row CAMPCONTRACT PASS; expect_row CAMPSTOPFID PASS; expect_row HANDOFFSEQ PASS; expect_rc 0
run "$C" campaigncheck run_manifest.json; expect_row CAMPDBMIN PASS; expect_row CAMPBOUNDS PASS; expect_row CAMPPHASES PASS; expect_row CAMPLOCKBOX PASS; expect_rc 0
run "$C" deliverable run_manifest.json report.md; expect_row VERDICTS PASS; expect_row JUDGECHECKS PASS; expect_row IDENTCLAIM PASS; expect_row REPORTCAMP PASS; expect_rc 0

echo
echo "================ study_corrected, results DB only in the gate's cwd (a relative path is the manifest's) ================"
W="$TMP/study_cwd_db"; cp -r "$C" "$W"; mkdir -p "$TMP/away/db"; mv "$W/results_db.jsonl" "$TMP/away/db/rows.jsonl"
python3 - "$W/run_manifest.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1])); m["campaign_result"]["results_db"] = "db/rows.jsonl"; json.dump(m, open(sys.argv[1], "w"), indent=2)
PY
OUT="$(cd "$TMP/away" && bash "$GATE" campaigncheck "$W/run_manifest.json" 2>&1)"; RC=$?; printf '%s\n' "$OUT"
expect_row CAMPDB FAIL; expect_row CAMPDBMIN WARN; expect_row CAMPBOUNDS WARN; expect_rc 1
echo
echo "================ study_corrected, a stale best superseded by re-run rows (tuning_lib.py confirm --rerun) ================"
# A case that ignored the parameters left a row at the target fidelity far below the real best; once fixed, the re-run's
# row names it in `supersedes`. The superseded row is never the best: the gate's best is the re-run's. The same DB
# without the key keeps the old rule (the stale row is the minimum, CAMPDBMIN FAIL).
for v in sup nokey; do
  cp -r "$C" "$TMP/study_$v"
  python3 - "$TMP/study_$v" "$v" <<'PY'
import json, os, sys
root, v = sys.argv[1], sys.argv[2]
mp = os.path.join(root, "run_manifest.json"); m = json.load(open(mp)); best = m["campaign_result"]["best"]
dbp = os.path.join(root, "results_db.jsonl"); rows = [json.loads(l) for l in open(dbp) if l.strip()]
b = next(r for r in rows if r["eval_id"] == best["eval_id"])
stale = dict(b, eval_id="confirm_gen02_01", objective=round(b["objective"] * 0.5, 9), ts="2026-10-05T00:00:00Z")
rerun = dict(b, eval_id="confirm_gen02_01r", objective=round(b["objective"] * 0.9, 9), ts="2026-10-06T00:00:00Z")
if v == "sup": rerun["supersedes"] = ["confirm_gen02_01"]
with open(dbp, "a") as f:
    for r in (stale, rerun): f.write(json.dumps(r, sort_keys=True) + "\n")
best.update(eval_id=rerun["eval_id"], objective=rerun["objective"]); json.dump(m, open(mp, "w"), indent=2)
PY
done
run "$TMP/study_sup" campaigncheck run_manifest.json; expect_row CAMPDBMIN PASS; expect_row CAMPBOUNDS PASS
if printf '%s\n' "$OUT" | grep -E '^  CAMPDBMIN' | grep -qF "1 superseded"; then echo "  ok: CAMPDBMIN counts the superseded row"
else echo "  ASSERTION FAILED: CAMPDBMIN does not name the superseded row"; FAILS=$((FAILS+1)); fi
run "$TMP/study_nokey" campaigncheck run_manifest.json; expect_row CAMPDBMIN FAIL
if printf '%s\n' "$OUT" | grep -E '^  CAMPDBMIN' | grep -qF "confirm_gen02_01,"; then echo "  ok: without the key the stale row is the minimum"
else echo "  ASSERTION FAILED: without the key CAMPDBMIN does not name the stale row"; FAILS=$((FAILS+1)); fi

echo
echo "================ plancheck under python < 3.8 (a number parses as ast.Num there) ================"
OLDPY="${OLD_PYTHON:-$(command -v python3.7 || command -v python3.6 || true)}"
if [ -n "$OLDPY" ] && "$OLDPY" -c 'import sys; sys.exit(0 if sys.version_info < (3, 8) else 1)' 2>/dev/null; then
  mkdir -p "$TMP/oldpy"; ln -sf "$OLDPY" "$TMP/oldpy/python3"; echo "  using $("$OLDPY" --version 2>&1) ($OLDPY)"
  OUT="$(cd "$C" && PATH="$TMP/oldpy:$PATH" bash "$GATE" plancheck run_manifest.json 2>&1)"; RC=$?
  printf '%s\n' "$OUT" | grep -E '^  (CAMPSTOPFID|GATECRASH)'; expect_row CAMPSTOPFID PASS
  OUT="$(cd "$D" && PATH="$TMP/oldpy:$PATH" bash "$GATE" plancheck run_manifest.json 2>&1)"; RC=$?
  printf '%s\n' "$OUT" | grep -E '^  (CAMPSTOPFID|GATECRASH)'; expect_row CAMPSTOPFID FAIL
  if printf '%s\n' "$OUT" | grep -E '^  CAMPSTOPFID' | grep -qF "% off"; then echo "  ok: the defective twin fails on its threshold"
  else echo "  ASSERTION FAILED: the defective twin's CAMPSTOPFID does not fail on its threshold"; FAILS=$((FAILS+1)); fi
else echo "  SKIPPED: plancheck CAMPSTOPFID under python < 3.8 (numbers parsed as ast.Num) was NOT exercised: no python3.7 or"
     echo "           python3.6 on PATH and no OLD_PYTHON given (set OLD_PYTHON=<interpreter> to run it)"; fi

echo
if [ "$FAILS" -gt 0 ]; then echo ">>> FIXTURE TEST FAIL: $FAILS assertion(s) missed"; exit 1
else echo ">>> FIXTURE TEST PASS: defective twin fails on CAMPSTOPFID/CAMPDBMIN/CAMPBOUNDS (+VERDICTS/JUDGECHECKS/HANDOFFSEQ/IDENTCLAIM/REPORTCAMP); corrected twin passes; a results DB only in the cwd is not read; CAMPSTOPFID holds under python < 3.8 when one is found"; exit 0; fi
