#!/usr/bin/env bash
# run_gate_logs.sh — regression for the log-reading gate rows (runcheck, residualfloor, meshcheck) on REAL and SYNTHETIC logs.
#
#   bash skills/_gate/cfd/tests/run_gate_logs.sh            # from anywhere; GATE=/path/to/gate.sh to test another copy
#
# Two halves, because a check is only evidence if it both PASSES a correct run and FAILS a broken one:
#   realdata/   five verified cases (see realdata/README.md). Each is copied to a temp dir and given NEWER decoy logs
#               (log.postProcess, log.run_case) — the trap that made the old selector read a wrapper log, so every
#               solver row WARNed and the gate printed PASS. Every row must PASS (RUNFLOOR may WARN by design).
#   synthetic   logs generated here, each built to trip exactly one row: a one-signed slow leak, a step that does not
#               balance, missing continuity lines, a component that never decays, a channel whose Uy is made real
#               (proves the degenerate-component exclusion follows the FIELD), and a dir with no solver log at all.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GATE="${GATE:-$HERE/../gate-cfd.sh}"
[ -f "$GATE" ] || { echo "gate not found: $GATE"; exit 2; }
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
FAILS=0

expect() { # expect <label> <output> <ROW> <PASS|FAIL|WARN> [needle-in-row]
  local label="$1" out="$2" r="$3" want="$4" needle="${5:-}" line
  line="$(printf '%s\n' "$out" | grep -E "^  $r[[:space:]]" | head -1)"
  if [ -z "$line" ]; then echo "  FAIL $label: row $r absent"; FAILS=$((FAILS+1)); return; fi
  if ! printf '%s\n' "$line" | grep -qE "^  $r[[:space:]]+$want([[:space:]]|$)"; then
    echo "  FAIL $label: $r expected $want, got: ${line:0:150}"; FAILS=$((FAILS+1)); return; fi
  if [ -n "$needle" ] && ! printf '%s\n' "$line" | grep -qF -- "$needle"; then
    echo "  FAIL $label: $r is $want but lacks '$needle': ${line:0:150}"; FAILS=$((FAILS+1)); return; fi
  echo "  ok   $label: $r $want${needle:+ ($needle)}"
}

decoys() { # newer non-solver logs, written AFTER the solver log, as a real wrapper/post-processing step leaves them
  sleep 1
  printf 'postProcess -func writeCellCentres\nEnd\n' > "$1/log.postProcess"
  printf 'SIMPLE solution converged in 334 iterations\n\nEnd\n' > "$1/log.run_case"   # the wrapper echoes the solver's tail
}

echo "================ realdata: verified cases must PASS, with newer decoy logs present ================"
for c in channel_Retau550 flatPlate AR_1_Ret_180 NASA_2DWMH alpha_05_7071_2024; do
  cp -r "$HERE/realdata/$c" "$TMP/$c"; decoys "$TMP/$c"
  rc="$(bash "$GATE" runcheck "$TMP/$c" 2>&1)"; rf="$(bash "$GATE" residualfloor "$TMP/$c" 2>&1)"
  expect "$c" "$rc" RUNLOG PASS "log.simpleFoam"
  expect "$c" "$rc" RUNCONS PASS
  expect "$c" "$rc" RUNFINAL PASS
  case "$c" in channel_Retau550|alpha_05_7071_2024) expect "$c" "$rc" RUNFLOOR WARN;; *) expect "$c" "$rc" RUNFLOOR PASS;; esac
  expect "$c" "$rf" RESIDFLOOR PASS
done
expect "channel_Retau550" "$(bash "$GATE" residualfloor "$TMP/channel_Retau550" 2>&1)" RESIDFLOOR PASS "excluded degenerate components"

echo
echo "================ synthetic: each log must trip its row ================"
python3 - "$TMP" <<'PY'
import os, sys
T = sys.argv[1]
def write(name, n=100, cont=True, glob=lambda i: 1e-18, local=lambda i: 1e-17, ux=lambda i: 0.5 * 10 ** (-6 * i / 99),
          p=lambda i: 0.3 * 10 ** (-5 * i / 99)):
    d = os.path.join(T, name); os.makedirs(os.path.join(d, "system"), exist_ok=True)
    open(os.path.join(d, "system", "controlDict"), "w").write("application simpleFoam;\n")
    cum, L = 0.0, ["/*  synthetic OpenFOAM-10 simpleFoam log  */\n", "Create time\n\n"]
    for i in range(n):
        L += [f"Time = {i + 1}\n\n",
              f"smoothSolver:  Solving for Ux, Initial residual = {ux(i):.6g}, Final residual = {ux(i) / 100:.6g}, No Iterations 2\n",
              f"GAMG:  Solving for p, Initial residual = {p(i):.6g}, Final residual = {p(i) / 100:.6g}, No Iterations 5\n"]
        if cont:
            cum += glob(i)
            L.append(f"time step continuity errors : sum local = {local(i):.6g}, global = {glob(i):.6g}, cumulative = {cum:.6g}\n")
        L.append(f"ExecutionTime = {12 + i * 0.5:.2f} s  ClockTime = {13 + i} s\n\n")
    L.append("End\n\n")
    open(os.path.join(d, "log.simpleFoam"), "w").write("".join(L))
