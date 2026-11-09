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
#   records     each mode the worker cites leaves <case>/verdict_<mode>.json or <csv>.verdict.json with the status it
#               printed; `complete` counts an unsteady case (no "solution converged" line) only from a PASS converged record,
#               and a steady line only from the case's latest solve.
#   stale       a log.checkMesh from an earlier mesh (other counts, or the mesh rewritten minutes later) is not read.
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
# A log.checkMesh from an earlier mesh is not read. The BFS log's counts: points 339730, faces 676456, cells 168864.
# PATH without checkMesh, so no live run replaces the log on a machine that has OpenFOAM.
owner_note() { # owner_note <case> <nCells> [gz]: the FoamFile note OpenFOAM writes into constant/polyMesh/owner
  local f="$TMP/$1/constant/polyMesh/owner"
  printf 'FoamFile\n{\n    note        "nPoints:339730  nCells:%s  nFaces:676456  nInternalFaces:336728";\n}\n' "$2" > "$f"
  [ -z "${3:-}" ] || gzip "$f"
}
mc() { env PATH=/usr/bin:/bin bash "$GATE" meshcheck "$TMP/$1" 2>&1; }
mk_mesh mesh_fresh; owner_note mesh_fresh 168864; expect "log of this mesh" "$(mc mesh_fresh)" MESHTOPO PASS
mk_mesh mesh_recounted; owner_note mesh_recounted 6400
expect "log of a mesh with other counts" "$(mc mesh_recounted)" MESHLOG FAIL "cells: 168864"
mk_mesh mesh_recounted_gz; owner_note mesh_recounted_gz 6400 gz
expect "same, owner.gz" "$(mc mesh_recounted_gz)" MESHLOG FAIL "owner.gz"
mk_mesh mesh_remeshed; owner_note mesh_remeshed 168864; touch -d '-10 minutes' "$TMP/mesh_remeshed/log.checkMesh"
expect "same counts, mesh rewritten 10 min after the log" "$(mc mesh_remeshed)" MESHLOG FAIL "written"
mk_mesh mesh_copied; owner_note mesh_copied 168864; touch -d '-5 seconds' "$TMP/mesh_copied/log.checkMesh"
expect "a cp -r copy (mesh seconds newer than the log)" "$(mc mesh_copied)" MESHTOPO PASS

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
# The steady line counts only from the latest solve (flatPlate's log.simpleFoam converged; its decoys stay newer).
steady_copy() { cp -r "$TMP/flatPlate" "$TMP/$1"; touch -d '-1 minute' "$TMP/$1/log.simpleFoam"; }
later_solve='\nStarting time loop\n\nTime = 1\n\nsmoothSolver:  Solving for Ux, Initial residual = 0.5\n'
steady_copy s_resolved; printf "$later_solve" > "$TMP/s_resolved/log.pimpleFoam"
expect_summary "complete: a later solve that printed no converged line" 1 "converged 0" -- complete 1 "$TMP/s_resolved"
steady_copy s_appended; printf "$later_solve" >> "$TMP/s_appended/log.simpleFoam"
expect_summary "complete: a later run appended to the converged log" 1 "converged 0" -- complete 1 "$TMP/s_appended"
mkdir -p "$TMP/s_wrapper"; cp "$TMP/flatPlate/log.run_case" "$TMP/s_wrapper/"
expect_summary "complete: only a wrapper log echoing the line" 1 "converged 0" -- complete 1 "$TMP/s_wrapper"
steady_copy s_postproc; printf 'Time = 733\n\nwallShearStress wallShearStress write:\nEnd\n' > "$TMP/s_postproc/log.wallShearStress"
expect_summary "complete: a later post-processing log leaves the steady line standing" 0 "log.simpleFoam" \
  -- complete 1 "$TMP/s_postproc"
echo '{"plan": {"expected_behavior": {"anchors": [{"quantity": "Cf", "expected": "x"}]}}}' > "$TMP/inconclusive.json"
expect_summary "only N/A and WARN rows" 3 "GATE INCONCLUSIVE" -- reconcile "$TMP/inconclusive.json"
echo '{}' > "$TMP/na.json"
expect_summary "every row N/A" 0 "GATE N/A" -- reconcile "$TMP/na.json"
expect_summary "a verified case still passes" 0 "GATE PASS" -- runcheck "$TMP/flatPlate"

