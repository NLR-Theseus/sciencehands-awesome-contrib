#!/usr/bin/env bash
# run_gate_fixtures.sh — drive gate-cfd.sh over the #208 defect twin and its corrected twin.
#
#   bash skills/_common/cfd-campaign-lib/tests/run_gate_fixtures.sh        # from anywhere
#   GATE=/path/to/gate.sh bash .../run_gate_fixtures.sh                     # a different gate copy
#
# Asserts (exit 1 on any miss):
#   study_defective : plancheck     CAMPSTOPFID FAIL (threshold 0.00249 labelled coarse; 0.9 x 0.002736 = 0.0024624)
#                     campaigncheck CAMPDBMIN FAIL (best 2.4179e-3 while screen_morris_06 = 2.1303e-3 in the DB)
#                                   CAMPBOUNDS FAIL (that screen row sits on Cb1/Cb2/Cs upper bounds, no bounds_decision)
#                     deliverable   VERDICTS FAIL (cosolver-written judge, stale sha) + JUDGECHECKS FAIL
#                     reportcheck   IDENTCLAIM FAIL (claims all 7 jointly identifiable; verdict modelled 5)
#   study_corrected : plancheck, campaigncheck, deliverable all GATE PASS; the three rows above PASS; IDENTCLAIM PASS
# The fixtures are COPIED to a temp dir first (the gate writes *_verdict.json next to the manifest) and the corrected
# twin's verdict shas are re-stamped from the copied manifest so a checkout's line-ending policy cannot fake a stale verdict.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GATE="${GATE:-$HERE/../../../_gate/gate-cfd.sh}"
[ -f "$GATE" ] || { echo "gate not found: $GATE"; exit 2; }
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
run "$D" campaigncheck run_manifest.json; expect_row CAMPDBMIN FAIL; expect_row CAMPBOUNDS FAIL; expect_row CAMPPHASES PASS; expect_rc 1
run "$D" deliverable run_manifest.json report.md; expect_row VERDICTS FAIL; expect_row JUDGECHECKS FAIL; expect_row IDENTCLAIM FAIL; expect_rc 1

echo
echo "================ study_corrected (per docs/STUDY_RECORD_SPEC.md) ================"
C="$TMP/study_corrected"
run "$C" plancheck run_manifest.json;     expect_row TOOLS PASS; expect_row CAMPCONTRACT PASS; expect_row CAMPSTOPFID PASS; expect_row HANDOFFSEQ PASS; expect_rc 0
run "$C" campaigncheck run_manifest.json; expect_row CAMPDBMIN PASS; expect_row CAMPBOUNDS PASS; expect_row CAMPPHASES PASS; expect_rc 0
run "$C" deliverable run_manifest.json report.md; expect_row VERDICTS PASS; expect_row JUDGECHECKS PASS; expect_row IDENTCLAIM PASS; expect_rc 0

echo
if [ "$FAILS" -gt 0 ]; then echo ">>> FIXTURE TEST FAIL: $FAILS assertion(s) missed"; exit 1
else echo ">>> FIXTURE TEST PASS: defective twin fails on CAMPSTOPFID/CAMPDBMIN/CAMPBOUNDS (+VERDICTS/JUDGECHECKS/HANDOFFSEQ/IDENTCLAIM); corrected twin passes"; exit 0; fi