write("leak", glob=lambda i: 1e-7, local=lambda i: 1e-7)                         # one-signed: every step loses the same
write("imbalance", glob=lambda i: 1e-4 if i > 80 else 1e-18)                    # the step itself does not balance
write("noisy_ok", glob=lambda i: 1e-9 * (1 if i % 2 else -1), local=lambda i: 1e-9)  # alternating sign: noise, not a leak
write("absent", cont=False)
write("nodecay", ux=lambda i: 0.3)                                              # Ux never decays, no fields to excuse it
PY
rc="$(bash "$GATE" runcheck "$TMP/leak" 2>&1)";      expect "leak" "$rc" RUNCONS FAIL "one-signed"
rc="$(bash "$GATE" runcheck "$TMP/imbalance" 2>&1)"; expect "imbalance" "$rc" RUNCONS FAIL "does not balance"
rc="$(bash "$GATE" runcheck "$TMP/noisy_ok" 2>&1)";  expect "noisy_ok" "$rc" RUNCONS PASS
rc="$(bash "$GATE" runcheck "$TMP/absent" 2>&1)";    expect "absent" "$rc" RUNCONS WARN "no 'time step continuity errors'"
rf="$(bash "$GATE" residualfloor "$TMP/nodecay" 2>&1)"; expect "nodecay" "$rf" RESIDFLOOR FAIL "Ux"

# The exclusion must follow the FIELD, not the component name: give the channel a real Uy and it must FAIL again.
cp -r "$HERE/realdata/channel_Retau550" "$TMP/channel_real_uy"
python3 - "$TMP/channel_real_uy" <<'PY'
import os, re, sys
d = sys.argv[1]; t = [x for x in os.listdir(d) if x.isdigit()][0]; f = os.path.join(d, t, "U")
txt = open(f).read()
txt = re.sub(r"\(([-0-9.eE+]+) [-0-9.eE+]+ ([-0-9.eE+]+)\)", lambda m: "(%s 0.01 %s)" % (m.group(1), m.group(2)), txt)
open(f, "w").write(txt)
PY
rf="$(bash "$GATE" residualfloor "$TMP/channel_real_uy" 2>&1)"; expect "channel with a real Uy" "$rf" RESIDFLOOR FAIL "Uy"

# No solver log at all: only non-solver logs present.
mkdir -p "$TMP/nolog"; printf 'postProcess\nEnd\n' > "$TMP/nolog/log.postProcess"
rc="$(bash "$GATE" runcheck "$TMP/nolog" 2>&1)"; expect "only non-solver logs" "$rc" RUNLOG FAIL "no solver log"

echo
echo "================ deliverable provenance rows run for a SINGLE-CASE study (no campaign_result) ================"
LIB="$HERE/../../../_common/cfd-campaign-lib/campaign_lib.py"
mkdir -p "$TMP/single/study" "$TMP/single/skills/cfd_worker/cfd-case-setup"; echo "# case setup" > "$TMP/single/skills/cfd_worker/cfd-case-setup/SKILL.md"
echo '{"plan": {"mode": "A", "skills_required": ["cfd_worker:cfd-case-setup"]}}' > "$TMP/single/study/run_manifest.json"
python3 "$LIB" record_skill_read "$TMP/single/study" "$TMP/single/skills/cfd_worker/cfd-case-setup/SKILL.md" --role cfd_architect >/dev/null
dv="$(bash "$GATE" deliverable "$TMP/single/study/run_manifest.json" 2>&1)"; expect "architect's read only" "$dv" SKILLREAD FAIL "cfd_worker:cfd-case-setup"
python3 "$LIB" record_skill_read "$TMP/single/study" "$TMP/single/skills/cfd_worker/cfd-case-setup/SKILL.md" --role cfd_worker >/dev/null
dv="$(bash "$GATE" deliverable "$TMP/single/study/run_manifest.json" 2>&1)"; expect "worker's own read" "$dv" SKILLREAD PASS