echo "================ each cited mode leaves its record, with the status it printed ================"
expect_record() { # expect_record <label> <record> <STATUS>
  local got; got="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get("status"))' "$2" 2>/dev/null)"
  if [ "$got" = "$3" ]; then echo "  ok   $1: record $3"; else echo "  FAIL $1: record status '${got:-absent}', want $3"; FAILS=$((FAILS+1)); fi
}
expect_record "residualfloor, no decay" "$TMP/nodecay/verdict_residualfloor.json" FAIL
expect_record "runcheck, verified case" "$TMP/flatPlate/verdict_runcheck.json" PASS
# Unsteady runs never print "solution converged": `complete` counts them only from the record `converged` writes.
mkdir -p "$TMP/u_flat/postProcessing/forces/0" "$TMP/u_drift/postProcessing/forces/0"
for i in $(seq 1 20); do echo "$i 1.000$((i % 3))"; done > "$TMP/u_flat/postProcessing/forces/0/forceCoeffs.dat"
for i in $(seq 1 20); do echo "$i $i.0"; done > "$TMP/u_drift/postProcessing/forces/0/forceCoeffs.dat"
bash "$GATE" converged "$TMP/u_flat" >/dev/null 2>&1; expect_record "converged, plateaued" "$TMP/u_flat/verdict_converged.json" PASS
bash "$GATE" converged "$TMP/u_drift" >/dev/null 2>&1; expect_record "converged, drifting" "$TMP/u_drift/verdict_converged.json" FAIL
expect_summary "complete: an unsteady case counted from its record" 0 "GATE PASS" -- complete 1 "$TMP/u_flat"
expect_summary "complete: a FAIL record does not count" 1 "converged 1" -- complete 2 "$TMP/u_flat" "$TMP/u_drift"
# A PASS record older than the history it judged is stale: the run was extended after the gate ran.
cp -r "$TMP/u_flat" "$TMP/u_extended"; touch -d '-1 minute' "$TMP/u_extended/verdict_converged.json"
for i in $(seq 21 30); do echo "$i $i.0"; done >> "$TMP/u_extended/postProcessing/forces/0/forceCoeffs.dat"
expect_summary "complete: a record older than its QoI history does not count" 1 "older than forceCoeffs.dat" -- complete 1 "$TMP/u_extended"
# A `-postProcess -latestTime` snapshot written after the gate (one time, a row per wall patch) is not the history:
# the record still counts, and `converged` run again still judges the history, not the snapshot.
cp -r "$TMP/u_flat" "$TMP/u_postproc"
touch -d '-2 minutes' "$TMP/u_postproc/postProcessing/forces/0/forceCoeffs.dat"
touch -d '-1 minute' "$TMP/u_postproc/verdict_converged.json"
mkdir -p "$TMP/u_postproc/postProcessing/wallShearStress/20"
printf '# Time patch min max\n20 bottomWall (-0.01 0 0) (0.02 0 0)\n20 topWall (-0.01 0 0) (0.01 0 0)\n' \
  > "$TMP/u_postproc/postProcessing/wallShearStress/20/wallShearStress.dat"
expect_summary "complete: a later one-time post-processing file leaves the record standing" 0 "GATE PASS" \
  -- complete 1 "$TMP/u_postproc"
bash "$GATE" converged "$TMP/u_postproc" >/dev/null 2>&1
expect_record "converged again after post-processing" "$TMP/u_postproc/verdict_converged.json" PASS
# A run-time wallShearStress that wrote once (start-time folder 0, its one row at 500) is a sparse history, not a
# snapshot: `converged` judges it and FAILs, never a denser file of another quantity.
mkdir -p "$TMP/u_sparse/postProcessing/wallShearStress/0" "$TMP/u_sparse/postProcessing/yPlus/0"
printf '# Time patch min max\n500 bottomWall (-0.01 0 0) (0.02 0 0)\n' \
  > "$TMP/u_sparse/postProcessing/wallShearStress/0/wallShearStress.dat"
for i in $(seq 1 20); do echo "$i bottomWall 0.5 1.0001"; done > "$TMP/u_sparse/postProcessing/yPlus/0/yPlus.dat"
expect_summary "converged: a sparse run-time wallShearStress is judged, not a denser other file" 1 "wallShearStress.dat" \
  -- converged "$TMP/u_sparse"
{ echo "# Cf = tau_w/(0.5 rho Ubar^2), OF sign convention"; for i in $(seq 1 15); do echo "$i,0.00$((30 + i))"; done; } > "$TMP/cf.csv"
bash "$GATE" qoicheck "$TMP/cf.csv" cf >/dev/null 2>&1; expect_record "qoicheck, a clean Cf series" "$TMP/cf.csv.verdict.json" PASS

echo
if [ "$FAILS" -gt 0 ]; then echo ">>> GATE LOG TEST FAIL: $FAILS assertion(s) missed"; exit 1; fi
echo ">>> GATE LOG TEST PASS: 5 verified cases pass with decoy logs present; leak, imbalance, absent, non-decay, real-Uy and no-log each trip their row; a good mesh passes MESHTOPO and three real failure lines fail it; a log.checkMesh from an earlier mesh is not read, a copied one is; a driven case's Ubar is read from its setting, not a comment; a crashed, empty or unverified gate never prints PASS; each cited mode leaves its record, and complete counts an unsteady case from it, also after a later post-processing snapshot, and a steady line only from the latest solve"
exit 0