echo
echo "================ parallel run never reconstructed: fields only in processor*/<time> ================"
cp -r "$HERE/realdata/AR_1_Ret_180" "$TMP/decomposed"; T0="$(ls "$TMP/decomposed" | grep -E '^[0-9]+$' | grep -v '^0$' | head -1)"
for p in processor0 processor1; do mkdir -p "$TMP/decomposed/$p"; cp -r "$TMP/decomposed/$T0" "$TMP/decomposed/$p/$T0"; done
rm -r -- "${TMP:?}/decomposed/${T0:?}"
rf="$(bash "$GATE" residualfloor "$TMP/decomposed" 2>&1)"; expect "unreconstructed duct" "$rf" RESIDFLOOR PASS "excluded degenerate components"

echo
echo "================ read records: a misspelled reader is NAMED, and one call records several skills ================"
mkdir -p "$TMP/roles/study" "$TMP/roles/sk/x" "$TMP/roles/sk/y"; echo x > "$TMP/roles/sk/x/SKILL.md"; echo y > "$TMP/roles/sk/y/SKILL.md"
echo '{"plan": {"skills_required": ["cfd_worker:x", "cfd_worker:y"]}}' > "$TMP/roles/study/run_manifest.json"
python3 "$LIB" record_skill_read "$TMP/roles/study" "$TMP/roles/sk/x/SKILL.md" --role worker >/dev/null 2>&1
dv="$(bash "$GATE" deliverable "$TMP/roles/study/run_manifest.json" 2>&1)"; expect "reader recorded as 'worker'" "$dv" SKILLREAD FAIL "opened only by: worker"
python3 "$LIB" record_skill_read "$TMP/roles/study" "$TMP/roles/sk/x/SKILL.md" "$TMP/roles/sk/y/SKILL.md" --role cfd_worker >/dev/null
dv="$(bash "$GATE" deliverable "$TMP/roles/study/run_manifest.json" 2>&1)"; expect "two skills in one call" "$dv" SKILLREAD PASS

echo
echo "================ meshcheck: a good mesh's per-patch topology rows never FAIL; each real failure line does ================"
# realdata/BFS_m4_checkMesh is a good OF-10 mesh ("Mesh OK."); every open patch prints "ok (non-closed singly connected)".
mk_mesh() { # mk_mesh <name> [line to insert before "Mesh OK.", which then becomes a failure summary]
  mkdir -p "$TMP/$1/constant/polyMesh"; cp "$HERE/realdata/BFS_m4_checkMesh/log.checkMesh" "$TMP/$1/log.checkMesh"
  [ -z "${2:-}" ] || python3 - "$TMP/$1/log.checkMesh" "$2" <<'PY'
import sys
p, line = sys.argv[1], sys.argv[2]; s = open(p).read()
assert s.count("\nMesh OK.\n") == 1, "fixture changed; update this test"
open(p, "w").write(s.replace("\nMesh OK.\n", "\n" + line + "\n\nFailed 1 mesh checks.\n"))
PY
}
mk_mesh mesh_ok;     expect "good mesh, 5 open patches" "$(bash "$GATE" meshcheck "$TMP/mesh_ok" 2>&1)" MESHTOPO PASS
mk_mesh mesh_open " ***Open cells found, max cell openness: 0.5, number of open cells 3"
expect "open cells" "$(bash "$GATE" meshcheck "$TMP/mesh_open" 2>&1)" MESHTOPO FAIL "open/illegal-cells-or-faces"
mk_mesh mesh_illegal "    Illegal cells (less than 4 faces or out of range faces) found,  number of cells: 2"   # OF-10 prints no "***" here
expect "illegal cells" "$(bash "$GATE" meshcheck "$TMP/mesh_illegal" 2>&1)" MESHTOPO FAIL "open/illegal-cells-or-faces"
mk_mesh mesh_faceverts "  <<Writing 4 faces with out-of-range or duplicate vertices to set outOfRangeFaces"         # nor here
expect "out-of-range face vertices" "$(bash "$GATE" meshcheck "$TMP/mesh_faceverts" 2>&1)" MESHTOPO FAIL "open/illegal-cells-or-faces"

echo
echo "================ operatingpoint: Ubar is read from the setting, never from a comment ================"
mk_driven() { # mk_driven <name> <|U| scale>: a driven case whose fvConstraints COMMENT also mentions "Ubar (...)"
  mkdir -p "$TMP/$1/system" "$TMP/$1/100"
  cat > "$TMP/$1/system/fvConstraints" <<'EOF'
// Ubar (volume average, what this fvConstraint enforces) = Q/Abar
momentumForce
{
    type            meanVelocityForce;
    selectionMode   all;
    Ubar            (0.7210180 0 0);
}
EOF
  python3 - "$TMP/$1/100/U" "$2" <<'PY'
import sys
p, u = sys.argv[1], float(sys.argv[2]); n = 20
cells = "\n".join(f"({u * (0.8 + 0.02 * i):.6g} 0 0)" for i in range(n))
open(p, "w").write(f"internalField   nonuniform List<vector>\n{n}\n(\n{cells}\n)\n;\n")
PY
}
mk_driven op_reached 1.0
expect "driven, reached Ubar" "$(bash "$GATE" operatingpoint "$TMP/op_reached" 2>&1)" OPPOINT PASS "Ubar=0.721018"
mk_driven op_under 0.1
expect "driven, under-driven" "$(bash "$GATE" operatingpoint "$TMP/op_under" 2>&1)" OPPOINT FAIL "UNDER-DRIVEN"
mkdir -p "$TMP/op_inlet/system"
expect "inlet-driven, no fvConstraints" "$(bash "$GATE" operatingpoint "$TMP/op_inlet" 2>&1)" OPPOINT WARN "N/A"

echo
echo "================ the summary never says PASS when nothing was verified ================"
expect_summary() { # expect_summary <label> <rc> <summary-needle> -- <gate args...>
  local label="$1" want_rc="$2" needle="$3"; shift 4
  local out rc; out="$(bash "$GATE" "$@" 2>&1)"; rc=$?
  if [ "$rc" -ne "$want_rc" ] || ! printf '%s\n' "$out" | grep -qF -- "$needle"; then
    echo "  FAIL $label: exit $rc (want $want_rc), summary: $(printf '%s\n' "$out" | grep '>>>' | cut -c1-120)"; FAILS=$((FAILS+1))
  else echo "  ok   $label: exit $rc, '$needle'"; fi
  LAST_OUT="$out"
}
# A crash inside an embedded check: before the fix this printed ">>> GATE PASS (0 checks)".
cp "$GATE" "$TMP/gate_crash.sh"
python3 - "$TMP/gate_crash.sh" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
k = 'import re, sys\nrows = re.findall(r"time step continuity'
assert s.count(k) == 1, "conservation block anchor moved; update this test"
open(p, "w").write(s.replace(k, 'import re, sys\nraise RuntimeError("injected crash")\nrows = re.findall(r"time step continuity'))
PY
cp -r "$HERE/realdata/flatPlate" "$TMP/crashcase"
GATE_SAVED="$GATE"; GATE="$TMP/gate_crash.sh"
expect_summary "injected crash in one check" 1 "GATE FAIL" -- runcheck "$TMP/crashcase"
expect "injected crash in one check" "$LAST_OUT" GATECRASH FAIL "check_runcheck exited 1"
GATE="$GATE_SAVED"
expect_summary "case dir that does not exist" 1 "GATE FAIL" -- case "$TMP/does_not_exist" kOmegaSST
expect "case dir that does not exist" "$LAST_OUT" CASE FAIL "dir not found"
# A check that emits nothing: a copy whose runcheck returns before its first row.
sed 's/^check_runcheck() {.*/&\n  return 0/' "$GATE" > "$TMP/gate_norows.sh"; GATE="$TMP/gate_norows.sh"
expect_summary "a check that emits no row" 1 "no row emitted" -- runcheck "$TMP/flatPlate"
GATE="$GATE_SAVED"
# complete: a dropped case must FAIL the gate (it used to echo its own FAIL and then print GATE PASS, exit 0).
expect_summary "complete: 3 requested, 2 given" 1 "GATE FAIL" -- complete 3 "$TMP/flatPlate" "$TMP/AR_1_Ret_180"
expect_summary "complete: 2 requested, 2 converged" 0 "GATE PASS" -- complete 2 "$TMP/flatPlate" "$TMP/AR_1_Ret_180"
echo '{"plan": {"expected_behavior": {"anchors": [{"quantity": "Cf", "expected": "x"}]}}}' > "$TMP/inconclusive.json"
expect_summary "only N/A and WARN rows" 3 "GATE INCONCLUSIVE" -- reconcile "$TMP/inconclusive.json"
echo '{}' > "$TMP/na.json"
expect_summary "every row N/A" 0 "GATE N/A" -- reconcile "$TMP/na.json"
expect_summary "a verified case still passes" 0 "GATE PASS" -- runcheck "$TMP/flatPlate"

echo
if [ "$FAILS" -gt 0 ]; then echo ">>> GATE LOG TEST FAIL: $FAILS assertion(s) missed"; exit 1; fi
echo ">>> GATE LOG TEST PASS: 5 verified cases pass with decoy logs present; leak, imbalance, absent, non-decay, real-Uy and no-log each trip their row; a good mesh passes MESHTOPO and three real failure lines fail it; a driven case's Ubar is read from its setting, not a comment; a crashed, empty or unverified gate never prints PASS"
exit 0
