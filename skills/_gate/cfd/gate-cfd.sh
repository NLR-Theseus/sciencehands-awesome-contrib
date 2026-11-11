#!/usr/bin/env bash
# gate.sh — CFD-domain mechanical task-adherence verifier for the cfd_worker.
#
# This is the executable "enforcement arm" of the cfd_worker skills: it does NOT advise,
# it CHECKS. It greps the real staged case on $SCRATCH against the delegated task's
# requirements (the requirements ledger) and prints an itemized PASS/FAIL verdict +
# writes its record (`case` <case>/verdict.json; the other modes: THE RECORD at the end). Exit 0 PASS (or every row N/A), 1 any FAIL / a crashed check / no rows, 2 usage,
# 3 INCONCLUSIVE (no row passed, at least one WARN). The completion gate in the
# worker prompt forbids reporting "done" while any row is FAIL; the cosolver re-runs this.
#
# It is a FAST STATIC check (greps only, no Slurm job) — run it via slurm_command on the
# ACTIVE site's login node, once PER CASE before every submit and before "done".
#
# Delivery: each CFD pack installs this file as its own gate.sh. With a plan, the worker runs
#   plan.environment.tools.gate_sh (staged in STUDY_ROOT/tools/); with none, it uploads its pack's
#   <skills root>/cfd_worker/gate.sh to its scratch with hpc_upload_file (never the image's baked
#   /tmp/sciencehands copy), then runs it with slurm_command. (Tool names here are the bare MCP names;
#   the worker sees them prefixed with hpc_, e.g. hpc_slurm_command.)
#
# Usage:
#   All 27 modes (`bash gate.sh` with no arguments prints each with its arguments): case meshcheck converged residualfloor yplus meshdepth operatingpoint qoicheck refcheck complete plancheck campaigncheck deliverable reportcheck repaircheck render litcheck contractcheck freshcheck ofcheck runcheck stationary conservation magnitude meshindep judge reconcile
#   gate.sh case        <case_dir> <requested_model>  # per-case static setup checks (worker); CHURN FAILs a 9th gate run on the case within 60 minutes
#   gate.sh meshcheck   <case_dir> [min_cells] [expected,patches] [max_aspect=1e5] [--domain-volume <m3>] [--domain-area <m2>]  # MESH PREFLIGHT + TWO-TIER QUALITY GATE: cells≈expected, 0 illegal, named patches, MESHVOL total volume vs the plan's physics_and_modeling.domain_volume_m3 / MESHAREA a 2D mesh's area (volume over its empty-direction extent): PASS within 1%, WARN to 10%, FAIL beyond (WARN when not given); Tier-1 degenerate topology=FAIL; Tier-2 non-orth>85/skew>20=FAIL, non-orth>65 (needs nNonOrthogonalCorrectors)/skew>4=WARN; max aspect ratio is WARN only (checkMesh excludes the empty direction) — the #159 net (worker/judge)
#   gate.sh converged   <case_dir> [tol%=2] [window=5] [<qoi_table> [<col>]]  # QoI-plateau dual-gate half on the named QoI's table (col: 1-based or a header name, default the last); without one, a series the gate picks (worker)
#   gate.sh residualfloor <case_dir> [floor] [window] # RESIDUAL dual-gate half: momentum/pressure Initial-residual decayed >=100x to < floor (plateau=WARN) (worker/judge)
#   gate.sh yplus       <case_dir> <wall_treatment>   # y+ appropriateness: wall-resolved y+~1 / wall-function y+ in [30,300] (worker/judge)
#   gate.sh meshdepth   <manifest.json>               # PROVENANCE-conditional mesh depth: self-built=>independence study; trusted/provided=>quality+y+ +cited source; the study in mesh.levels: MESHRATIO/MESHTOL/MESHQTY/MESHPROD (+MESHSPOT trusted) (worker/judge)
#   gate.sh operatingpoint <case_dir> [Ubar] [--re <Re> --uref <U_ref> --lref <L_ref>]  # PHYSICS: achieved |U| vs intended Ubar (the #87 under-driven-flow backstop); OPRE: |U_ref|·L_ref/ν (ν from the case) = the task's Re within 2%, inputs from the plan's physics_and_modeling.Re_definition (WARN when not given, or with no python3) (worker)
#   gate.sh qoicheck    <csv> [quantity]              # extracted-QoI integrity; quantity=cf|cp|reynolds|profile|force (worker/analyst)
#   gate.sh refcheck    <ref_csv> <run_Re> [fresher_than]  # REFERENCE authenticity: file's own header Re/source vs the run (#94 wrong-Re/mislabel/stale net) + multi-ZONE/named-column net (#15/#16 pass-the-raw-Tecplot trap) (analyst/judge)
#   gate.sh complete    <n_cases>  <case_dir>...      # multi-sim completeness / dropped-case guard: each case converged on records newer than its run (+ its residualfloor record unless transient; COMPLETEQUASI WARNs a counted quasi-steady plateau: floor FAIL, residuals no longer falling, named QoI plateau; COMPLETEQOI WARNs a record that judged the gate's own pick) (cosolver)
#   gate.sh plancheck   <manifest.json>               # PLAN completeness + MODE-E campaign rows + study-record rows TOOLS/CAMPCONTRACT/MESHFID/CAMPSTOPFID/HANDOFFSEQ (architect)
#   gate.sh campaigncheck <manifest.json>             # CAMPAIGN provenance + CAMPDBMIN/CAMPBOUNDS/CAMPPHASES/MESHFINAL against results_db.jsonl; a row another row `supersedes` is never the best, a confirmation or the final check (worker/judge)
#   gate.sh campaigncheck <manifest.json> --running   # WHILE the campaign runs: campaign_lib.campaign_health rows HEALTH* (records, anchor, held-out, failures, bounds, fidelity) (lead/worker/judge)
#   gate.sh deliverable <manifest.json> [posted_text] # compare-vs-reference deliverable completeness + VERDICTS/JUDGECHECKS from verdicts/ + SKILLREAD (a WARN: the read records are self-reported) (analyst self-runs; cosolver re-runs)
#   gate.sh reportcheck <deliverable_text> <manifest.json>  # POSTED write-up vs manifest: each results table `gate.sh render` prints, pasted, equals what render prints now (TABLE; the #100/#107 confabulation net; no number outside them is read) + IDENTCLAIM vs identifiability_verdict.json + REPORTCAMP: a campaign's rendered result block vs the record
#   Study-record rows (TOOLS CAMPCONTRACT MESHFID CAMPSTOPFID HANDOFFSEQ CAMPDBMIN CAMPBOUNDS CAMPPHASES MESHFINAL VERDICTS JUDGECHECKS IDENTCLAIM REPORTCAMP) read the files docs/STUDY_RECORD_SPEC.md names NEXT TO THE MANIFEST; a gate that cannot find a file says so — STATE.json is for agents, gates read the artifacts.
#   gate.sh repaircheck <case_dir> [manifest.json]    # ENFORCE the FoamAgent-consult: a blocked/failed solve must carry foamagent_repair.json proving review was consulted w/ the full trio BEFORE escalating (provenance-aware) (worker self-runs; judge re-runs)
#   gate.sh render     <manifest.json>                # GENERATE the results tables (reattachment/convergence/reference; a campaign's result block) FROM the manifest — numbers looked up, never hand-typed (Phase 2 anti-confabulation)
#
# Domain-agnostic discipline (ledger -> run-your-gate -> fix FAILs -> parent re-verifies)
# lives in agents/prompts/shared/task_adherence.aa.j2; the CHECKS below are CFD-specific.

set -uo pipefail

# --- English -> OF-10 RAS model name map (closes the "base k-omega -> kOmegaSST" failure) ---
map_model() {
  # normalize: lowercase, strip spaces/dashes/underscores, then drop a leading "base"
  # ("base X" is the standard/base variant of X — same OF-10 model as "X")
  local m; m=$(echo "$1" | tr '[:upper:]' '[:lower:]' | tr -d ' -_'); m=${m#base}
  case "$m" in
    komega|wilcoxkomega|standardkomega|wilcox)   echo kOmega ;;
    komegasst|sst|kwsst)                          echo kOmegaSST ;;
    kepsilon|standardkepsilon|ke)                 echo kEpsilon ;;
    realizablekepsilon|realizableke)              echo realizableKE ;;
    rngkepsilon|rngke)                            echo RNGkEpsilon ;;
    spalartallmaras|sa|spalart|spalartalmaras)    echo SpalartAllmaras ;;
    # LES SGS models (momentumTransport simulationType LES): mapped so a LES request is gated, not silently UNKNOWN
    wale)                                         echo WALE ;;
    smagorinsky|smag)                             echo Smagorinsky ;;
    keqn|onekeqn|kequation)                       echo kEqn ;;
    dynamickeqn)                                  echo dynamicKEqn ;;
    # RSM / second-moment closures
    lrr)                                          echo LRR ;;
    ssg)                                          echo SSG ;;
    *) echo "UNKNOWN:$1" ;;
  esac
}

pass=0; fail=0; warn=0
ROWS=()   # assigned, not just declared: under set -u an unassigned array is "unbound" and the summary crashed
GATE_CASE=""   # the case folder a mode that takes flags parsed (meshcheck, operatingpoint): THE RECORD goes there, not to $1
GATE_REC_EXTRA=""   # a JSON object a mode adds to THE RECORD (converged: the file and column it judged)
row() { # row NAME PASS|FAIL|WARN|N/A|INFO "detail"
  ROWS+=("$1|$2|$3")
  printf "  %-12s %-4s %s\n" "$1" "$2" "$3"
  [ "$2" = FAIL ] && fail=$((fail+1)); [ "$2" = PASS ] && pass=$((pass+1)); [ "$2" = WARN ] && warn=$((warn+1)); return 0
}

# Every embedded Python check runs through py(). Each block reports problems as rows and exits 0, so a nonzero
# exit is a CRASH: its rows never print. Without this the gate summed whatever rows were left and printed PASS —
# an IndentationError in one block once produced ">>> GATE PASS (0 checks)". The crash is recorded here (the
# block runs inside $(...), so a file, not a variable) and becomes a GATECRASH FAIL row in the summary.
GATE_CRASHES="$(mktemp 2>/dev/null || mktemp ./.gate_crashes.XXXXXX)" || { echo "gate.sh: cannot create a temp file (TMPDIR and cwd unwritable), so a crashed check could not be detected — refusing to run"; exit 1; }
trap 'rm -f "$GATE_CRASHES"' EXIT
py() {
  python3 "$@"; local rc=$?
  [ "$rc" -ne 0 ] && printf '%s exited %s\n' "${FUNCNAME[1]:-gate}" "$rc" >> "$GATE_CRASHES"
  return "$rc"
}

_find_lib() { # _find_lib <name.py> [file_in_study]: the study's own tools/ first (next to the file being checked), then
  # beside this gate, a skill dir beside it, the source tree, the installed skills. Never a broad search of the parent
  # directory: on a cluster that finds another study's tools/ and validates against stale code.
  local n="$1" f="${2:-}" d c s; d="$(dirname "$0")"
  if [ -n "$f" ]; then s="$(cd "$(dirname "$f")" 2>/dev/null && pwd)"
    for c in "$s/tools/$n" "$s/../tools/$n" "$s/../../tools/$n"; do [ -f "$c" ] && { echo "$c"; return 0; }; done; fi
  for c in "$d/$n" "$d"/*/"$n" "$d/../tools/$n" "$d"/../../_common/*/"$n" "$d"/../../_common/cfd/*/"$n" "$d"/../*/cfd-*/"$n"; do [ -f "$c" ] && { echo "$c"; return 0; }; done
  find /workspace/sciencehands_overlay/skills /workspace/skills /tmp/sciencehands -name "$n" 2>/dev/null | head -1
}

check_case() {
  local D="$1" REQMODEL="$2"
  echo "### gate.sh case: $D  (requested model: $REQMODEL)"
  [ -d "$D" ] || { row CASE FAIL "dir not found: $D"; return 9; }
  local CD="$D/system/controlDict" MT="$D/constant/momentumTransport" \
        PP="$D/constant/physicalProperties" FV="$D/system/fvSolution" \
        BND="$D/constant/polyMesh/boundary"

  # 1) MODEL match — the #1 observed failure
  local exp got; exp=$(map_model "$REQMODEL")
  got=$(grep -oE 'model[[:space:]]+[A-Za-z]+' "$MT" 2>/dev/null | awk '{print $2}' | head -1)
  if [ -z "$exp" ] || [ "${exp#UNKNOWN}" != "$exp" ]; then row MODEL WARN "cannot map requested '$REQMODEL' to an OF-10 name; verify manually (staged=$got)"
  elif [ "$got" = "$exp" ]; then row MODEL PASS "staged $got == requested $exp"
  else row MODEL FAIL "task asked $exp but staged $got — fix constant/momentumTransport"; fi

  # 2) LIBS — every function-object libs must be a quoted "lib*.so" (the #56 FATAL).
  #    ACCEPT digits/underscores in the name (libkOmega2.so) and an optional path prefix
  #    (custom wmake libs are staged case-relative, e.g. "customModels/Foo/libFoo.so" —
  #    the form cfd-code-modify/cfd-experiment prescribe). Still REJECT the real bad forms:
  #    bare word (fieldFunctionObjects) and quoted registry name ("fieldFunctionObjects").
  local badlibs; badlibs=$(grep -nE 'libs[[:space:]]*\(' "$CD" 2>/dev/null \
        | grep -vE 'libs[[:space:]]*\(\s*("([A-Za-z0-9_./-]+/)?lib[A-Za-z0-9_]+\.so"\s*)+\)\s*;' || true)
  if [ -z "$badlibs" ]; then row LIBS PASS "all libs are quoted \"lib*.so\" (path-qualified/custom libs OK)"
  else row LIBS FAIL "bare-word or unquoted libs (must be a quoted \"lib*.so\", e.g. \"libforces.so\" or \"customModels/X/libX.so\"): $(echo "$badlibs" | tr '\n' ' ')"; fi

  # 3) TRANSPORT/THERMO model present — REGIME-AWARE (the #58/#63 setup FATAL, generalized past incompressible).
  #    Incompressible (simpleFoam/pimpleFoam/...) needs a `viscosityModel`; a COMPRESSIBLE/thermal solver
  #    (rho*/buoyant*/sonic*/cht*) uses `thermoType` in thermophysicalProperties (NO viscosityModel — the old
  #    check wrongly FAILed those); multiphase carries per-phase transport. Regime read from the solver.
  local app TP TRP; app=$(grep -oE 'application[[:space:]]+[A-Za-z]+' "$CD" 2>/dev/null | awk '{print $2}' | head -1)
  TP="$D/constant/thermophysicalProperties"; TRP="$D/constant/transportProperties"
  if echo "$app" | grep -qiE 'rho|buoyant|sonic|compressible|chtmultiregion|reacting'; then
    if grep -q 'thermoType' "$TP" 2>/dev/null; then row THERMOMODEL PASS "compressible/thermal ($app): thermophysicalProperties has thermoType"
    else row THERMOMODEL FAIL "compressible/thermal solver ($app) needs constant/thermophysicalProperties with 'thermoType' (not viscosityModel) — missing => FATAL"; fi
  elif echo "$app" | grep -qiE 'inter|multiphase|twophase|vof'; then
    if grep -qE 'transportModel|viscosityModel|phases|nu[[:space:]]' "$TRP" 2>/dev/null; then row TRANSPORTMODEL PASS "multiphase ($app): per-phase transportProperties present"
    else row TRANSPORTMODEL WARN "multiphase ($app): verify per-phase transportProperties (phases + per-phase nu/rho) manually"; fi
  else
    if grep -q 'viscosityModel' "$PP" 2>/dev/null || grep -q 'viscosityModel' "$TRP" 2>/dev/null; then row VISCMODEL PASS "incompressible ($app): viscosityModel present"
    else row VISCMODEL FAIL "incompressible solver ($app) missing 'viscosityModel' in physicalProperties/transportProperties -> 'keyword viscosityModel is undefined' FATAL"; fi
  fi

  # 4) residualControl present + reachable (feeds the convergence dual gate). A target looser than the floor
  # `residualfloor` holds p and U to (1e-3) stops the run before it: the stock tutorial's `p 1e-2` stopped pitzDaily at
  # 287 iterations with p at 1.3e-3, so residualfloor FAILed it and `complete` refused it after the full run.
  if grep -q 'residualControl' "$FV" 2>/dev/null; then
    local rcb pval f v loose=""; rcb=$(sed -n '/residualControl/,/}/p' "$FV" 2>/dev/null)
    pval=$(printf '%s\n' "$rcb" | grep -oE '\bp\b[[:space:]]+[0-9.eE+-]+' | awk '{print $2}' | head -1)
    for f in p p_rgh U; do
      v=$(printf '%s\n' "$rcb" | grep -oE "\\b$f\\b[[:space:]]+[0-9.eE+-]+" | awk '{print $2}' | head -1)
      [ -n "$v" ] && awk "BEGIN{exit !($v+0 > 1e-3)}" && loose="$loose $f=$v"
    done
    if [ -n "$loose" ]; then
      row RESIDCTRL FAIL "residualControl looser than the 1e-3 floor residualfloor holds p and U to:$loose — the run stops before that floor (the stock tutorial's p 1e-2 stopped at 1.3e-3), and residualfloor and complete then refuse it; set p about 1e-5 (cfd-case-setup A7) and U no looser than 1e-3"
    elif [ -n "$pval" ] && awk "BEGIN{exit !($pval+0 < 1e-5)}"; then
      row RESIDCTRL WARN "p residualControl=$pval is strict (<1e-5) — may grind to endTime; ~1e-5 is the reachable floor"
    else row RESIDCTRL PASS "residualControl present (p=${pval:-?})"; fi
  else row RESIDCTRL FAIL "fvSolution has no residualControl — solver cannot early-stop / dual gate cannot use it"; fi

  # 5) Per-patch BC coverage — every boundary patch has a boundaryField in every 0/ field
  if [ -f "$BND" ]; then
    local patches; patches=$(awk '/^[[:space:]]*\(/{f=1;next} /^[[:space:]]*\)/{f=0} f && /^[[:space:]]*[A-Za-z][A-Za-z0-9_]*[[:space:]]*$/{gsub(/[[:space:]]/,"");print}' "$BND" 2>/dev/null | head -40)
    local miss=""
    for f in "$D"/0/*; do [ -f "$f" ] || continue
      case "$(basename "$f")" in uniform) continue;; esac
      for p in $patches; do grep -qE "^[[:space:]]*$p([[:space:]]|$|\{)" "$f" || miss="$miss $(basename "$f"):$p"; done
    done
    if [ -z "$miss" ]; then row PATCHBC PASS "every patch has a BC in every 0/ field"
    else row PATCHBC FAIL "missing boundaryField(s):$miss"; fi
  else row PATCHBC WARN "no constant/polyMesh/boundary — cannot check patch coverage"; fi

  # 6) QoI FO patches exist in the mesh boundary
  if [ -f "$BND" ] && [ -f "$CD" ]; then
    local fopatches; fopatches=$(grep -oE 'patches[[:space:]]*\([^)]*' "$CD" 2>/dev/null | grep -oE '[A-Za-z0-9_]+' | grep -vxE 'patches' | sort -u)
    local badfo=""
    for p in $fopatches; do grep -qE "\b$p\b" "$BND" || badfo="$badfo $p"; done
    [ -z "$badfo" ] && row QOIPATCH PASS "FO patches exist in boundary" || row QOIPATCH FAIL "FO points at non-existent patch(es):$badfo (FATALs the run)"
  fi

  # 7) Cyclic separation SIGN — catches the "distance ... is 2*Lx" transform FATAL STATICALLY (before the dry-run)
  if [ -f "$BND" ] && grep -q 'transformType' "$BND" 2>/dev/null; then
    local ix; ix=$(sed -n '/inlet/,/separation/p' "$BND" 2>/dev/null | grep separation | head -1 | grep -oE '\(-?[0-9.]+' | tr -d '(')
    if [ -n "$ix" ] && awk "BEGIN{exit !($ix+0 > 0)}"; then
      row CYCLIC FAIL "inlet separation x=$ix is POSITIVE — a streamwise-periodic inlet must be -Lx (proven: inlet (-Lx 0 0), outlet (+Lx 0 0)); FLIP the sign, else the run FATALs 'distance ... is 2*Lx'"
    elif [ -n "$ix" ]; then row CYCLIC PASS "inlet separation x=$ix (negative — correct convention)"
    else row CYCLIC WARN "cyclic translational present but couldn't parse inlet separation — verify inlet=-Lx"; fi
  fi

  # --- POST-PROCESSING SETUP checks (generalizable; catch a setup fault that yields an EMPTY/degenerate QoI).
  #     The sign-reconciliation logic itself is NOT gated (it runs in Python on written values — see cfd-postprocess). ---

  # 9) WALLPATCH — a wall-QoI FO (wallShearStress/yPlus) or the surfaces sampler names a patch that is NOT type 'wall'
  #    => the FO silently skips it (empty output). (Complements QOIPATCH, which only checks existence, not type.)
  if [ -f "$CD" ] && [ -f "$BND" ] && grep -qE 'type[[:space:]]+(wallShearStress|yPlus|surfaces)' "$CD" 2>/dev/null; then
    local wqp; wqp=$(grep -oE 'patches[[:space:]]*\([^)]*' "$CD" 2>/dev/null | grep -oE '[A-Za-z0-9_]+' | grep -vxE 'patches' | sort -u)
    local badwp=""
    for p in $wqp; do
      local ptype; ptype=$(sed -n "/^[[:space:]]*$p[[:space:]]*$/,/}/p" "$BND" 2>/dev/null | grep -E '^[[:space:]]*type' | head -1 | awk '{print $2}' | tr -d ';')
      [ -n "$ptype" ] && [ "$ptype" != "wall" ] && badwp="$badwp $p($ptype)"
    done
    [ -z "$badwp" ] && row WALLPATCH PASS "wall-QoI/sampler patches are type wall" || row WALLPATCH FAIL "wall-QoI patch not type 'wall':$badwp — wallShearStress/yPlus SILENTLY skip non-wall patches (empty QoI)"
  fi

  # 10) SAMPLEFMT — a 'surfaces' sampler must use a valid OF-10 surfaceFormat; 'csv' is NOT supported for surfaces (writer fails)
  if [ -f "$CD" ] && grep -qE 'type[[:space:]]+surfaces' "$CD" 2>/dev/null; then
    local sfmt; sfmt=$(grep -oE 'surfaceFormat[[:space:]]+[A-Za-z]+' "$CD" 2>/dev/null | head -1 | awk '{print $2}')
    if echo "$sfmt" | grep -qxE 'raw|vtk|ensight|foam|none'; then row SAMPLEFMT PASS "surfaceFormat=$sfmt (valid OF-10)"
    else row SAMPLEFMT FAIL "surfaceFormat='$sfmt' invalid for OF-10 'surfaces' (csv is unsupported — use raw); writer fails to construct -> no output"; fi
  fi

  # 11) CPKEYS — a 'pressure' FO needs BOTH calcTotal & calcCoeff (OF-10 required bools; the ESI 'mode staticCoeff' string FATALs);
  #     incompressible (kinematic p) needs 'rho rhoInf' to scale p->Pa or Cp is off by rho.
  if [ -f "$CD" ] && grep -qE 'type[[:space:]]+pressure' "$CD" 2>/dev/null; then
    local cperr=""
    grep -qE '\bcalcTotal\b' "$CD" || cperr="$cperr missing-calcTotal"
    grep -qE '\bcalcCoeff\b' "$CD" || cperr="$cperr missing-calcCoeff"
    grep -qE '\bmode[[:space:]]+(static|total|staticCoeff|totalCoeff)\b' "$CD" 2>/dev/null && cperr="$cperr ESI-mode-key(OF-10-FATAL)"
    if grep -q 'viscosityModel' "$PP" 2>/dev/null && grep -qE '\bcalcCoeff[[:space:]]+(yes|true|on)\b' "$CD" 2>/dev/null; then
      grep -qE '\brho[[:space:]]+rhoInf\b' "$CD" 2>/dev/null || cperr="$cperr incompressible-needs-rho-rhoInf"
    fi
    [ -z "$cperr" ] && row CPKEYS PASS "pressure FO has calcTotal+calcCoeff (+rho rhoInf if incompressible)" || row CPKEYS FAIL "pressure FO:$cperr — OF-10 fatals without both bools / on the ESI 'mode' key"
  fi

  # 12) FOAMHEADER — every OF dict/field MUST open with a FoamFile{} block. A bare dict (e.g. a decomposeParDict
  #     written as just "numberOfSubdomains 4; method scotch;") FATALs at line 1 → decomposePar fails → MPI_ABORT
  #     (the #161 crash — which a SERIAL dry-run never caught). Scan system/ + the key constant dicts + 0/ fields.
  local badhdr=""
  for f in "$D"/system/* "$D"/constant/physicalProperties "$D"/constant/transportProperties "$D"/constant/momentumTransport "$D"/constant/turbulenceProperties "$D"/0/*; do
    [ -f "$f" ] || continue
    case "$f" in *.gz) continue;; esac
    head -25 "$f" 2>/dev/null | grep -q 'FoamFile' || badhdr="$badhdr $(basename "$(dirname "$f")")/$(basename "$f")"
  done
  [ -z "$badhdr" ] && row FOAMHEADER PASS "all scanned dicts/fields carry a FoamFile{} header" || row FOAMHEADER FAIL "missing FoamFile{} header — FATALs at line 1 (the #161 decomposeParDict crash: a bare 'numberOfSubdomains 4;' → decomposePar FATAL → MPI_ABORT):$badhdr. Every OF dict/field must open with FoamFile{version;format;class;object;}."

  # 8) CHURN GUARD (mechanical) — the prose "<=3 resubmits" was ignored (12 dry-runs); count gate runs per case.
  #    Only the runs of the last 60 minutes (a task's time box) count: a case re-gated by several tasks over hours is
  #    not churning (a never-reset counter FAILed one in a 12-hour run). $D/.gate_runs holds one UTC epoch per line,
  #    older lines are dropped; the old single-count file (a small integer, not a recent epoch) counts as no runs.
  local NOW RECENT CNT; NOW=$(date -u +%s)
  RECENT=$(awk -v now="$NOW" '$1 ~ /^[0-9]+$/ && $1+0 > now-3600' "$D/.gate_runs" 2>/dev/null)
  CNT=$(( $(printf '%s' "$RECENT" | grep -c .) + 1 )); printf '%s\n' $RECENT "$NOW" > "$D/.gate_runs" 2>/dev/null
  if [ "$CNT" -gt 8 ]; then row CHURN FAIL "this case gated $CNT times in the last 60 minutes (>8) — you are CHURNING; STOP and return status partial or failed with the diagnosis, do NOT resubmit again"; fi

  # verdict.json
  { printf '{"case":"%s","requested_model":"%s","pass":%d,"fail":%d,"rows":[' "$D" "$REQMODEL" "$pass" "$fail"
    local first=1; for r in "${ROWS[@]}"; do IFS='|' read -r n s d <<<"$r"
      [ $first -eq 1 ] || printf ','; first=0
      printf '{"check":"%s","status":"%s","detail":"%s"}' "$n" "$s" "$(echo "$d"|sed 's/"/\\"/g')"; done
    printf ']}\n'; } > "$D/verdict.json" 2>/dev/null
}

_qoi_history() { # the QoI history `converged` judges: the newest wallShearStress.dat, else the newest
  # non-residual .dat, never a post-processing snapshot. `<solver> -postProcess -func … -latestTime` (cfd-postprocess)
  # writes a file in a folder named after the one time it holds; judging it, or dating the record against it, undid
  # a passed plateau.
  # A run-time file holds the times after its folder's (the start time), so a sparse one is still judged and FAILs.
  local f
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    awk -v d="$(basename "$(dirname "$f")")" '!/^[[:space:]]*(#|$)/{t[$1]=1}
      END{n=0; for (k in t) {n++; one=k}; exit !(n == 1 && one + 0 == d + 0)}' "$f" 2>/dev/null && continue
    printf '%s' "$f"; return 0
  done < <(ls -t "$1"/postProcessing/*/*/wallShearStress.dat 2>/dev/null
           ls -t "$1"/postProcessing/*/*/*.dat 2>/dev/null | grep -viE 'residual')
  # only snapshots: the newest file as before, so `converged` names the sparse file it found
  f=$(ls -t "$1"/postProcessing/*/*/wallShearStress.dat 2>/dev/null | head -1)
  [ -z "$f" ] && f=$(ls -t "$1"/postProcessing/*/*/*.dat 2>/dev/null | grep -viE 'residual' | head -1)
  printf '%s' "$f"
}

_steady_converged() { # the log whose "solution converged" line `complete` may count, or nothing. Only the case's
  # LATEST solve counts: the newest log.* that started a time loop (a -postProcess run, a utility, or a wrapper that
  # echoes the solver's tail never prints "Starting time loop"), and its converged line must follow its own last
  # "Starting time loop", so neither an earlier solver's log nor an earlier run appended to this one stands in for it.
  local D="$1" f newest=""
  for f in "$D"/log.*; do
    [ -f "$f" ] && grep -q 'Starting time loop' "$f" 2>/dev/null || continue
    { [ -z "$newest" ] || [ "$f" -nt "$newest" ]; } && newest="$f"
  done
  [ -n "$newest" ] || return 1
  awk '/Starting time loop/ {c = 0} tolower($0) ~ /solution converged in [0-9]+/ {c = 1} END {exit !c}' "$newest" \
    && printf '%s' "$(basename "$newest")"
}

_record() { # _record <verdict_<mode>.json>: "<status>|<judged file>|<named>|<first FAIL row's detail>" of a gate's record,
  # or nothing. <named>: true or false from a `converged` record, empty in one written before the gate kept it.
  python3 -c 'import json, sys
d = json.load(open(sys.argv[1])); f = [r.get("detail", "") for r in d.get("rows", []) if r.get("status") == "FAIL"]
j = d.get("judged") or {}
print("%s|%s|%s|%s" % (d.get("status", ""), j.get("file", ""), str(j["named"]).lower() if "named" in j else "", (f[0] if f else "")[:200]))' "$1" 2>/dev/null
}

_resid_falling() { # _resid_falling <verdict_residualfloor.json> <solver log>: why the residuals that record FAILed are
  # not a quasi-steady plateau, or nothing when they are. The fields judged are the ones its RESIDFLOOR FAIL row names
  # (degenerate components already excluded), at its floor argument (else 1e-3). A plateau is every one of them above
  # the floor and no longer falling: over the last 20 % of its solves (at least 40) the log of the residual is fitted by
  # a line, and a trend that would reach the floor within another run as long is still falling. RESIDPLATEAU (a 10x
  # fall within its last 20 solves) passes a slow steady descent. A FAIL that names no field (no residuals read) or a
  # field under the floor (it FAILed on a drop under 100x, e.g. a restart from converged fields) is no plateau either.
  python3 - "$1" "$2" <<'PY' 2>/dev/null || echo "the residual record or the solver log could not be read"
import json, math, re, sys
rec = json.load(open(sys.argv[1])); a = rec.get("args", [])
try: floor = float(a[1]) if len(a) > 1 else 1e-3
except ValueError: floor = 1e-3
det = next((r.get("detail", "") for r in rec.get("rows", []) if r.get("check") == "RESIDFLOOR" and r.get("status") == "FAIL"), "")
failed = re.findall(r"(\w+)\(final=", det)
s = {}
for m in re.finditer(r"Solving for (\w+),\s*Initial residual\s*=\s*([0-9.eE+\-]+)", open(sys.argv[2], errors="replace").read()):
    try: s.setdefault(m.group(1), []).append(float(m.group(2)))
    except ValueError: pass
if not failed: print("its FAIL names no residual field (none was read), so there is no plateau to judge"); sys.exit()
for f in failed:
    v = s.get(f, []); n = len(v); k = max(40, n // 5)
    if not v: print("%s is not in the solver log" % f); break
    if v[-1] < floor: print("%s is under the %.0e floor and FAILed on its drop, not a plateau above it" % (f, floor)); break
    if n < k: print("%s has only %d residuals, too few to tell flat from falling" % (f, n)); break
    t = [math.log(max(x, 1e-300)) for x in v[-k:]]; xm = (k - 1) / 2.0; ym = sum(t) / k
    b = sum((i - xm) * (y - ym) for i, y in enumerate(t)) / sum((i - xm) ** 2 for i in range(k)); end = ym + b * xm
    if b < 0 and (end - math.log(floor)) / -b <= n:
        print("%s is still falling (%.2g, the %.0e floor about %d solves away at its trend over the last %d)" % (f, math.exp(end), floor, max(0, (end - math.log(floor)) / -b), k)); break
PY
}

_newer() { # _newer <record> <file>...: the first of the files written after the record (empty names skipped), else exit 1
  local r="$1" f; shift
  for f in "$@"; do [ -n "$f" ] && [ "$f" -nt "$r" ] && { printf '%s' "$f"; return 0; }; done
  return 1
}

_transient() { # true when the case is TIME-ACCURATE: system/fvSchemes ddtSchemes names a time scheme, not steadyState
  # (nor localEuler, the local-time-step pseudo-transient a steady solve uses). Comments are stripped and a `bounded`
  # prefix read through; with `default none`, transient when any per-term entry is. No fvSchemes: false.
  [ -f "$1/system/fvSchemes" ] || return 1
  local s; s=$(py - "$1/system/fvSchemes" <<'PY'
import re, sys
t = re.sub(r"/\*.*?\*/|//[^\n]*", "", open(sys.argv[1], errors="replace").read(), flags=re.S)
m = re.search(r"\bddtSchemes\s*\{([^{}]*)\}", t)
entries = dict(re.findall(r"(\S+)\s+([^;]+);", m.group(1))) if m else {}
def scheme(v):
    w = v.split(); return w[1] if w[0] == "bounded" and len(w) > 1 else w[0]
d = scheme(entries["default"]) if "default" in entries else "none"
used = [scheme(v) for k, v in entries.items() if k != "default"] if d == "none" else [d]
print("transient" if any(x not in ("steadyState", "localEuler") for x in used) else "steady")
PY
)
  [ "$s" = transient ]
}

check_complete() { # completeness / dropped-case guard
  local n="$1"; shift; local dirs=("$@")
  echo "### gate.sh complete: expected $n cases, given ${#dirs[@]}"
  local conv=0 nq=0 noresid="" picked="" quasi=""
  for D in "${dirs[@]}"; do
    # converged = the steady-solver residualControl line from the latest solve (_steady_converged, the steady fast
    # path; simpleFoam-only), OR the record `gate.sh converged` writes (verdict_converged.json, status PASS: the QoI
    # plateau), OR for a TRANSIENT case (_transient) the record `gate.sh stationary` writes (verdict_stationary.json,
    # status PASS: an unsteady QoI never plateaus, it settles to a stationary mean). A record is stale, and not counted,
    # when a file it rests on was written after it: the history it judged (the file verdict_converged.json names; the
    # forceCoeffs history), the newest QoI history (_qoi_history: a `startFrom latestTime` continuation writes a new
    # postProcessing/<FO>/<time>/ folder, and a derived table nobody regenerates never changes) or the solver log.
    # AND the residual half of the dual gate (cfd-convergence Step 7): a case whose verdict_residualfloor.json FAILs is
    # NOT converged on either steady path. One exception, counted but listed in COMPLETEQUASI (a WARN row): a quasi-steady
    # plateau (residuals flat above the floor by design), when no core residual is still falling (_resid_falling) and the
    # case was counted from a `converged` record on the named QoI's table. The gate cannot tell it from a stall, so the reader of
    # the row decides. The residualControl fast path never qualifies: a run that met its residualControl targets (1e-3
    # or tighter, RESIDCTRL) did not stay at O(0.1-1). A residual record older than the solver log judged an earlier
    # run: stale, not counted, PASS or FAIL. Exempt: every TRANSIENT case, whose per-step initial residuals measure each
    # step's change, not convergence. No residual record is a WARN row (COMPLETERESID); a case counted from a `converged`
    # record that judged a series the gate picked, not the named QoI's table, is listed in COMPLETEQOI (a WARN row).
    local b rec="$D/verdict_converged.json" srec="$D/verdict_stationary.json" dat steady why st jf nm rst rdet log new
    local unst="" pick="" named="" lv fall
    b="$(basename "$D")"; steady="$(_steady_converged "$D")"; log="$(_solver_log "$D")"; _transient "$D" && unst=1
    if [ -n "$steady" ]; then why="steady residualControl, $steady"
    elif [ -n "$unst" ] && [ "$(_record "$srec" | cut -d'|' -f1)" = PASS ]; then
      dat=$(ls -t "$D"/postProcessing/*/*/forceCoeffs*.dat 2>/dev/null | head -1)
      if [ -z "$dat" ]; then echo "  $b: NOT converged (verdict_stationary.json says PASS, but the forceCoeffs history it judged is gone — re-run gate.sh stationary <case>)"; continue; fi
      if new=$(_newer "$srec" "$dat" "$log"); then echo "  $b: NOT converged (verdict_stationary.json is older than $(basename "$new"): the run changed after the gate judged it — re-run gate.sh stationary <case>)"; continue; fi
      why="verdict_stationary.json: the unsteady QoI is stationary"
    else
      IFS='|' read -r st jf nm _ <<<"$(_record "$rec")"
      if [ "$st" != PASS ]; then echo "  $b: NOT converged (no residualControl line from the latest solve and no PASS verdict_converged.json$([ -n "$unst" ] && echo ' or verdict_stationary.json') — run gate.sh converged <case> <tol%> <window> <qoi_table> [<col>] on the named QoI (an unsteady run: gate.sh stationary <case>), which writes it)"; continue; fi
      if [ -n "$jf" ]; then case "$jf" in /*) dat="$jf";; *) dat="$D/$jf";; esac; [ -f "$dat" ] || dat=""
      else dat="$(_qoi_history "$D")"; fi
      if [ -z "$dat" ]; then echo "  $b: NOT converged (verdict_converged.json says PASS, but the QoI history it judged is gone — re-run gate.sh converged <case>)"; continue; fi
      if new=$(_newer "$rec" "$dat" "$(_qoi_history "$D")" "$log"); then echo "  $b: NOT converged (verdict_converged.json is older than $(basename "$new"): the run changed after the gate judged it — regenerate a derived QoI table, then re-run gate.sh converged <case>)"; continue; fi
      why="verdict_converged.json: the QoI plateau passed"; if [ "$nm" = true ]; then named=1; else pick=1; fi
    fi
    if [ -n "$unst" ]; then why="$why; a transient run, so the residual floor does not apply"
    else
      IFS='|' read -r rst _ _ rdet <<<"$(_record "$D/verdict_residualfloor.json")"
      fall=""
      if [ "$rst" = FAIL ] && [ -n "$named" ]; then
        if [ -n "$log" ]; then fall="$(_resid_falling "$D/verdict_residualfloor.json" "$log")"; else fall="no solver log"; fi
      fi
      if [ -n "$rst" ] && new=$(_newer "$D/verdict_residualfloor.json" "$log"); then
        echo "  $b: NOT converged ($why, but verdict_residualfloor.json ($rst) is older than $(basename "$new"): stale, it judged an earlier state of the run — re-run gate.sh residualfloor <case>)"; continue
      elif [ "$rst" = FAIL ] && [ -n "$named" ] && [ -z "$fall" ]; then
        lv="${rdet#*floor: }"; quasi="$quasi $b [${lv%% — *}]"; nq=$((nq+1))
        conv=$((conv+1)); echo "  $b: counted as QUASI-STEADY, not converged ($why; verdict_residualfloor.json FAILs, but no core residual is still falling: COMPLETEQUASI)"; continue
      elif [ "$rst" = FAIL ]; then
        echo "  $b: NOT converged ($why, but verdict_residualfloor.json FAILs: ${rdet:0:160}$([ -n "$fall" ] && echo "; $fall") — the residual half of the dual gate. A plateau whose residuals stay high by design counts as QUASI-STEADY only when no core residual is still falling and gate.sh converged passed on the named QoI's table (cfd-convergence Step 7). Re-run gate.sh residualfloor <case> if the run changed since)"; continue
      elif [ -z "$rst" ]; then noresid="$noresid $b"; fi
    fi
    conv=$((conv+1)); [ -z "$pick" ] || picked="$picked $b"; echo "  $b: converged ($why)"
  done
  [ -z "$quasi" ] || row COMPLETEQUASI WARN "counted as QUASI-STEADY, not CONVERGED:$quasi — the residuals stay above the floor but have stopped falling, and the named QoI plateaued. The gate cannot tell a valid quasi-steady solution (a strong closure correction at full strength) from a stall that needs a relaxation or scheme fix: decide which from the residual levels and the run, and report each as QUASI_STEADY or QUASI_PERIODIC with its plateau value and window, never as CONVERGED (cfd-convergence Step 7)"
  [ -z "$noresid" ] || row COMPLETERESID WARN "no verdict_residualfloor.json for:$noresid — the residual half of the dual gate is not on record, so these count on their QoI alone; run gate.sh residualfloor <case> on each (cfd-convergence Step 5)"
  [ -z "$picked" ] || row COMPLETEQOI WARN "counted from a verdict_converged.json that judged a series the gate picked itself, not the named QoI's table:$picked — it may not be the QoI (min τ_x settles while the reattachment point still moves); re-run gate.sh converged <case> <tol%> <window> <qoi_table> [<col>] on each (cfd-convergence Step 6)"
  if [ "${#dirs[@]}" -eq "$n" ] && [ "$conv" -eq "$n" ]; then
    if [ "$nq" -eq 0 ]; then row COMPLETE PASS "$n/$n cases converged"
    else row COMPLETE PASS "$n/$n cases counted: $((n-nq)) converged, $nq quasi-steady (COMPLETEQUASI)"; fi; return 0
  else
    # A row, not a bare echo: the summary counts rows, and an echoed FAIL once ended in ">>> GATE PASS" with exit 0.
    row COMPLETE FAIL "requested $n, given ${#dirs[@]}, converged $conv$([ "$nq" -eq 0 ] || echo " ($nq of them quasi-steady)") — a multi-sim task needs ALL N converged (dropped-case guard)"; return 1
  fi
}

check_qoicheck() { # GENERALIZABLE integrity of an EXTRACTED QoI CSV (the mechanical half of cfd-postprocess Section D).
  # NOT a physics-shape check (no case-specific numbers) — works for Cf/Cp/any QoI/any geometry.
  # Pass the QUANTITY as the 2nd arg (cf|cp|reynolds|uv|profile|u|tke|force|cd|cl) so the exact-zero test
  # is applied correctly: >5% EXACT 0.0 is the Cf vertical-FD-collapse signature (FAIL for Cf/default),
  # but is legitimate for a profile (0 at the no-slip wall) or a signed stress (⟨u'v'⟩ crosses 0) -> WARN.
  local F="$1" role="${2:-QoI}"
  local strictzero=1
  case "$(echo "$role" | tr '[:upper:]' '[:lower:]')" in
    *cp*|*press*|*reynold*|*uu*|*uv*|*vv*|*ww*|*stress*|*profile*|*vel*|*tke*|*force*|*cd*|*cl*|*cm*) strictzero=0 ;;
    *) strictzero=1 ;;   # cf / skin-friction / unspecified default = strict (the #71 signature)
  esac
  echo "### gate.sh qoicheck: $F ($role, exact-zero test: $([ $strictzero -eq 1 ] && echo STRICT || echo relaxed))"
  [ -f "$F" ] || { echo "  QOICHECK FAIL: file not found: $F"; fail=$((fail+1)); return 9; }
  local vals; vals=$(grep -vE '^[[:space:]]*#' "$F" 2>/dev/null | awk -F'[,[:space:]]+' 'NF>=2{v=$NF; if(v ~ /^[+-]?[0-9.]/ || v ~ /[nN]a[nN]|[iI]nf/) print v}')
  local n; n=$(printf '%s\n' "$vals" | grep -c .)
  if [ "$n" -lt 5 ]; then row QOIROWS FAIL "only $n numeric rows (<5) — extraction produced ~no data (wrong patch/time/field?)"
  else row QOIROWS PASS "$n numeric rows"; fi
  if printf '%s\n' "$vals" | grep -qiE 'nan|inf'; then row QOIDEGEN FAIL "contains NaN/inf — degenerate extraction"
  elif [ "$n" -ge 1 ]; then
    local stats; stats=$(printf '%s\n' "$vals" | awk '{v=$1+0; if(NR==1){mn=mx=v} if(v<mn)mn=v; if(v>mx)mx=v; if(v==0)z++; c++} END{printf "%d %d %.10g %.10g", c, z+0, mn, mx}')
    local cnt zero mn mx; read -r cnt zero mn mx <<<"$stats"
    local zpct=0; [ "$cnt" -gt 0 ] && zpct=$(awk "BEGIN{printf \"%d\", 100*$zero/$cnt}")
    if awk "BEGIN{exit !($mn==$mx)}"; then row QOIDEGEN FAIL "all $cnt values identical ($mn) — constant/degenerate (wrong field/time/patch)"
    elif [ "$zpct" -gt 5 ] && [ "$strictzero" -eq 1 ]; then row QOIDEGEN FAIL "$zpct% of values EXACTLY 0.0 ($zero/$cnt) — degenerate (the #71 all-zero-faces signature; Cf on a curved wall)"
    elif [ "$zpct" -gt 50 ]; then row QOIDEGEN FAIL "$zpct% of values EXACTLY 0.0 ($zero/$cnt) — even for a signed/profile quantity this is missing data, not physics"
    elif [ "$zpct" -gt 5 ]; then row QOIDEGEN WARN "$zpct% exact-0.0 ($zero/$cnt) — expected for '$role' (wall point / signed-stress zero-crossing); verify it is physical, not a missing field"
    else row QOIDEGEN PASS "non-degenerate (range [$mn,$mx], ${zpct}% exact-zero)"; fi
  fi
  # SMOOTHNESS (quantity-GENERAL sawtooth net; the #114 Cf + #15 Cp cases): a MEAN CFD curve — wall Cf,
  # surface Cp, a velocity/stress profile — reverses direction only a few times; a broken extraction yields a
  # sawtooth that passes every OTHER check yet is meaningless (garbage plot, un-extractable QoI). The CAUSE
  # differs by quantity (Cf = wrong field / hand-rolled polyMesh parse; Cp on an airfoil = upper+lower surfaces
  # NOT split into two series; a profile = points not ordered along the coordinate) but the reversal FRACTION
  # catches them ALL: a physical mean curve is < ~15%, a sawtooth is ~40-50%. NOT a blanket smoothness rule —
  # the >30% threshold is high enough that a legitimately lobed mean profile (one peak + one trough) stays well
  # under it; a single physical kink (shock/corner) also does not trip it. Values sorted by the coordinate
  # first, so a merely-scrambled-but-single-valued curve is fixed by the sort and passes.
  if [ "${n:-0}" -ge 12 ]; then
    local revpct; revpct=$(grep -vE '^[[:space:]]*#' "$F" 2>/dev/null \
      | awk -F'[,[:space:]]+' 'NF>=2{print $1, $NF}' | sort -k1,1g \
      | awk '{v=$2+0; if(NR>1){d=v-p; if(NR>2 && d*pd<0)rev++; pd=d} p=v; c++} END{printf "%d",(c>2?100*rev/(c-2):0)}')
    if [ "$strictzero" -eq 1 ] && [ "${revpct:-0}" -gt 30 ]; then
      # Cf: a sawtooth is UNAMBIGUOUSLY a broken extraction (no legitimate case) -> hard FAIL (the #114 net).
      row QOISMOOTH FAIL "Cf NOT SMOOTH: ${revpct}% of points are direction-reversals (sawtooth/aliasing) — a broken wall extraction (wallShearStress internalField instead of the wall BOUNDARY field, or a hand-rolled polyMesh parse). A physical Cf reverses only a few times. Use postprocess_lib extract_cf on a wall-PATCH sample; do NOT author the extraction. (the #114 disaster)"
    elif [ "${revpct:-0}" -gt 30 ]; then
      # Cp/profiles/refs: FLAG loudly but do NOT hard-reject — the eyes (plot-review R3b) make the call, so a
      # both-surfaces reference that just needs splitting, or noisy experimental scatter, is not auto-blocked.
      row QOISMOOTH WARN "${revpct}% direction-reversals (sawtooth-HIGH) — a mean curve reverses only a few times, so this is very likely an ARTIFACT: for a surface Cp the upper+lower surfaces are plotted as ONE series (split by side / order by arc length); for a profile the points are not ordered. If it is a MODEL curve, split/re-extract with the tested primitive; the plot-review R3b + the judge's eyes make the artifact-vs-physics call (noisy experimental reference scatter can also read high)."
    elif [ "${revpct:-0}" -gt 15 ]; then
      row QOISMOOTH WARN "${revpct}% direction-reversals — higher than a clean mean curve; verify it is a genuine physical feature (shock/corner/lobe/noisy-exp), NOT an unsplit-surface or unordered-point artifact"
    else row QOISMOOTH PASS "smooth (${revpct}% direction-reversals)"; fi
  fi
  if grep -qiE '^[[:space:]]*#.*(convention|sign|kinematic|tangent|normal|Cf[[:space:]]*=|Cp[[:space:]]*=|normali|Ubar|Uref|0\.5)' "$F" 2>/dev/null; then row QOISIGN PASS "declared-convention header present"
  else row QOISIGN FAIL "no #-comment declares the sign/normalization convention — cfd-postprocess requires an auditable declared convention (OF sign, analysis sign, normalization)"; fi
}

check_plancheck() { # ARCHITECT gate: the emitted plan is COMPLETE + GROUNDED before ANY compute (the pre-flight
  # for the whole run). Reads the `plan`/`acceptance` blocks the architect wrote into run_manifest.json and
  # FAILs an incomplete/ungrounded plan (mode unset, environment unverified, open must_ask, no acceptance
  # criteria). args: <manifest.json>
  local M="$1"
  echo "### gate.sh plancheck: $M"
  [ -f "$M" ] || { row PLAN FAIL "manifest not found: $M"; return 9; }
  local out; out=$(py - "$M" <<'PY'
import sys,json,os,glob,re,ast
try: d=json.load(open(sys.argv[1]))
except Exception as e: print(f"PLANJSON|FAIL|manifest not valid JSON: {e}"); sys.exit(0)
p=d.get("plan") or {}
def emit(n,ok,m): print(f"{n}|{'PASS' if ok else 'FAIL'}|{m}")
def warn(n,m): print(f"{n}|WARN|{m}")
mode=p.get("mode"); emit("PLANMODE", mode in ("A","B","C","E"), f"mode={mode}" if mode in ("A","B","C","E") else f"mode must be A/B/C/E (got {mode!r})")
env=p.get("environment") or {}; need=[k for k in ("site","scratch","launcher") if not env.get(k)]; vb=env.get("verified_by") or []
emit("PLANENV", (not need) and bool(vb), (f"site={env.get('site')} launcher={env.get('launcher')} ({len(vb)} verified_by cmds)") if (not need and vb) else f"environment unresolved: missing {need or ['verified_by']} — never guess site facts (Foam-Agent fabricated-defaults failure)")
# --- PLANEXEC: HOW the solve will be submitted. A plan that schedules a real solve in the
# FOREGROUND on a LOGIN NODE is not a style choice: login nodes are shared infrastructure
# (centres kill the process and can suspend the account), you get a couple of cores instead
# of a whole node, the run dies with the ssh session, the allocation is never charged, and the
# AGENT is blocked babysitting the solver instead of polling a queue cheaply. Observed on
# issue #200: the plan said "foreground, no sbatch", plancheck had no row for it and PASSed
# 6/6, and the conversation hit its 9000s ceiling 34 minutes AFTER the science was finished.
_lx=str(env.get("launcher","")).lower()
_fg=any(k in _lx for k in ("foreground","login node","login-node","no sbatch","not slurm","not slurm-batch","local-only","interactive"))
_batch=any(k in _lx for k in ("sbatch","srun","mpirun","slurm_submit","array"))
_just=str(env.get("foreground_justification","")).strip()
if _fg and not _just:
    emit("PLANEXEC", False, f"launcher schedules a FOREGROUND/login-node run ({str(env.get('launcher',''))[:70]!r}) with no `environment.foreground_justification` — never synchronous compute on a login node: ALWAYS sbatch. Login nodes are shared (the centre kills it and can suspend the account), you lose the node's cores, the run dies with the ssh session, the allocation is not charged, and the agent is blocked waiting instead of polling a job_id. If this genuinely is not a solve (a <1min dry-run, a mesh check), say so in `foreground_justification`.")
elif _fg and _just:
    emit("PLANEXEC", True, f"foreground declared AND justified: {_just[:80]}")
elif _batch:
    emit("PLANEXEC", True, f"batch/parallel launcher declared: {str(env.get('launcher',''))[:60]}")
else:
    emit("PLANEXEC", False, f"launcher does not state HOW the solve is submitted ({str(env.get('launcher',''))[:60]!r}) — name the sbatch path (or justify a non-solve foreground run in `foreground_justification`)")
# --- PLANOFVER: the OpenFOAM the plan commits to. `ofcheck` already FAILs a case that does
# `module load openfoam` (a system module is the WRONG version -> invalid physics) but it runs
# on the CASE, so a PLAN could declare openfoam/8 and pass. Observed on issue #200:
# of_source="module load openfoam/8-20210316", of_verified=True ("the module exists"), PASSed.
_ofs=str(env.get("of_source","")).lower()
if "module load openfoam" in _ofs:
    emit("PLANOFVER", False, f"plan commits to a SYSTEM OpenFOAM module ({str(env.get('of_source',''))[:60]!r}) — that is the WRONG version and silently different physics. Use the site's VERIFIED OF-10 source: the active row's `of_source` in HPC_SITES.md (skill cfd-site-recon). `of_verified:true` meaning 'the module exists' is not the same as the right version.")
elif ("etc/bashrc" in _ofs) or _ofs.startswith("source "):
    emit("PLANOFVER", True, f"OF source is a verified source path: {str(env.get('of_source',''))[:60]}")
else:
    emit("PLANOFVER", False, f"of_source does not resolve to a verified OF-10 source path ({str(env.get('of_source',''))[:60]!r}) — state the site's VERIFIED source, never a system module")
# --- ENVDECL: the environment CONTRACT for code this run executes (interpreter + packages), distinct from
# PLANENV's site facts. Absent -> WARN (many tasks need only what the site ships). Malformed -> FAIL, because
# the worker cannot realise it and the declared/resolved comparison is then void.
_ip=env.get("interpreter"); _pk=env.get("packages")
if _ip is None and _pk is None:
    warn("ENVDECL","no environment.interpreter/packages declared - fine when the run needs only what the site ships; declare them when it needs a specific interpreter or package (skill environment)")
else:
    _ed=[]
    if not isinstance(_ip,dict) or not (_ip.get("module") or _ip.get("version")):
        _ed.append("environment.interpreter must name a module or a version (a site's DEFAULT python is often years behind its newest module)")
    if _pk is not None:
        if not isinstance(_pk,list): _ed.append("environment.packages must be a list")
        else:
            _bd=[x for x in _pk if not (isinstance(x,dict) and x.get("package") and x.get("version"))]
            if _bd: _ed.append(f"{len(_bd)} package entr(y/ies) lack both `package` and a PINNED `version` - 'the latest' is not a contract")
    _fb=str(env.get("fallback_policy","")).strip()
    if _fb and _fb not in ("ask","self_coded_with_known_answer_test"):
        _ed.append(f"fallback_policy {_fb!r} is not one of ask | self_coded_with_known_answer_test")
    emit("ENVDECL", not _ed, (f"interpreter={(_ip or {}).get('module') or (_ip or {}).get('version')}, {len(_pk or [])} pinned package(s), fallback={_fb or 'ask (default)'}") if not _ed else "; ".join(_ed))
# --- OVERLAYPROV: which prompt / skill / library TEXT this study ran on (installer OVERLAY_MANIFEST.json, copied by the
# architect to provenance/overlay.json). Prompts are edited in place under fixed names, so without the hashes two runs
# of "the same" arm cannot be shown to be the same, and an aa/ba comparison cannot say what it compared.
_ovp=os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])),"provenance","overlay.json")
if not os.path.isfile(_ovp):
    warn("OVERLAYPROV","no provenance/overlay.json — copy the installed OVERLAY_MANIFEST.json there at plan time, or the record cannot show which prompt and skill versions ran")
else:
    try:
        _ov=json.load(open(_ovp)); _of=_ov.get("files") or {}
        _ok=isinstance(_of,dict) and len(_of)>0 and bool(_ov.get("variation_id"))
        emit("OVERLAYPROV", _ok, (f"overlay recorded: variation {_ov.get('variation_id')}, {len(_of)} file hashes, contrib "
             f"{str((_ov.get('contrib') or {}).get('commit'))[:10]}{' (dirty tree)' if (_ov.get('contrib') or {}).get('dirty') else ''}")
             if _ok else "provenance/overlay.json lacks variation_id or file hashes")
    except Exception as e:
        emit("OVERLAYPROV", False, f"provenance/overlay.json not valid JSON: {e}")
# --- PLANSKILLS: which skills this task's steps depend on, named by the lead. A sub-agent only has a skill
# if a trigger keyword happened to appear in the brief or it read the file itself, so "which procedure did it
# follow?" is unanswerable unless somebody declares the set. Absent -> WARN; declared -> the result side shows
# whether each one was OPENED (SKILLREAD in deliverable; a WARN, as the read records are self-reported).
_sq=p.get("skills_required")
if _sq is None:
    warn("PLANSKILLS","no plan.skills_required — name the skills this task's steps depend on; trigger matching depends on the words the brief happens to use, so an undeclared set cannot be checked")
elif not isinstance(_sq,list) or not _sq:
    emit("PLANSKILLS", False, "plan.skills_required must be a non-empty list of skill names")
else:
    emit("PLANSKILLS", True, f"{len(_sq)} skill(s) declared: {[str(x) for x in _sq][:6]}")
inv=p.get("inventory") or {}; ask=inv.get("must_ask") or []
emit("PLANASK", not ask, "no open must_ask" if not ask else f"{len(ask)} open must_ask question(s) — return NEEDS_INFO, do NOT hand off an under-specified plan")
pm=p.get("physics_and_modeling") or {}
emit("PLANPHYS", bool(pm.get("turbulence") and pm.get("wall_treatment")), (f"model={pm.get('turbulence')} wall={pm.get('wall_treatment')}") if pm.get("turbulence") else "physics_and_modeling missing turbulence/wall_treatment")
eb=p.get("expected_behavior") or {}; ok_eb = eb.get("exploratory") is True or bool(eb.get("anchors"))
emit("PLANEXPECT", ok_eb, ("exploratory (no anchor)" if eb.get("exploratory") else f"{len(eb.get('anchors',[]))} grounded anchor(s)") if ok_eb else "expected_behavior: give a grounded/cited anchor OR mark exploratory:true (the converged!=correct tripwire)")
acc=d.get("acceptance") or p.get("acceptance_criteria") or []
# WELL-FORMEDNESS, not just presence: an empty {} or a bare string is an ill-formed criterion, and a
# wrong/absent gate is as deadly as none (the #150 drift). Each entry must name a quantity/criterion, and
# at least one must carry something the judge can recompute against (reference / definition / sanity bounds).
def _acc_named(a): return isinstance(a, dict) and (a.get("quantity") or a.get("criterion"))
def _acc_grounded(a): return _acc_named(a) and (a.get("reference") or a.get("reference_definition") or a.get("sanity_bounds"))
_bad=[i for i,a in enumerate(acc) if not _acc_named(a)]
_ng=sum(1 for a in acc if _acc_grounded(a))
if not acc:
    emit("PLANACCEPT", False, "NO acceptance_criteria — the judge would have nothing to recompute against (a wrong/absent gate is as deadly as none)")
elif _bad:
    emit("PLANACCEPT", False, f"{len(_bad)} acceptance entr(y/ies) at index {_bad} are empty or missing a quantity/criterion — an ill-formed criterion is a wrong gate; every entry needs a quantity/criterion, and the primary QoI needs a reference/reference_definition/sanity_bounds")
elif _ng==0:
    emit("PLANACCEPT", False, f"{len(acc)} acceptance criteria but NONE carry a reference/reference_definition/sanity_bounds — the judge has nothing concrete to recompute against; ground at least the primary QoI")
else:
    emit("PLANACCEPT", True, f"{len(acc)} pre-declared acceptance criteria ({_ng} grounded)")

# --- CAMPAIGN (MODE E) rows. CONDITIONAL: a plan with no campaign block is asked nothing.
camp=p.get("campaign")
if mode=="E" and not isinstance(camp,dict):
    emit("CAMPBLOCK", False, "mode=E (CAMPAIGN) but plan.campaign is missing — the campaign must be DESIGNED and gated before the evaluator is built, not discovered during it")
elif isinstance(camp,dict):
    # plan.campaign is PROMOTED from contracts/design.contract.json (spec §6): when the contract exists, the rows below
    # read its fields (objective.quantity, screen.identifiability, anchor.expected, failure handling by the library,
    # cost measured at BASELINE_DONE) instead of the older plan-only fields.
    _cdir=os.path.dirname(os.path.abspath(sys.argv[1])); _srx=str((p.get("environment") or {}).get("study_root") or "")
    _ct0=None
    for _cp0 in [os.path.join(_cdir,"contracts","design.contract.json")]+([os.path.join(_srx if os.path.isabs(_srx) else os.path.join(_cdir,_srx),"contracts","design.contract.json")] if _srx else []):
        if os.path.isfile(_cp0):
            try: _ct0=json.load(open(_cp0))
            except Exception: _ct0=None
            break
    if not isinstance(_ct0,dict): _ct0=None
    _cshape=_ct0 is not None or bool((camp.get("objective") or {}).get("quantity"))
    prm=camp.get("parameters") or {}
    _bad=[k for k,v in prm.items() if not isinstance(v,dict) or not v.get("bounds") or not str(v.get("source","")).strip()]
    emit("CAMPPARAM", bool(prm) and not _bad,
         f"{len(prm)} parameter(s), all with sourced bounds" if (prm and not _bad)
         else (f"parameter(s) {_bad} lack bounds or a source — an invented bound either excludes the truth or wanders somewhere unphysical" if prm else "campaign.parameters is empty — nothing to vary"))
    obj=camp.get("objective") or {}
    q=obj.get("quantities") or {}
    _has_suite = camp.get("suite") is not None
    # With a SUITE the reference lives PER CASE (each flow its own DNS value), so an
    # objective-level reference is wrong there -- demanding one would FAIL a correct
    # MIT-shape plan. normalization + source are required either way.
    _qbad=[k for k,v in q.items() if not isinstance(v,dict) or ("reference" not in v and not _has_suite) or "normalization" not in v or not str(v.get("source","")).strip()]
    _agg=obj.get("aggregate")
    if not q and _cshape:
        _co=obj if obj.get("quantity") else ((_ct0 or {}).get("objective") or {})
        _miss=[k for k in ("quantity","normalization") if not str(_co.get(k) or "").strip()]+([] if (str(_co.get("reference") or "").strip() or _has_suite) else ["reference"])
        emit("CAMPOBJ", not _miss, f"objective {_co.get('quantity')!r} from the contract: normalization + reference recorded" if not _miss
             else f"the contract's objective lacks {_miss} — an un-normalized objective, or one with no reference, cannot be judged")
    else: emit("CAMPOBJ", bool(q) and not _qbad and _agg in ("mean","rms","max"),
         f"{len(q)} quantity(ies), sourced normalization, aggregate={_agg}" if (q and not _qbad and _agg in ("mean","rms","max"))
         else (f"quantity(ies) {_qbad} missing " + ("normalization/source (a SUITE carries its reference PER CASE)" if _has_suite else "reference/normalization/source") + " — an un-normalized multi-quantity objective optimizes whichever has the biggest units" if _qbad else (f"aggregate must be mean|rms|max (got {_agg!r})" if q else "campaign.objective.quantities is empty")))
    fp=obj.get("failure_policy") or {}
    _fpok=fp.get("mode") in ("sentinel","skip","fail") and (fp.get("mode")!="sentinel" or isinstance(fp.get("value"),(int,float)))
    _cfp=camp.get("failure_policy") if camp.get("failure_policy") is not None else (_ct0 or {}).get("failure_policy")
    if not _fpok and _cshape and _cfp:
        print(f"CAMPFAIL|PASS|failed evaluations are infeasible rows, never a score (campaign_lib.run_generation); policy: {str(_cfp)[:90]}")
    else: emit("CAMPFAIL", _fpok,
         f"failure_policy={fp.get('mode')}" + (f" value={fp.get('value')}" if fp.get("mode")=="sentinel" else "") if _fpok
         else "failure_policy.mode must be sentinel|skip|fail (sentinel needs a numeric value) — at N=1000 a sentinel the search can EXPLOIT steers it INTO the failure region, because a sentinel looks like a good score")
    sp=camp.get("split") or {}
    _spok=bool(sp.get("train")) and bool(sp.get("test")) and sp.get("test_peek") is False
    _stest=any(isinstance(c,dict) and c.get("role")=="test" for c in ((camp.get("suite") or {}).get("cases") if isinstance(camp.get("suite"),dict) else (camp.get("suite") or [])) or [])
    if camp.get("split") is None and not _stest:
        print("CAMPSPLIT|N/A|no held-out cases declared: the claim is made on the training case(s); a study with held-out flows declares them (campaign.suite roles or split) and a lockbox")
    else: emit("CAMPSPLIT", _spok,
         f"train={len(sp.get('train') or [])} test={len(sp.get('test') or [])} test_peek=false" if _spok
         else "split needs non-empty train AND test plus test_peek:false — coefficients chosen with any sight of the test cases are not a result")
    idn=camp.get("identifiability") or {}
    def _rung_named(t):  # a rung of the identifiability ladder that a contract's screen.method / identifiability.individual names
        t=str(t or "").lower()
        if "morris" in t: return "morris"
        # Sobol INDICES (a sensitivity analysis), never a Sobol or QMC sampling sequence, which identifies nothing
        if re.search(r"sobol[\s_-]*(?:first|total|indic|index|s1|st\b|sensitiv|order)|saltelli", t): return "sobol"
        if "jacobian" in t or "profile_likelihood" in t or "profile likelihood" in t: return "jacobian_profile"
        if re.search(r"(?<![a-z])(oat|one[-_ ]at[-_ ]a[-_ ]time)(?![a-z])",t): return "OAT"
        return None
    _crung,_scr0,_cid=None,{},{}
    for _sx in (camp.get("screen"),(_ct0 or {}).get("screen")):      # plan.campaign's copy of the contract, then the contract
        if isinstance(_sx,dict) and not _crung:
            _ix=_sx.get("identifiability") if isinstance(_sx.get("identifiability"),dict) else {}
            _crung=_rung_named(_sx.get("method")) or _rung_named(_ix.get("individual"))
            if _crung: _scr0,_cid=_sx,_ix
    if idn.get("rung") not in ("OAT","morris","sobol","jacobian_profile") and _cshape and _crung:
        print(f"CAMPIDENT|PASS|identifiability from the contract's screen: {_scr0.get('method')} (individual {_cid.get('individual')}, joint {_cid.get('joint')}; rung {_crung})")
    else: emit("CAMPIDENT", idn.get("rung") in ("OAT","morris","sobol","jacobian_profile"),
         f"identifiability rung={idn.get('rung')} run_first={idn.get('run_first')}" if idn.get("rung") in ("OAT","morris","sobol","jacobian_profile")
         else "declare an identifiability rung (OAT|morris|sobol|jacobian_profile) — fitting non-identifiable coefficients spends a campaign to get one of many equally good answers")
    bud=camp.get("budget") or {}
    _cpe=bud.get("cost_per_eval_s")
    _budok=isinstance(_cpe,(int,float)) and _cpe>0 and bool(str(bud.get("measured_from","")).strip())
    _bl={}
    try: _bl=json.load(open(os.path.join(_cdir,"phases","baseline_result.json")))
    except Exception: _bl={}
    _sv={k:v for k,v in (_bl.items() if isinstance(_bl,dict) else []) if str(k).startswith("solve_s_") and isinstance(v,(int,float)) and v>0}
    if not _budok and _cshape and _sv:
        print(f"CAMPBUDGET|PASS|cost per evaluation measured at BASELINE_DONE (phases/baseline_result.json): {_sv}")
    else: emit("CAMPBUDGET", _budok,
         f"cost_per_eval_s={_cpe} measured_from={bud.get('measured_from')}" if _budok
         else "budget.cost_per_eval_s must be >0 AND carry measured_from — a budget derived from a GUESS is how a campaign gets killed at 60% with nothing to show (hpc-run: wall limit from MEASURED cost)")
    # CAMPSUITE: only when the campaign spans a SUITE of cases (absent => single-case campaign, asked nothing)
    st=camp.get("suite")
    if st is not None:
        _cases = st.get("cases") if isinstance(st,dict) else st
        if isinstance(st,str):
            emit("CAMPSUITE", False, f"campaign.suite is a bare path ({st!r}) — inline the case list (id/role/reference/validated_by) so plancheck can verify it; a path the gate cannot read is a suite nobody checked")
        elif not isinstance(_cases,list) or not _cases:
            emit("CAMPSUITE", False, "campaign.suite present but has no cases — phase 1 must BUILD and VALIDATE the suite before a campaign is planned over it")
        else:
            _qn=list((camp.get("objective") or {}).get("quantities") or {})
            _ids=[c.get("id") for c in _cases if isinstance(c,dict)]
            _prob=[]
            for c in _cases:
                if not isinstance(c,dict): _prob.append("non-mapping entry"); continue
                cid=c.get("id") or "<no id>"
                if not c.get("id"): _prob.append("entry with no id")
                if c.get("role") not in ("train","validation","guardrail","test"): _prob.append(f"{cid}: role must be train|validation|guardrail|test")
                if not str(c.get("validated_by","")).strip(): _prob.append(f"{cid}: no validated_by")
                if not str(c.get("base_case","")).strip(): _prob.append(f"{cid}: no base_case path (a case with a validated_by must exist somewhere — the worker cannot stage from a name)")
                _ref=c.get("reference") or {}
                _miss=[q for q in _qn if q not in _ref]
                if _miss: _prob.append(f"{cid}: no reference for {_miss}")
            if len(set(_ids))!=len(_ids): _prob.append("duplicate case ids")
            if not any((c.get("role")=="train") for c in _cases if isinstance(c,dict)): _prob.append("no train case")
            _ntr=sum(1 for c in _cases if isinstance(c,dict) and c.get("role")=="train")
            _nte=sum(1 for c in _cases if isinstance(c,dict) and c.get("role")=="test")
            emit("CAMPSUITE", not _prob,
                 f"suite of {len(_cases)} case(s): {_ntr} train / {_nte} test, each with its OWN reference and a validated_by" if not _prob
                 else f"suite not demonstrably ready — {_prob[:4]}{' ...' if len(_prob)>4 else ''}. Each flow needs its OWN reference (one shared reference across different flows is not a comparison) and a named gate verdict; a campaign over an unvalidated case is N wrong answers")
    anc=camp.get("anchor") or {}
    _atol=anc.get("tol_frac")
    _avals=[k for k in anc if k not in ("tol_frac","source")]
    _ancok=bool(_avals) and isinstance(_atol,(int,float)) and _atol>0 and bool(str(anc.get("source","")).strip())
    _aexp=anc.get("expected")
    if not _ancok and _cshape and isinstance(_aexp,(int,float)) and not isinstance(_aexp,bool) and isinstance(_atol,(int,float)) and _atol>0:
        print(f"CAMPANCHOR|PASS|contract anchor: {anc.get('quantity')} expected={_aexp} tol_frac={_atol} at {anc.get('fidelity')} (tuning_lib.py anchor-check runs it)")
    else: emit("CAMPANCHOR", _ancok,
         f"anchor on {_avals} tol_frac={_atol}" if _ancok
         else "anchor needs at least one known quantity value, a positive tol_frac, and a source — without it the evaluator cannot be verified, only believed")
# ======================= STUDY RECORD rows (docs/STUDY_RECORD_SPEC.md §8) =======================
# CONDITIONAL: a plan with no campaign block and no handoffs/ is asked nothing new except TOOLS,
# and TOOLS is a WARN when plan.environment.tools is simply absent. Files are read NEXT TO THE
# MANIFEST (STUDY_ROOT), or under plan.environment.study_root when that is an existing directory.
_mroot=os.path.dirname(os.path.abspath(sys.argv[1]))
_sr=str(env.get("study_root") or "")
_base=_sr if (_sr and os.path.isdir(_sr if os.path.isabs(_sr) else os.path.join(_mroot,_sr))) else _mroot
if _sr and not os.path.isabs(_base): _base=os.path.join(_mroot,_base)
_base=os.path.normpath(_base)
def _rel(q): return q if os.path.isabs(q) else os.path.join(_base,q)
def _load(q):
    try: return json.load(open(q))
    except Exception: return None
def _isnum(x): return isinstance(x,(int,float)) and not isinstance(x,bool)
def _same(a,b):
    if _isnum(a) and _isnum(b): return abs(a-b)<=1e-9*max(1.0,abs(a),abs(b))
    if isinstance(a,(list,tuple)) and isinstance(b,(list,tuple)): return len(a)==len(b) and all(_same(x,y) for x,y in zip(a,b))
    if isinstance(a,dict) and isinstance(b,dict): return set(a)==set(b) and all(_same(a[k],b[k]) for k in a)
    return a==b
# --- TOOLS: the toolkit is STAGED at plan time and its paths recorded; nobody searches for a tool (#208)
_tools=env.get("tools")
if _tools is None:
    warn("TOOLS","plan.environment.tools absent — stage tools/ (gate.sh postprocess_lib.py campaign_lib.py tuning_lib.py ml_lib.py case_lib.py reference/) at plan time and record the paths; an agent that has to SEARCH for a tool spends turns and finds the wrong copy (#208: a toolkit nobody had staged)")
else:
    # one nested level: cfd-plan has the architect write tools.reference = {name: path}, one entry per reference file
    def _tpaths(v):
        if isinstance(v,dict): return [str(x) for x in v.values()]
        if isinstance(v,(list,tuple)): return [str(x) for x in v]
        return [str(v)]
    if isinstance(_tools,dict): _paths=[q for v in _tools.values() for q in _tpaths(v)]
    elif isinstance(_tools,(list,tuple)): _paths=[q for v in _tools for q in _tpaths(v)]
    else: _paths=[str(_tools)]
    _missing=[]
    for _q in _paths:
        _aq=_rel(_q)
        if os.path.isdir(_aq):
            if not os.listdir(_aq): _missing.append(_q+" (empty dir)")
        elif not os.path.isfile(_aq): _missing.append(_q)
    emit("TOOLS", bool(_paths) and not _missing,
         f"{len(_paths)} staged tool path(s) present under {_base}" if (_paths and not _missing)
         else (f"plan.environment.tools lists path(s) NOT on disk next to the manifest: {_missing[:5]} — stage them before the plan is handed off; a listed-but-absent tool is a search nobody should have to run" if _paths else "plan.environment.tools is empty"))
# --- the design contract (if any) is read once for CAMPCONTRACT and CAMPSTOPFID
_cpath=os.path.join(_base,"contracts","design.contract.json")
_ct=_load(_cpath) if os.path.isfile(_cpath) else None
if _ct is not None and not isinstance(_ct,dict): _ct=None   # not an object: treated as unreadable (CAMPCONTRACT says so)
# --- CAMPCONTRACT: plan.campaign is a COPY of the contract, not a re-interpretation of it
if isinstance(camp,dict):
    if _ct is None:
        warn("CAMPCONTRACT", f"no readable contracts/design.contract.json next to the manifest — not compared; CAMPAIGN_PLANNED requires the consult's contract on disk (§6), a campaign designed in chat has nothing to match")
    else:
        _diff=[]
        _pp=camp.get("parameters") or {}; _cp=_ct.get("parameters") or {}
        if set(_pp)!=set(_cp): _diff.append(f"parameters plan={sorted(_pp)} contract={sorted(_cp)}")
        for k in sorted(set(_pp)&set(_cp)):
            b1=_pp[k].get("bounds") if isinstance(_pp[k],dict) else None
            b2=_cp[k].get("bounds") if isinstance(_cp[k],dict) else None
            if not _same(b1,b2): _diff.append(f"{k}.bounds plan={b1} contract={b2}")
        _ps=camp.get("stop_rules"); _cs=_ct.get("stop_rules") or []
        if not isinstance(_ps,list): _diff.append(f"plan.campaign.stop_rules absent (contract declares {len(_cs)})")
        else:
            _pm={str(r.get("id")):r for r in _ps if isinstance(r,dict)}; _cm={str(r.get("id")):r for r in _cs if isinstance(r,dict)}
            if set(_pm)!=set(_cm): _diff.append(f"stop rule ids plan={sorted(_pm)} contract={sorted(_cm)}")
            for rid in sorted(set(_pm)&set(_cm)):
                for key in sorted((set(_pm[rid])|set(_cm[rid]))-{"id"}):
                    if not _same(_pm[rid].get(key),_cm[rid].get(key)): _diff.append(f"{rid}.{key} plan={_pm[rid].get(key)!r} contract={_cm[rid].get(key)!r}")
        _pa=camp.get("anchor") or {}; _ca=_ct.get("anchor") or {}
        if _ca:
            _q=_ca.get("quantity"); _exp=_ca.get("expected")
            _pexp=_pa.get("expected") if "expected" in _pa else (_pa.get(_q) if _q else None)
            if not _same(_pexp,_exp): _diff.append(f"anchor.expected plan={_pexp!r} contract={_exp!r}")
            if not _same(_pa.get("tol_frac"),_ca.get("tol_frac")): _diff.append(f"anchor.tol_frac plan={_pa.get('tol_frac')!r} contract={_ca.get('tol_frac')!r}")
            if _pa.get("fidelity") is not None and _ca.get("fidelity") is not None and _pa.get("fidelity")!=_ca.get("fidelity"): _diff.append(f"anchor.fidelity plan={_pa.get('fidelity')!r} contract={_ca.get('fidelity')!r}")
        def _fids(c):
            sc=c.get("screen") or {}; op=c.get("optimizer") or {}; fz=c.get("fidelities") or {}
            return {"screen": sc.get("fidelity") or fz.get("screen") or op.get("screen_fidelity"),
                    "target": op.get("target_fidelity") or fz.get("target") or (c.get("confirmation") or {}).get("fidelity")}
        _pf,_cf=_fids(camp),_fids(_ct)
        for k in ("screen","target"):
            if _cf[k] is not None and _pf[k]!=_cf[k]: _diff.append(f"{k} fidelity plan={_pf[k]!r} contract={_cf[k]!r}")
        emit("CAMPCONTRACT", not _diff,
             f"plan.campaign matches contracts/design.contract.json ({len(_cp)} parameters + bounds, {len(_cs)} stop rules, anchor, fidelities)" if not _diff
             else f"plan.campaign DIFFERS from the contract: {_diff[:4]}{' ...' if len(_diff)>4 else ''} — copy the contract into the plan; two documents that both claim to be the design is how a wrong bound or threshold survives review")
# --- MESHFID: the campaign runs on the production mesh; a second, cheaper fidelity only when it DISAGREES with the
#     production mesh beyond the mesh tolerance (cfd-mesh-independence). Two meshes that agree are one fidelity.
_mesh=d.get("mesh") if isinstance(d.get("mesh"),dict) else {}
_mprod=_mesh.get("production")
_fsrc=_ct if isinstance(_ct,dict) and _ct else (camp if isinstance(camp,dict) and camp else None)
if _fsrc is not None:
    if isinstance(_mesh.get("cases"),dict) and _mesh.get("cases"):
        _sop=_fsrc.get("optimizer") if isinstance(_fsrc.get("optimizer"),dict) else {}
        _ssc=_fsrc.get("screen") if isinstance(_fsrc.get("screen"),dict) else {}
        _bad=[f"{k}={v!r}" for k,v in (("target_fidelity",_sop.get("target_fidelity")),("screen_fidelity",_sop.get("screen_fidelity")),("screen.fidelity",_ssc.get("fidelity"))) if v and v!="production"]
        _why_s=str(_sop.get("fidelity_reason") or "").strip()
        _fin=[b_ for b_ in _bad if b_.endswith("='finer'") and not b_.startswith("target")]
        if _fin: emit("MESHFID", False, f"a suite searches on 'finer' ({_fin}): the finer meshes are for the final check only — search on 'production'")
        elif _bad and not (_why_s and _sop.get("target_fidelity")=="production"): emit("MESHFID", False, f"a suite searches and claims at the suite fidelity 'production' (every case on its production mesh): {_bad}")
        elif not _sop.get("target_fidelity"): warn("MESHFID", "suite: no optimizer.target_fidelity declared (it is 'production')")
        else: emit("MESHFID", True, "suite: search and claim at 'production'" + (f"; other search fidelity justified: {_why_s[:80]}" if _bad else ""))
    elif not _mprod: print("MESHFID|N/A|no mesh.production recorded yet — the mesh study names it before the campaign starts")
    else:
        _mprod=str(_mprod)
        _op=_fsrc.get("optimizer") if isinstance(_fsrc.get("optimizer"),dict) else {}
        _scr=_fsrc.get("screen") if isinstance(_fsrc.get("screen"),dict) else {}
        _search=sorted({str(x) for x in (_scr.get("fidelity"), _op.get("screen_fidelity")) if x})
        _pop=(camp.get("optimizer") if isinstance(camp,dict) and isinstance(camp.get("optimizer"),dict) else {})
        _why=str(_op.get("fidelity_reason") or _pop.get("fidelity_reason") or "").strip()
        _tg=_op.get("target_fidelity")
        _lvl={str(l.get("name")):l for l in (_mesh.get("levels") or []) if isinstance(l,dict) and l.get("name")}
        _mt=_mesh.get("tolerance_pct")
        try: _mt=float(_mt)
        except (TypeError,ValueError): _mt=None
        _mt=_mt if (_mt is not None and 0<_mt<=2) else 2.0
        def _f(x):
            try: return None if isinstance(x,bool) else float(x)
            except (TypeError,ValueError): return None
        _prob=[]; _multi=[]; _note=[]
        if not _tg: _note.append("no optimizer.target_fidelity declared")
        elif str(_tg)!=_mprod: _prob.append(f"target fidelity {_tg!r} is not the production mesh {_mprod!r} — the claim is made on the production mesh")
        for s in _search:
            if s==_mprod: continue
            if s not in _lvl:
                if _why: _multi.append(f"{s} is not a mesh level: {_why[:120]}")
                else: _prob.append(f"search fidelity {s!r} is not a recorded mesh level: if it is a short run or an offline model, record why it is needed in optimizer.fidelity_reason; if it is a mesh, record it in mesh.levels")
                continue
            qa=(_lvl.get(s) or {}).get("qoi") or {}; qb=(_lvl.get(_mprod) or {}).get("qoi") or {}
            _chg=[abs(_f(qb[q])-_f(qa[q]))/abs(_f(qb[q]))*100 for q in qa if q in qb and _f(qa[q]) is not None and _f(qb[q])]
            if not _chg: _prob.append(f"mesh level {s!r} has no quantity in common with {_mprod!r}, so nothing shows the two differ")
            elif max(_chg)<_mt: _prob.append(f"search fidelity {s!r} agrees with production {_mprod!r} within {_mt:g}% (max {max(_chg):.2f}%) — the meshes are one fidelity: search on the production mesh")
            else: _multi.append(f"{s} differs from {_mprod} by {max(_chg):.2f}%")
        if _prob: emit("MESHFID", False, f"{'; '.join(_prob[:2])} — use the production mesh for every campaign run and the finer mesh once, for the final check")
        elif _note: warn("MESHFID", "; ".join(_note[:2]))
        else: emit("MESHFID", True, f"multi-fidelity justified ({'; '.join(_multi)}); claim on production mesh {_mprod}" if _multi else f"single fidelity: search and claim on production mesh {_mprod}")
# --- CAMPSTOPFID: every target_met rule names its fidelity AND its threshold re-derives from its basis (#208)
def _basis_eval(basis, bl):
    def _sub(m):
        k=m.group(1)
        if k not in bl or not _isnum(bl[k]): raise ValueError(f"baseline.{k} not in baseline {sorted(bl)}")
        return repr(float(bl[k]))
    expr=re.sub(r"baseline\.([A-Za-z_][A-Za-z0-9_]*)",_sub,str(basis))
    tree=ast.parse(expr,mode="eval")
    # Python < 3.8 parses a number as ast.Num (value in .n), not ast.Constant: on a cluster whose default python was
    # 3.6 a valid basis FAILed here. Looked up only there: ast.Num is deprecated from 3.8 and removed in 3.14.
    _Num=getattr(ast,"Num",None) if sys.version_info<(3,8) else None
    def _ev(n):
        if isinstance(n,ast.Expression): return _ev(n.body)
        if isinstance(n,ast.Constant) and _isnum(n.value): return float(n.value)
        if _Num is not None and isinstance(n,_Num) and _isnum(n.n): return float(n.n)
        if isinstance(n,ast.UnaryOp) and isinstance(n.op,(ast.USub,ast.UAdd)): v=_ev(n.operand); return -v if isinstance(n.op,ast.USub) else v
        if isinstance(n,ast.BinOp) and isinstance(n.op,(ast.Add,ast.Sub,ast.Mult,ast.Div)):
            a,b=_ev(n.left),_ev(n.right)
            return a+b if isinstance(n.op,ast.Add) else a-b if isinstance(n.op,ast.Sub) else a*b if isinstance(n.op,ast.Mult) else a/b
        raise ValueError("only numbers, + - * / and baseline.<key> are allowed")
    return _ev(tree)
_rules=camp.get("stop_rules") if isinstance(camp,dict) and isinstance(camp.get("stop_rules"),list) else None
_rsrc="plan.campaign"
if _rules is None and _ct and isinstance(_ct.get("stop_rules"),list): _rules=_ct["stop_rules"]; _rsrc="contract"
_bl=None; _blsrc=None
for hp in sorted(glob.glob(os.path.join(_base,"handoffs","*.request.json"))):
    b=((_load(hp) or {}).get("inputs") or {}).get("baseline")
    if isinstance(b,dict) and b: _bl=b; _blsrc=os.path.basename(hp)
if _bl is None:
    for cand,name in (((_ct or {}).get("baseline"),"contract"),((camp.get("baseline") if isinstance(camp,dict) else None),"plan.campaign")):
        if isinstance(cand,dict) and cand: _bl=cand; _blsrc=name; break
if _bl is None:
    _bp=_load(os.path.join(_base,"phases","baseline_result.json")) or {}
    b=_bp.get("baseline") or {k:v for k,v in _bp.items() if str(k).startswith("objective_") and _isnum(v)}
    if isinstance(b,dict) and b: _bl=b; _blsrc="phases/baseline_result.json"
if _rules is not None:
    _tm=[r for r in _rules if isinstance(r,dict) and r.get("type")=="target_met"]
    _prob=[]; _note=[]
    for r in _tm:
        rid=r.get("id","?")
        if not r.get("fidelity"): _prob.append(f"{rid}: no fidelity"); continue
        if not r.get("basis"): _prob.append(f"{rid}: no basis (threshold {r.get('threshold')!r} cannot be re-derived)"); continue
        thr=r.get("threshold")
        if _bl is None: _note.append(f"{rid}: basis {r['basis']!r} not recomputable — no baseline in handoffs/*.request.json inputs.baseline, the contract, plan.campaign or phases/baseline_result.json"); continue
        try: rec=_basis_eval(r["basis"],_bl)
        except Exception as e: _prob.append(f"{rid}: basis {r['basis']!r} failed: {e}"); continue
        if thr is None: _note.append(f"{rid}: no stated threshold; basis evaluates to {rec:.7g}"); continue
        rel=abs(float(thr)-rec)/(abs(rec) or 1.0)
        if rel>0.01:
            hint=""
            m=re.search(r"baseline\.(objective_[A-Za-z0-9]+)",str(r["basis"]))
            if m:
                for k,v in _bl.items():
                    if str(k).startswith("objective_") and k!=m.group(1) and _isnum(v):
                        try: alt=_basis_eval(str(r["basis"]).replace(m.group(1),k),_bl)
                        except Exception: continue
                        if abs(float(thr)-alt)/(abs(alt) or 1.0)<=0.01: hint=f"; it EQUALS the basis evaluated with {k} ({alt:.7g}) — a MISLABELLED fidelity (rule says {r['fidelity']!r})"
            _prob.append(f"{rid}: threshold {float(thr):.7g} vs basis {r['basis']!r} = {rec:.7g} ({100*rel:.1f}% off){hint}")
    if not _tm: emit("CAMPSTOPFID", True, f"{len(_rules)} stop rule(s) in {_rsrc}, none of type target_met")
    elif _prob: emit("CAMPSTOPFID", False, f"target_met stop rule(s) defective ({_rsrc}): {_prob[:3]} — every target_met carries fidelity AND basis, and threshold == basis within 1% (#208: 0.00249 = 0.9 x FINE baseline was labelled coarse, so the coarse search 'met' a target it never met)")
    elif _note: warn("CAMPSTOPFID", f"{len(_tm)} target_met rule(s) carry fidelity + basis but: {_note[:2]}")
    else: emit("CAMPSTOPFID", True, f"{len(_tm)} target_met rule(s) carry fidelity + basis; threshold(s) re-derive within 1% from baseline ({_blsrc})")
# --- HANDOFFSEQ: a design consult is requested AFTER the baseline is measured, with the measured facts in it (§5)
_reqs=sorted(glob.glob(os.path.join(_base,"handoffs","*.request.json")))
if _reqs:
    _bpath=os.path.join(_base,"phases","baseline_result.json")
    _bres=_load(_bpath) if os.path.isfile(_bpath) else None
    _prob=[]; _nd=0
    _answered=str((_ct or {}).get("for_handoff") or "") if isinstance(_ct,dict) else ""
    _design_reqs=[hp for hp in _reqs if isinstance(_load(hp),dict) and str((_load(hp) or {}).get("to_identity_class") or "")=="parameter_tuning_agent" and str((_load(hp) or {}).get("kind") or "design")=="design"]
    _mesh_req=next((hp for hp in _design_reqs if os.path.basename(hp).startswith(_answered+".") ), None) if _answered else None
    _note_h=(f"contract.for_handoff {_answered!r} names no request file; checked the latest instead" if (_answered and not _mesh_req and _design_reqs) else "")
    _mesh_req=_mesh_req or (_design_reqs[-1] if _design_reqs else None)   # the request the contract answers, else the latest
    for hp in _reqs:
        hd=_load(hp)
        if not isinstance(hd,dict): _prob.append(f"{os.path.basename(hp)}: not a JSON object"); continue
        hid=hd.get("id") or os.path.basename(hp)
        cls=str(hd.get("to_identity_class") or "")
        if not (cls in ("parameter_tuning_agent","machine_learning_agent") or str(hd.get("deliverable") or "").startswith("contracts/")): continue
        if str(hd.get("kind") or "design")!="design": continue   # advice and implement requests carry no CFD baseline (§5 Kinds)
        _nd+=1
        if _bres is None: _prob.append(f"{hid}: design consult to {cls or '?'} requested but phases/baseline_result.json does not exist"); continue
        ra=str(hd.get("requested_at") or ""); ba=str(_bres.get("produced_at") or "")
        if ra and ba and ra<ba: _prob.append(f"{hid}: requested_at {ra} precedes baseline_result.produced_at {ba}")
        bl=(hd.get("inputs") or {}).get("baseline")
        if not (isinstance(bl,dict) and any(str(k).startswith("objective") and _isnum(v) for k,v in bl.items())): _prob.append(f"{hid}: inputs.baseline carries no measured objective_* — a design consult without measured facts is a guess")
        _mprod_h=(d.get("mesh") or {}).get("production") if isinstance(d.get("mesh"),dict) else None
        _im=(hd.get("inputs") or {}).get("mesh") if isinstance((hd.get("inputs") or {}).get("mesh"),dict) else {}
        if cls=="parameter_tuning_agent" and hp==_mesh_req and _mprod_h and str(_im.get("production"))!=str(_mprod_h): _prob.append(f"{hid}: the study's mesh is settled (production {_mprod_h!r}) but inputs.mesh does not name it — the design would search on the wrong mesh")
        _cs_h=(d.get("mesh") or {}).get("cases") if isinstance(d.get("mesh"),dict) else None
        if cls=="parameter_tuning_agent" and hp==_mesh_req and isinstance(_cs_h,dict) and _cs_h:
            _ic=_im.get("cases") if isinstance(_im.get("cases"),dict) else {}
            if _im.get("production")!="production" or set(_ic)!=set(_cs_h): _prob.append(f"{hid}: a suite's design consult needs inputs.mesh with production 'production' and every case ({sorted(_cs_h)[:6]}) — got cases {sorted(_ic)[:6]}")
    if _nd==0: emit("HANDOFFSEQ", True, f"{len(_reqs)} handoff request(s), none a design consult")
    elif _note_h and not _prob: warn("HANDOFFSEQ", f"{_nd} design consult(s) in order with measured inputs; but {_note_h}")
    else: emit("HANDOFFSEQ", not _prob, f"{_nd} design consult(s) requested after phases/baseline_result.json ({(_bres or {}).get('produced_at')}) with measured baseline inputs" if not _prob else f"{_prob[:3]} — BASELINE_DONE precedes CONSULT_REQUESTED (§2.1); the tuning agent designs against MEASURED objective/solve-time/core facts, never against a plan")
PY
)
  while IFS='|' read -r name verdict msg; do [ -n "$name" ] && row "$name" "$verdict" "$msg"; done <<< "$out"
}

_campaigncheck_running() { # campaigncheck --running: the campaign WHILE it runs. The end-of-campaign rows need a
  # campaign_result and stop at CAMPRESULT without one; these are campaign_lib.campaign_health's rows (records, anchor,
  # held-out, failures, bounds, fidelity) for the study next to the manifest, the same rows the driver writes into
  # optimizer/drive_report.json after each generation. args: <manifest.json>
  local M="$1" lib hjson
  echo "### gate.sh campaigncheck --running: $M"
  [ -f "$M" ] || { row CAMPAIGN FAIL "manifest not found: $M"; return 9; }
  lib="$(_find_lib campaign_lib.py "$M")"
  if [ -z "$lib" ]; then
    row HEALTH FAIL "campaign_lib.py not found next to the gate, in tools/ or the skills tree: the running campaign was NOT checked"
    return 0
  fi
  hjson="$(python3 "$lib" campaign-health "$(dirname "$M")" --json 2>&1)"
  local out; out=$(py - "$hjson" <<'PY'
import sys, json
lines = [l for l in sys.argv[1].splitlines() if l.strip()]
try:
    d = json.loads(lines[-1])
except Exception:
    said = (lines[-1] if lines else "no output")[:160]
    print(f"HEALTH|FAIL|campaign-health returned no rows ({said}): the running campaign was NOT checked — a campaign_lib.py "
          "older than campaign-health (e.g. a stale copy in the study's tools/)? Restage tools/campaign_lib.py from the skills tree")
    sys.exit(0)
for r in d.get("rows") or []:
    print(f"{r.get('id')}|{r.get('status')}|{str(r.get('detail')).replace(chr(10), ' ')}")
PY
)
  while IFS='|' read -r name verdict msg; do [ -n "$name" ] && row "$name" "$verdict" "$msg"; done <<< "$out"
}

check_campaigncheck() { # CAMPAIGN result gate: the campaign's own provenance. plancheck gates the PLAN
  # (bounds sourced, failure_policy declared, anchor DECLARED); this gates what actually HAPPENED: the anchor was
  # RUN and passed, generations were recorded, the failure rate is reported, and the test set was evaluated at most
  # once. "I checked the anchor" in prose is not a record. args: <manifest.json>
  local M="$1"
  if [ "${2:-}" = "--running" ]; then _campaigncheck_running "$M"; return $?; fi
  echo "### gate.sh campaigncheck: $M"
  [ -f "$M" ] || { row CAMPAIGN FAIL "manifest not found: $M"; return 9; }
  local out; out=$(py - "$M" <<'PY'
import sys,json,os,glob,re
try: d=json.load(open(sys.argv[1]))
except Exception as e: print(f"CAMPJSON|FAIL|manifest not valid JSON: {e}"); sys.exit(0)
def emit(n,ok,m): print(f"{n}|{'PASS' if ok else 'FAIL'}|{m}")
def warn(n,m): print(f"{n}|WARN|{m}")
c=d.get("campaign_result") or {}   # ONLY the result block; a plan spec is not a result
if not c:
    emit("CAMPRESULT", False, "no campaign_result block — a campaign's result must be recorded in the manifest, not only narrated")
    sys.exit(0)
a=c.get("anchor_result") or {}
_rows=a.get("rows") or []
_ap=a.get("anchor_pass")
emit("CAMPANCHORRUN", _ap is True and bool(_rows),
     f"anchor RUN and PASSED on {len(_rows)} quantity(ies)" if (_ap is True and _rows)
     else "no executed anchor_result{anchor_pass,rows} — until the evaluator reproduces a KNOWN answer the campaign is a fast way to generate wrong numbers; a declared anchor that was never run is not a check")
_tol=a.get("tol_frac")
emit("CAMPANCHORTOL", isinstance(_tol,(int,float)) and _tol>0,
     f"tol_frac={_tol} recorded" if isinstance(_tol,(int,float)) and _tol>0
     else "anchor_result has no positive tol_frac — record the tolerance you judged 'reproduced' by; widening it later to make the anchor pass is how a broken ruler gets blessed")
g=c.get("generations") or []
_gbad=[i for i,x in enumerate(g) if not isinstance(x,dict) or "objective" not in x or "failure_rate" not in x]
emit("CAMPGENS", bool(g) and not _gbad,
     f"{len(g)} generation(s) recorded with objective + failure_rate" if (g and not _gbad)
     else (f"generation(s) {_gbad} missing objective/failure_rate — a rising failure rate with an improving objective is the campaign's most dangerous signature and cannot be seen without both" if g else "no generations recorded"))
_db=c.get("results_db")
_dbp_m=(str(_db) if os.path.isabs(str(_db)) else os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])),str(_db))) if _db else None
_db_ok=bool(_db) and os.path.exists(_dbp_m)   # a relative path is relative to the manifest (never the cwd)
emit("CAMPDB", _db_ok,
     f"results DB on disk: {_db}" if _db_ok
     else f"results_db missing or not on disk ({_db!r}) — scratch is not storage and a campaign with no per-case record cannot be re-examined")
_te=c.get("test_evaluations")
if _te is not None:
    emit("CAMPTEST", isinstance(_te,int) and _te<=1,
         f"test set evaluated {_te} time(s)" if (isinstance(_te,int) and _te<=1)
         else f"test set evaluated {_te} times — the test set is evaluated ONCE after theta* is frozen; repeated evaluation is test-peeking by instalments")
# --- CAMPUNC: the result states its uncertainty (tuning_lib campaign-result writes the block: the parameters' ranges
#     near the optimum from identify-local, or the reason they are not quantified; the reference's own floor). A result
#     written before campaign-result stated it has no block: a WARN, as the spec's legacy tolerance says.
_u=c.get("uncertainty")
if _u is None:
    warn("CAMPUNC","campaign_result has no uncertainty block (written before campaign-result stated it): run identify-local and campaign-result again")
elif not isinstance(_u,dict):
    emit("CAMPUNC", False, "campaign_result.uncertainty is not an object")
else:
    _up=_u.get("parameters") if isinstance(_u.get("parameters"),dict) else {}
    _sp=lambda a,b: isinstance(a,dict) and isinstance(b,dict) and set(a)==set(b) and all((abs(float(a[k])-float(b[k]))<=1e-9*max(1.0,abs(float(a[k])),abs(float(b[k])))) if isinstance(a[k],(int,float)) and isinstance(b[k],(int,float)) else a[k]==b[k] for k in a)
    _ap=_up.get("around_params"); _bpp=(c.get("best") or {}).get("parameters")
    if _up.get("status")=="quantified" and _up.get("intervals") and isinstance(_ap,dict) and isinstance(_bpp,dict) and not _sp(_ap,_bpp):
        emit("CAMPUNC", False, "the parameters' ranges were computed around another point than campaign_result.best: run identify-local and campaign-result again")
    elif _up.get("status")=="quantified" and _up.get("intervals"):
        _cs=lambda x: str(x).replace("\n"," ").replace("\r"," ").replace("\t"," ").replace("|","/")
        emit("CAMPUNC", True, f"the parameters' ranges near the optimum are stated ({_cs(_up.get('basis'))}; delta {_cs(_up.get('delta'))}: {_cs(_up.get('delta_source'))})")
    elif _up.get("status") in ("not_determined","not_quantified") and str(_up.get("reason") or "").strip():
        warn("CAMPUNC", f"the parameters' uncertainty is {_up.get('status')}: {str(_up.get('reason')).replace(chr(10),' ').replace('|','/')[:160]} — the report must say so")
    else:
        emit("CAMPUNC", False, "the parameters' uncertainty is neither quantified nor explained: run tuning_lib.py identify-local, or give campaign-result --uncertainty-gap <why>")
    _rf=_u.get("reference_floor") if isinstance(_u.get("reference_floor"),dict) else {}
    _bo=(c.get("best") or {}).get("objective")
    if isinstance(_rf.get("floor"),(int,float)) and isinstance(_bo,(int,float)) and not isinstance(_bo,bool) and _bo<_rf["floor"]:
        warn("CAMPREFFLOOR", f"the best objective {_bo:.6g} is below the reference's own floor {_rf['floor']:.6g}: the result sits inside the reference's uncertainty, where an improvement is not resolved")
# ======================= STUDY RECORD rows (docs/STUDY_RECORD_SPEC.md §4, §7, §8) =======================
# The results_db.jsonl NEXT TO THE MANIFEST (or campaign_result.results_db when it is a §4 file) is the
# only source of "best". These rows read it directly; without a §4 DB they WARN and point at the migration.
_base=os.path.dirname(os.path.abspath(sys.argv[1]))
def _load(q):
    try: return json.load(open(q))
    except Exception: return None
def _isnum(x): return isinstance(x,(int,float)) and not isinstance(x,bool)
def _read_db(q):
    out=[]
    for ln in open(q):
        ln=ln.strip()
        if ln: out.append(json.loads(ln))
    return out
_S4={"eval_id","phase","fidelity","params","objective","feasible"}
def _is_s4(rows): return bool(rows) and all(isinstance(r,dict) and _S4<=set(r) for r in rows[:50])
_rows=None; _dbsrc=None; _dberr=None
_dbp=os.path.join(_base,"results_db.jsonl")
if os.path.isfile(_dbp):
    if os.path.getsize(_dbp)==0: _dberr="results_db.jsonl next to the manifest is EMPTY"
    else:
        try:
            _r=_read_db(_dbp)
            if _is_s4(_r): _rows=_r; _dbsrc="results_db.jsonl"
            else: _dberr="results_db.jsonl next to the manifest is not in the §4 row schema (eval_id/phase/generation/fidelity/params/objective/feasible/status/...) — migrate with campaign_lib.migrate_legacy_db"
        except Exception as e: _dberr=f"results_db.jsonl next to the manifest is not valid JSONL: {e}"
if _rows is None and _db:
    cand=str(_db) if os.path.isabs(str(_db)) else os.path.join(_base,str(_db))   # relative to the manifest, never the cwd (as CAMPDB)
    if os.path.isfile(cand) and os.path.getsize(cand)>0:
        try:
            _r=_read_db(cand)
            if _is_s4(_r): _rows=_r; _dbsrc=cand; _dberr=None
        except Exception: pass
if _rows is None:
    if _dberr: emit("CAMPDBMIN", False, _dberr)
    else: warn("CAMPDBMIN","no §4 results_db.jsonl next to the manifest (and campaign_result.results_db is not one) — the incumbent cannot be checked against the DB; write every evaluation with campaign_lib.db_append, or bring a legacy study under the gate with campaign_lib.migrate_legacy_db")
    warn("CAMPBOUNDS","no §4 results_db — near-bound incumbents not checked")
    warn("CAMPPHASES","no §4 results_db — phase files vs DB rows not checked")
else:
    # A row a later row supersedes (its `supersedes` list: tuning_lib.py confirm --rerun, once a case that ignored the
    # parameters is fixed) is not a result: never the best, a confirmation or the final check (campaign_lib.superseded_ids).
    # The DB stays append-only, so CAMPPHASES and CAMPLOCKBOX still read every row. No `supersedes` key: as before.
    _gone={str(x) for r in _rows if isinstance(r.get("supersedes"),list) for x in r["supersedes"]}
    _live=[r for r in _rows if str(r.get("eval_id")) not in _gone] if _gone else _rows
    _ct=_load(os.path.join(_base,"contracts","design.contract.json")); _ct=_ct if isinstance(_ct,dict) else {}
    _cfp=os.path.join(_base,"contracts","design.contract.json")
    if os.path.isfile(_cfp) and not isinstance(_load(_cfp),dict): emit("CAMPCONTRACTREAD", False, "contracts/design.contract.json does not read as a JSON object: the role choice falls back to plan.campaign (as the judge's does), but the contract is the campaign's record; fix the file")
    _plan=d.get("plan") or {}; _camp=_plan.get("campaign") if isinstance(_plan.get("campaign"),dict) else {}
    # the role cases the contract names decide how best is chosen (never the claim being checked)
    _csrc=_ct or _camp   # as the judge (contract or plan_campaign): the contract file when it reads as an object, else the plan
    _vcfg=_csrc.get("validation") if isinstance(_csrc.get("validation"),dict) else {}
    _vroles=[r for r in ("validation","guardrail") if r in (_vcfg.get("roles") or [])]
    _byval=bool(_vroles) and bool(_vcfg.get("select",True))   # null or 0 is no role choice, as the library reads it
    _best=c.get("best") or {}
    _bparams=_best.get("parameters") or _best.get("params")
    def _first(*xs):
        for x in xs:
            if x: return x
        return None
    _tf=_first((_ct.get("optimizer") or {}).get("target_fidelity"), (_camp.get("optimizer") or {}).get("target_fidelity"),
               (_camp.get("fidelities") or {}).get("target"), c.get("target_fidelity"), _best.get("fidelity"))
    _sf=_first((_ct.get("optimizer") or {}).get("screen_fidelity"), (_ct.get("screen") or {}).get("fidelity"),
               (_camp.get("optimizer") or {}).get("screen_fidelity"), (_camp.get("screen") or {}).get("fidelity"),
               (_camp.get("fidelities") or {}).get("screen"))
    def _inc(rows,fid):
        best=None
        for r in rows:
            if (fid is not None and r.get("fidelity")!=fid) or r.get("feasible") is not True or not _isnum(r.get("objective")): continue
            if r.get("phase") in ("final","aposteriori","baseline_check","validation"): continue   # held-out or role-check scores are never the best
            if best is None or r["objective"]<best["objective"]: best=r
        return best
    def _same_params(a,b):
        if not isinstance(a,dict) or not isinstance(b,dict) or set(a)!=set(b): return False
        for k in a:
            x,y=a[k],b[k]
            if _isnum(x) and _isnum(y):
                if abs(x-y)>1e-9*max(1.0,abs(x),abs(y)): return False
            elif x!=y: return False
        return True
    def _validation_choice(rows,tf,bparams,bo,sel):
        # the contract names role cases (contract.validation.roles; campaign_lib.validation_selection makes the same
        # choice): with validation, best is the lowest validation score, with guardrail cases alone the lowest training
        # score at the target fidelity, among the points that keep the guardrail cases (no worse than the nominal
        # reference: the row with the contract's nominal parameters); its objective is that point's training score.
        tol=float(_vcfg.get("guardrail_tol_frac") or 0.0) if _isnum(_vcfg.get("guardrail_tol_frac") or 0.0) else 0.0
        by="validation" if "validation" in _vroles else "guardrail"
        _ps=_csrc.get("parameters") if isinstance(_csrc.get("parameters"),dict) else {}
        nom={k:v["nominal"] for k,v in _ps.items() if isinstance(v,dict) and _isnum(v.get("nominal"))}
        ok=lambda r,f: r.get("fidelity")==f and r.get("feasible") is True and _isnum(r.get("objective"))
        grows=[r for r in rows if ok(r,f"{tf}@guardrail")]
        gref=next((r for r in reversed(grows) if nom and _same_params(r.get("params"),nom)),None)
        cands=[]
        for v in reversed([r for r in rows if ok(r,f"{tf}@{by}")]):
            p=v.get("params")
            if not isinstance(p,dict) or any(_same_params(p,x[0]) for x in cands): continue
            tr=[r["objective"] for r in rows if ok(r,tf) and r.get("phase") not in ("final","aposteriori","baseline_check","validation") and _same_params(p,r.get("params"))]
            if not tr: continue
            g=next((r for r in reversed(grows) if _same_params(p,r.get("params"))),None)
            br="guardrail" in _vroles and (gref is None or g is None or g["objective"]>gref["objective"]+tol*abs(gref["objective"]))
            cands.append((p,v["objective"] if by=="validation" else min(tr),min(tr),br))
        adm=[x for x in cands if not x[3]] or (cands if str((sel or {}).get("accepted") or "").startswith(("http://","https://")) else [])
        what="validation score" if by=="validation" else "training score"
        if not adm: return ("every checked point breaches a guardrail, and campaign_result.selection.accepted is not the link to the owner's acceptance" if cands
                            else f"the contract chooses the result on its {by} cases, but no checked point has a {by} score")
        ch=min(adm,key=lambda x:(x[1],x[2]))
        if not _same_params(bparams,ch[0]): return f"campaign_result.best is not the lowest {what} among the admissible checked points (that point scores {ch[1]:.7g})"
        if not _isnum(bo) or abs(float(bo)-ch[2])>1e-9*max(1.0,abs(ch[2])): return f"campaign_result.best.objective {bo!r} is not that point's training score at {tf} ({ch[2]:.7g})"
        return None
    # --- CAMPDBMIN: campaign_result.best IS incumbent(db, target_fidelity); the screen is IN the DB; the screen's
    #     best was CONFIRMED at the target fidelity (#208: incumbent 2.4179e-3 while screen_morris_06 sat at 2.1303e-3)
    _prob=[]
    if _tf is None: _prob.append("target fidelity undeclared (contract.optimizer.target_fidelity / plan.campaign.optimizer / campaign_result.best.fidelity)")
    else:
        _bf=_best.get("fidelity") or _tf
        inc=_inc(_live,_bf)
        bo=_best.get("objective")
        if _byval:
            _vp=_validation_choice(_live,_tf,_bparams,bo,c.get("selection") if isinstance(c.get("selection"),dict) else {})
            if _vp: _prob.append(_vp)
        elif inc is None: _prob.append(f"no feasible results_db row at fidelity {_bf!r}")
        elif not _isnum(bo) or abs(float(bo)-inc["objective"])>1e-9: _prob.append(f"incumbent {bo!r} but results_db min at {_bf} is {inc['objective']:.7g} ({inc['eval_id']}, phase {inc['phase']})")
        elif not _same_params(_bparams, inc.get("params")): _prob.append(f"best.parameters differ from the results_db minimum row {inc['eval_id']} at {_bf}")
        if _bf!=_tf: _prob.append(f"campaign_result.best is at fidelity {_bf!r} but the target fidelity is {_tf!r} — the final claim was never evaluated at the target fidelity (CONFIRM missing)")
        if _sf and _sf!=_tf:
            sinc=_inc(_live,_sf)
            if sinc is not None and not any(r.get("fidelity")==_tf and _isnum(r.get("objective")) and _same_params(sinc.get("params"),r.get("params")) for r in _live):
                _prob.append(f"incumbent at {_sf} ({sinc['eval_id']}, {sinc['objective']:.7g}) was never evaluated at {_tf} — confirmation must include db_best (§6 confirmation.candidates)")
    _screen_planned=bool(_camp.get("screen")) or bool(_ct.get("screen"))
    if _screen_planned and not any(r.get("phase")=="screen" for r in _rows): _prob.append("plan.campaign.screen exists but results_db has NO phase='screen' rows — the screen never entered the campaign's results (the #208 defect)")
    _n_screen=sum(1 for r in _rows if r.get("phase")=="screen")
    _dbwhat=(("the validation-selected point" if "validation" in _vroles else "the guardrail-admissible best") if _byval
             else f"incumbent(results_db, {_tf})")
    _dbfix=("re-run campaign-result: it derives the validation choice from the DB" if _byval else
            "incumbent(db, fidelity) is the feasible DB minimum and there is NO other definition of best (§4); re-derive campaign_result.best from the DB")
    emit("CAMPDBMIN", not _prob,
         f"campaign_result.best == {_dbwhat} = {float(_best.get('objective')):.7g}; {len(_rows)} rows ({_n_screen} screen{f', {len(_rows)-len(_live)} superseded' if _gone else ''}) in {_dbsrc}" if not _prob
         else f"{'; '.join(_prob[:3])} — {_dbfix}")
    # --- CAMPBOUNDS: the incumbent (at EVERY fidelity, i.e. any row better than the claimed best) off the bounds, or a recorded decision
    _nbf=_first((_ct.get("bounds_protocol") or {}).get("near_bound_frac"), (_camp.get("bounds_protocol") or {}).get("near_bound_frac"))
    _params=_ct.get("parameters") or _camp.get("parameters") or {}
    _bounds={k:v.get("bounds") for k,v in _params.items() if isinstance(v,dict) and isinstance(v.get("bounds"),(list,tuple)) and len(v["bounds"])==2}
    _bd=c.get("bounds_decision")
    if _bd is None:
        for pp in sorted(glob.glob(os.path.join(_base,"phases","*_result.json"))):
            pdoc=_load(pp) or {}
            if pdoc.get("bounds_decision") is not None: _bd=pdoc["bounds_decision"]; break
    if not _isnum(_nbf): warn("CAMPBOUNDS","no bounds_protocol.near_bound_frac in the contract or plan.campaign — near-bound incumbents cannot be judged; declare it (§6 bounds_protocol)")
    elif not _bounds: warn("CAMPBOUNDS","no parameter bounds in contract/plan.campaign — nothing to measure against")
    else:
        def _near(params):
            out=[]
            for k,(lb,ub) in _bounds.items():
                v=(params or {}).get(k)
                if not (_isnum(v) and _isnum(lb) and _isnum(ub)) or ub<=lb: continue
                f=(v-lb)/(ub-lb)
                if f<=_nbf: out.append(f"{k}@lb")
                elif f>=1-_nbf: out.append(f"{k}@ub")
            return out
        cands=[]
        if _bparams: cands.append(("campaign_result.best",_bparams,_best.get("objective")))
        for fid in sorted({str(r.get("fidelity")) for r in _live if r.get("fidelity") and "@" not in str(r.get("fidelity"))}):
            inc=_inc(_live,fid)
            if inc is not None: cands.append((f"{inc['eval_id']}@{fid}",inc.get("params"),inc.get("objective")))
        hits=[(n,o,_near(p)) for n,p,o in cands if _near(p)]
        if not hits: emit("CAMPBOUNDS", True, f"incumbent(s) interior — no parameter within {_nbf:g} of a bound: {[n for n,_,_ in cands]}")
        elif _bd is not None: emit("CAMPBOUNDS", True, f"near-bound incumbent(s) {[(n,nr) for n,_,nr in hits]} with a recorded bounds_decision: {str(_bd)[:70]}")
        else: emit("CAMPBOUNDS", False, f"incumbent on a bound with NO bounds_decision: {[(n,(f'{o:.5g}' if _isnum(o) else o),nr) for n,o,nr in hits][:3]} — the optimum may lie outside the box; report it and widen only with a recorded bounds_decision (campaign_result.bounds_decision or phases/*_result.json), never silently (§6 bounds_protocol)")
    # --- CAMPPHASES: every executed phase has phases/<phase>_result.json AND rows in the DB (§7)
    _phdir=os.path.join(_base,"phases")
    def _pname(r):
        ph=r.get("phase"); g=r.get("generation")
        if ph=="optimize" and isinstance(g,int) and not isinstance(g,bool): return f"optimize_gen{g:02d}"
        if ph=="anchor": return None
        return ph
    _need=sorted({n for n in (_pname(r) for r in _rows) if n})
    _missing=[n for n in _need if not os.path.isfile(os.path.join(_phdir,f"{n}_result.json"))]
    _orph=[]
    for pp in sorted(glob.glob(os.path.join(_phdir,"*_result.json"))):
        n=os.path.basename(pp)[:-len("_result.json")]
        m=re.fullmatch(r"optimize_gen(\d+)",n)
        if m: has=any(r.get("phase")=="optimize" and r.get("generation")==int(m.group(1)) for r in _rows)
        elif n in ("screen","confirm","aposteriori"): has=any(r.get("phase")==n for r in _rows)
        else: continue
        if not has: _orph.append(n)
    _prob=[]
    if _missing: _prob.append(f"result file(s) missing for executed phase(s): {[f'phases/{n}_result.json' for n in _missing]}")
    if _orph: _prob.append(f"phase file(s) with NO rows in results_db: {_orph}")
    emit("CAMPPHASES", not _prob,
         f"{len(_need)} executed phase(s) each have a result file and DB rows: {_need}" if not _prob
         else f"{'; '.join(_prob)} — every executed phase writes phases/<phase>_result.json AND its rows (§7); the next phase refuses to start otherwise (campaign_lib.require_phase)")
    # --- MESHFINAL: the final result was run ONCE on the mesh finer than production, and the mesh effect there is
    #     below min(tolerance, claimed improvement / 10) (cfd-mesh-independence). Read from the DB, never from prose.
    _mesh=d.get("mesh") if isinstance(d.get("mesh"),dict) else {}
    _mprod=_mesh.get("production")
    def _fnum(x):
        try: return None if isinstance(x,bool) else float(x)
        except (TypeError,ValueError): return None
    _lv=sorted([l for l in (_mesh.get("levels") if isinstance(_mesh.get("levels"),list) else []) if isinstance(l,dict) and l.get("name") and (_fnum(l.get("cells")) or 0)>0], key=lambda l: _fnum(l["cells"]))
    _ln=[str(l["name"]) for l in _lv]
    _suite=isinstance(_mesh.get("cases"),dict) and bool(_mesh.get("cases"))
    def _has_finer(blk):   # a case whose own study recorded a mesh finer than its production mesh
        if not isinstance(blk,dict): return False
        lv_=sorted([l for l in (blk.get("levels") if isinstance(blk.get("levels"),list) else []) if isinstance(l,dict) and l.get("name") and (_fnum(l.get("cells")) or 0)>0], key=lambda l: _fnum(l["cells"]))
        nm_=[str(l["name"]) for l in lv_]; pr_=str(blk.get("production") or "")
        return pr_ in nm_ and nm_.index(pr_)<len(nm_)-1
    _sfin=[c for c,b in _mesh.get("cases").items() if _has_finer(b)] if _suite else []
    if _suite:
        _mprod="production"; _ln=["production","finer"]   # a suite's two fidelities (cfd-evaluator-build 4b)
    if _suite and not _sfin:
        print("MESHFINAL|N/A|a suite on trusted/provided meshes: no case has a mesh finer than its production mesh, so there is no final check")
    elif not _suite and (not _mprod or str(_mprod) not in _ln or _ln.index(str(_mprod))==len(_ln)-1):
        print("MESHFINAL|N/A|no mesh finer than mesh.production recorded — nothing to run the final result on")
    else:
        _fine=_ln[_ln.index(str(_mprod))+1]; _mprod=str(_mprod)
        _mt=_fnum(_mesh.get("tolerance_pct")); _mt=_mt if (_mt is not None and 0<_mt<=2) else 2.0
        _fr=[r for r in _live if r.get("fidelity")==_fine and _isnum(r.get("objective")) and _same_params(_bparams, r.get("params"))]
        _bo=_best.get("objective")
        if not _fr: emit("MESHFINAL", False, f"the final result was never run on the finer mesh {_fine!r}: evaluate the incumbent once there (results_db row with fidelity {_fine!r}, phase final_check)")
        elif not _isnum(_bo): warn("MESHFINAL", f"final check on {_fine} found, but campaign_result.best.objective is not a number")
        else:
            _fo=_fr[-1]["objective"]
            _eff=(abs(_fo-_bo)/abs(_fo)*100) if _fo else (0.0 if _bo==_fo else float("inf"))
            _b=next((r["objective"] for r in _live if r.get("phase") in ("baseline","anchor") and r.get("fidelity")==_mprod and _isnum(r.get("objective"))), None)
            if _b is None:
                _bp=_load(os.path.join(_base,"phases","baseline_result.json")) or {}
                _b=next((v for v in (_bp.get(f"objective_{_mprod}"), (_bp.get("baseline") or {}).get(f"objective_{_mprod}")) if _isnum(v)), None)
            if _b is None:
                warn("MESHFINAL", f"mesh effect at the result {_eff:.2f}% ({_fine} vs {_mprod}); no baseline at {_mprod} (DB baseline/anchor row or phases/baseline_result.json objective_{_mprod}), so the claim/10 limit cannot be checked")
            else:
                _claim=(_b-_bo)/abs(_b)*100 if _b else 0.0
                _lim=min(_mt,_claim/10) if _claim>0 else _mt
                if _eff<_lim: emit("MESHFINAL", True, f"mesh effect at the result {_eff:.2f}% ({_fine} vs {_mprod}) < {_lim:.2f}% = min({_mt:g}%, claimed {_claim:.1f}% / 10)")
                else: warn("MESHFINAL", f"mesh effect at the result {_eff:.2f}% ({_fine} vs {_mprod}) >= {_lim:.2f}% = min({_mt:g}%, claimed {_claim:.1f}% / 10) — report the claim with the mesh effect as its error bar, or refine")
    # --- CAMPLOCKBOX: held-out test set discipline (§3.1 lockbox.json): contacts <= max_contacts, and no DB row touched a
    # test case outside the allowed phases. Absent file -> WARN (legacy / no held-out set declared).
    _lbp=os.path.join(_base,"lockbox.json")
    if not os.path.isfile(_lbp):
        warn("CAMPLOCKBOX","no lockbox.json next to the manifest — no held-out test-set budget declared (campaign_lib.lockbox_init); required when the study has test cases")
    else:
        try: _lb=json.load(open(_lbp))
        except Exception as e: _lb=None; emit("CAMPLOCKBOX", False, f"lockbox.json not valid JSON: {e}")
        if isinstance(_lb, dict):
            _n=len(_lb.get("contacts") or []); _mx=_lb.get("max_contacts"); _tests=[str(t) for t in (_lb.get("test_cases") or [])]; _allowed=set(_lb.get("allowed_phases") or [])
            def _lb_hit(t, r):   # a whole token; the case dir relative to the study (campaign_lib._lockbox_hit)
                cd=str(r.get('case_dir') or '')
                if cd and os.path.isabs(cd):
                    rel=os.path.relpath(cd, _base)
                    if not rel.startswith('..'): cd=rel
                return re.search(r"(?<![A-Za-z0-9])"+re.escape(t)+r"(?![A-Za-z0-9])", f"{cd} {r.get('eval_id') or ''}") is not None
            _viol=[(r.get("eval_id"), r.get("phase"), t) for r in _rows for t in _tests if t and r.get("phase") not in _allowed and _lb_hit(t, r)]
            _pr=[]
            if _mx is not None and _n>_mx: _pr.append(f"{_n} test-set contacts recorded, budget {_mx}")
            if _viol: _pr.append(f"{len(_viol)} DB row(s) touched a test case outside allowed phases {sorted(_allowed)}: {_viol[:3]}")
            emit("CAMPLOCKBOX", not _pr, f"{_n} of {_mx} test-set contacts used; no DB row touched a test case outside {sorted(_allowed)}" if not _pr else "; ".join(_pr) + " — a parameter set chosen with any sight of the test cases is not a result (§3.1)")
# SKILLREAD / ENVRESOLVED / ENVSELFCODED moved to `gate.sh deliverable` (_provenance_rows): this check exits above
# when a manifest has no campaign_result, so rows placed here never ran for a single-case study -- the very
# task (build a case) whose untriggered skills motivated SKILLREAD.
PY
)
  while IFS='|' read -r name verdict msg; do [ -n "$name" ] && row "$name" "$verdict" "$msg"; done <<< "$out"
}

check_litcheck() { # cfd_literature gate: the literature.json dossier is WELL-FORMED and CITE-VERIFIED before the
  # architect plans against it. Every grounded value (expected_values / methods) must resolve to a FETCHED
  # reference AND carry a verbatim quote — the programmatic cite-strip (PaperQA pattern). A dossier that ships an
  # un-verifiable citation is a FAIL. `unavailable:true` PASSES: honest graceful degradation is valid — the run
  # proceeds on baked knowledge. args: <literature.json>
  local L="$1"
  echo "### gate.sh litcheck: $L"
  [ -f "$L" ] || { row LIT FAIL "literature.json not found: $L"; return 9; }
  local out; out=$(py - "$L" <<'PY'
import sys,json
try: d=json.load(open(sys.argv[1]))
except Exception as e: print(f"LITJSON|FAIL|literature.json not valid JSON: {e}"); sys.exit(0)
def emit(n,ok,m): print(f"{n}|{'PASS' if ok else 'FAIL'}|{m}")
def warn(n,m): print(f"{n}|WARN|{m}")
# graceful-degradation escape hatch: an honest 'unavailable' dossier is VALID (the run proceeds on baked knowledge)
if d.get("unavailable") is True:
    emit("LITAVAIL", True, "literature unavailable -> dossier marked unavailable:true; run proceeds on baked knowledge (this is fine)")
    sys.exit(0)
missing=[k for k in ("task","depth","references","provenance") if k not in d]
emit("LITFORM", not missing, "well-formed" if not missing else f"missing top-level keys: {missing}")
dep=d.get("depth") or {}
emit("LITTIER", (dep.get("tier") is not None) and bool(dep.get("stop_reason")),
     (f"tier={dep.get('tier')} stop_reason={dep.get('stop_reason')!r}") if dep.get("stop_reason") else "depth must record tier + stop_reason (the bounded-scan record)")
refs=d.get("references") or []
refids={r.get("ref_id") for r in refs if isinstance(r,dict)}
# CITE-VERIFY: every grounded claim must resolve to a fetched reference AND carry a verbatim quote
bad=[]
for ev in (d.get("expected_values") or []):
    rid=ev.get("ref_id"); q=(ev.get("quote") or "").strip()
    if rid not in refids or not q: bad.append(f"expected_value {ev.get('quantity','?')!r} (ref_id={rid}, quote={'set' if q else 'MISSING'})")
for m in (d.get("methods") or []):
    ri=(m.get("reported_improvement") or {}).get("ref_id")
    if ri and ri not in refids: bad.append(f"method {m.get('name','?')!r} reported_improvement.ref_id={ri} unresolved")
emit("LITCITE", not bad, "every grounded value resolves to a fetched reference with a quote" if not bad else f"{len(bad)} un-verifiable citation(s) — the cite-strip (Step 6) did not run/complete: {bad[:3]}")
emit("LITVERIFIED", (d.get("provenance") or {}).get("cite_verified") is True,
     "provenance.cite_verified=true" if (d.get("provenance") or {}).get("cite_verified") is True else "provenance.cite_verified must be true after the Step-6 self-verify")
for r in refs:
    if r.get("is_retracted") is True: warn("LITREF", f"reference {r.get('ref_id')} is_retracted=true -> do NOT use as ground truth")
    if r.get("source_quality") in (0, None): warn("LITREF", f"reference {r.get('ref_id')} source_quality low/unset -> scrutinize before trusting")
if not refs and not (d.get("expected_values")):
    warn("LITEMPTY", "dossier has no references and no expected_values -> architect grounds from baked knowledge / must_verify (not a failure, just thin)")
PY
)
  while IFS='|' read -r name verdict msg; do [ -n "$name" ] && row "$name" "$verdict" "$msg"; done <<< "$out"
}

check_contractcheck() { # a contract before it is trusted. A METHOD contract (method_contract.json: the method a plan is
  # held to, grounded in a source) must be WELL-FORMED and COMPLETE — the analog of litcheck. Domain-AGNOSTIC:
  # it checks STRUCTURE (a grounded canonical source + a declared form + declared hard_constraints), never any
  # domain value. `method_fidelity: not_applicable` PASSES (a discovery / built-in-method task needs no method
  # contract). A hollow contract on an applicable task is a FAIL — a plan cannot be checked against nothing.
  # args: <contract.json> [baseline_request.json]
  # ONE name for every contract: a search DESIGN contract (parameter_tuning_agent: screen/optimizer/stop_rules) is
  # validated by tuning_lib.py contract-check and a MODEL contract (machine_learning_agent: features/targets/model_form)
  # by ml_lib.py contract-check; only a METHOD contract is checked by the rows below. Before this routing, a design
  # contract got four method-contract FAILs it could never pass, and two agents hunted for "the right gate".
  local C="$1"
  echo "### gate.sh contractcheck: $C"
  [ -f "$C" ] || { row CONTRACT FAIL "contract not found: $C"; return 9; }
  local kind; kind=$(py - "$C" <<'PY'
import json, sys
try: d = json.load(open(sys.argv[1]))
except Exception: print("method"); sys.exit(0)
keys = set(d) if isinstance(d, dict) else set(); ic = d.get("identity_class") if isinstance(d, dict) else None
if ic == "parameter_tuning_agent" or {"screen", "optimizer", "stop_rules"} <= keys: print("design")
elif ic == "machine_learning_agent" or {"features", "targets", "model_form"} <= keys: print("model")
else: print("method")
PY
)
  if [ "$kind" = design ] || [ "$kind" = model ]; then
    local name lib res rc; [ "$kind" = design ] && name=tuning_lib.py || name=ml_lib.py
    lib="$(_find_lib "$name" "$C")"
    if [ -z "$lib" ]; then
      row CONTRACTKIND FAIL "$kind contract: $name not found next to the gate, in tools/ or the skills tree; validate it with: python3 $name contract-check $C"
      return 0
    fi
    local args=("$lib" contract-check "$C"); [ "$kind" = design ] && [ -n "${2:-}" ] && args+=(--baseline "$2")
    res="$(python3 "${args[@]}" 2>&1)"; rc=$?
    if [ "$rc" -eq 0 ]; then row CONTRACTKIND PASS "$kind contract validated by $name contract-check"
      # its warnings (e.g. a screen with fewer points than the full quadratic needs) reach the reader as a WARN row
      local warns; warns="$(printf '%s' "$res" | python3 -c 'import sys, json
t = sys.stdin.read()
try: d = json.loads(t[t.index("{"):]) if "{" in t else {}
except Exception: d = {}
w = d.get("warnings") if isinstance(d, dict) else None
print("; ".join(map(str, w)) if isinstance(w, list) else "")' 2>/dev/null | cut -c1-400)"
      [ -z "$warns" ] || row CONTRACTWARN WARN "$name contract-check passed with warnings: $warns"
    else
      local why; why="$(printf '%s' "$res" | python3 -c 'import sys, json
t = sys.stdin.read()
try:
    d = json.loads(t); r = d.get("reasons") or d.get("error") or d
    print("; ".join(map(str, r)) if isinstance(r, list) else str(r))
except Exception:
    L = [l for l in t.splitlines() if l.strip()]; print(L[-1] if L else "")' 2>/dev/null | cut -c1-220)"
      if printf '%s' "$res" | grep -q "ModuleNotFoundError"; then
        row CONTRACTKIND FAIL "could not run $name ($why): the contract was NOT checked; run python3 $name deps, then re-run"
      else
        row CONTRACTKIND FAIL "$kind contract fails $name contract-check (exit $rc): $why"
      fi
    fi
    return 0
  fi
  local out; out=$(py - "$C" <<'PY'
import sys,json
try: d=json.load(open(sys.argv[1]))
except Exception as e: print(f"CONTRACTJSON|FAIL|method_contract.json not valid JSON: {e}"); sys.exit(0)
def emit(n,ok,m): print(f"{n}|{'PASS' if ok else 'FAIL'}|{m}")
def warn(n,m): print(f"{n}|WARN|{m}")
app=(d.get("applicability") or {}).get("method_fidelity")
emit("CONTRACTFORM", ("method" in d) and (app in ("applicable","not_applicable")),
     "has method + applicability.method_fidelity" if ("method" in d and app in ("applicable","not_applicable"))
     else "must declare 'method' and applicability.method_fidelity ∈ {applicable,not_applicable}")
# escape hatch: a task with no external method to be faithful to needs no contract body
if app == "not_applicable":
    emit("CONTRACTAPPLIC", True, "method_fidelity=not_applicable -> no method contract required (discovery / built-in-method task); grounding+coherence still apply")
    sys.exit(0)
src=d.get("canonical_source") or {}
emit("CONTRACTSOURCE", bool(src.get("citation")) and bool(src.get("says")) and (src.get("verified") is True),
     "canonical_source has citation + says + verified:true" if (src.get("citation") and src.get("says") and src.get("verified") is True)
     else "canonical_source must carry citation + says (the grounded ansatz/constraints) + verified:true (you re-grounded it yourself)")
emit("CONTRACTFORMDEF", bool((d.get("form") or "").strip()),
     "defining form declared" if (d.get("form") or "").strip() else "form must state the method's DEFINING mathematical structure (not a description of code)")
hc=d.get("hard_constraints") or []
ok_hc = isinstance(hc,list) and len(hc)>0 and all(isinstance(c,dict) and c.get("name") and c.get("check") for c in hc)
emit("CONTRACTCONSTR", ok_hc,
     f"{len(hc)} hard_constraint(s) declared with name+check" if ok_hc else "hard_constraints must be a non-empty list, each with a name + a check from the universal vocabulary")
VOCAB={"traceless","symmetry","invariance","bounds","eig_bounds","feasibility","conservation","monotonicity","provenance","per_component_reported","structural"}
unknown=[c.get("check") for c in hc if isinstance(c,dict) and c.get("check") not in VOCAB]
if unknown: warn("CONTRACTVOCAB", f"constraint check(s) outside the universal vocabulary: {unknown} -> keep checks domain-agnostic, not bespoke")
PY
)
  while IFS='|' read -r name verdict msg; do [ -n "$name" ] && row "$name" "$verdict" "$msg"; done <<< "$out"
}

_checkmesh_log_stale() { # why <case>/log.checkMesh does not describe the current mesh, or nothing if it does. The
  # mesh's own counts (the owner file's note) are the definite test. Time counts only past 2 minutes: a `cp -r` of a
  # case (cfd-adapt-case) scrambles mtimes by seconds, a re-mesh comes later. A same-count re-mesh within 2 minutes
  # is not caught.
  python3 - "$1" <<'PY'
import gzip, os, re, sys
d = sys.argv[1]; log = os.path.join(d, "log.checkMesh"); pm = os.path.join(d, "constant", "polyMesh")
text = open(log, errors="replace").read()
for owner in ("owner", "owner.gz"):
    p = os.path.join(pm, owner)
    if os.path.isfile(p):
        with (gzip.open(p, "rt", errors="replace") if owner.endswith(".gz") else open(p, errors="replace")) as f:
            note = dict(re.findall(r"\bn(Points|Cells|Faces):(\d+)", f.read(4096)))
        for key in ("Points", "Faces", "Cells"):
            m = re.search(r"^\s*%s:\s*(\d+)" % key.lower(), text, re.M)
            if key in note and m and m.group(1) != note[key]:
                sys.exit(print("its %s: %s, the mesh's (constant/polyMesh/%s): %s" % (key.lower(), m.group(1), owner, note[key])))
        break
t = os.path.getmtime(log)
for name in ("points", "faces", "owner", "neighbour"):
    for p in (os.path.join(pm, name), os.path.join(pm, name + ".gz")):
        if os.path.isfile(p) and os.path.getmtime(p) > t + 120:
            sys.exit(print("constant/polyMesh/%s was written %d s after it" % (os.path.basename(p), os.path.getmtime(p) - t)))
PY
}

_extent_class() { # _extent_class <measured> <expected> -> "PASS|WARN|FAIL <percent off>" for MESHVOL/MESHAREA. The expected
  # value is computed by hand before the mesh exists (curved walls, a provided grid's far field), so only a gross miss
  # is clear evidence: within 1% PASS, to 10% WARN, beyond 10% FAIL (the #265 half-filled mesh was ~50% off).
  awk -v t="$1" -v e="$2" 'BEGIN{d=(t-e)/e; d=(d<0?-d:d); printf "%s %.3g\n", (d>0.10?"FAIL":(d>0.01?"WARN":"PASS")), 100*d}'
}

check_meshcheck() { # MESH PREFLIGHT (the BFS #141 net): a CONVERTED grid is valid ONLY if cells≈expected, ZERO
  # illegal cells, and NAMED patches exist (not a lone defaultFaces). Catches the -2D-on-3D-grid break
  # (6,400 vs 79,872 cells + 126 illegal + 1 patch) BEFORE a queue round-trip. OF-free: reads the mesh's
  # own files (owner FoamFile note + boundary) and any log.checkMesh; runs checkMesh live only if on PATH.
  # args: <case_dir> [min_cells] [comma,sep,expected,patches] [aspect_ratio_warn_ceiling=1e5] [--domain-volume <m3>]
  #       [--domain-area <m2>]
  #   NOTE: aspect ratio is WARN-only (never a hard-fail) — see the CAUTIONARY block. Tier-1 = truly-broken topology
  #   (negative/zero cell volume, inside-out face pyramids, zero/collapsed face area, open or illegal cells,
  #   out-of-range face vertices). Tier-2 =
  #   solver-killers (non-orth >85, skewness >20). checkMesh's OWN aspect-ratio number already EXCLUDES the empty
  #   (spanwise) direction (primitiveMeshTools::cellClosedness, meshD[dir]==1), so it is the true in-plane stretch.
  #   --domain-volume: the volume the mesh must fill (m^3), from the plan's physics_and_modeling.domain_volume_m3 (3D).
  #   --domain-area: a 2D mesh's area (m^2) = its total volume / its extent along the empty direction, so the span the
  #   worker chose does not count. Flags, not further positions, so the optional positions stay as they were.
  local dvol="" darea="" _pos=()
  while [ $# -gt 0 ]; do case "$1" in
    --domain-volume) dvol="${2:-}"; shift; [ $# -gt 0 ] && shift;;
    --domain-volume=*) dvol="${1#*=}"; shift;;
    --domain-area) darea="${2:-}"; shift; [ $# -gt 0 ] && shift;;
    --domain-area=*) darea="${1#*=}"; shift;;
    *) _pos+=("$1"); shift;;
  esac; done
  set -- ${_pos[@]+"${_pos[@]}"}
  local D="${1:-}" mincells="${2:-0}" want="${3:-}" armax="${4:-100000}"; GATE_CASE="$D"
  echo "### gate.sh meshcheck: $D (min_cells=${mincells:-none}, expect_patches=${want:-any-named}${dvol:+, domain_volume=$dvol m^3}${darea:+, domain_area=$darea m^2})"
  [ -d "$D/constant/polyMesh" ] || { row MESH FAIL "no constant/polyMesh in $D — mesh not converted/staged"; return 9; }
  local cmlog="" ncells="" illegal="" stale=""
  # A log.checkMesh from an earlier mesh is never read: its numbers would pass or fail the wrong mesh.
  if [ -f "$D/log.checkMesh" ]; then stale="$(_checkmesh_log_stale "$D")"; [ -n "$stale" ] || cmlog=$(cat "$D/log.checkMesh"); fi
  if [ -z "$cmlog" ] && command -v checkMesh >/dev/null 2>&1; then cmlog=$(cd "$D" && checkMesh -allGeometry -allTopology -constant 2>/dev/null)
    [ -z "$stale" ] || echo "  (log.checkMesh is from an earlier mesh: $stale — checkMesh was run live instead)"
  elif [ -n "$stale" ]; then
    row MESHLOG FAIL "log.checkMesh is from an earlier mesh ($stale), so it is not read. Re-run checkMesh -allGeometry -allTopology > log.checkMesh in the case, then meshcheck again"
  fi
  if [ -n "$cmlog" ]; then
    ncells=$(printf '%s\n' "$cmlog" | grep -oE 'cells:[[:space:]]*[0-9]+' | grep -oE '[0-9]+' | head -1)
    illegal=$(printf '%s\n' "$cmlog" | grep -iE 'illegal cells.*number of cells:[[:space:]]*[0-9]+' | grep -oE '[0-9]+' | tail -1)
  fi
  [ -z "$ncells" ] && [ -f "$D/constant/polyMesh/owner" ] && ncells=$(grep -oE 'nCells:[0-9]+' "$D/constant/polyMesh/owner" | grep -oE '[0-9]+' | head -1)
  # --- cell count ---
  if [ -n "$ncells" ]; then
    if [ "${mincells:-0}" -gt 0 ] && [ "$ncells" -lt "$mincells" ]; then
      row MESHCELLS FAIL "nCells=$ncells < expected ~$mincells — conversion WRONG (usually -2D passed to a 3D Plot3D grid, or wrong block read). The backstep bug made 6,400 vs 79,872. Fix the plot3dToFoam flag (cfd-initial-mesh §4a) and reconvert; never submit this."
    else row MESHCELLS PASS "nCells=$ncells${mincells:+ (>= ~$mincells)}"; fi
  else row MESHCELLS WARN "could not read nCells (no checkMesh + no owner note) — run checkMesh before submit"; fi
  # --- illegal cells ---
  if [ -n "$illegal" ] && [ "$illegal" -gt 0 ]; then
    row MESHILLEGAL FAIL "checkMesh: $illegal ILLEGAL cells (<4 faces / out-of-range) — broken conversion; never submit. Reconvert with the correct flags (§4a)."
  elif [ -n "$cmlog" ]; then row MESHILLEGAL PASS "no illegal cells"
  else row MESHILLEGAL WARN "no checkMesh output (OF not sourced + no log.checkMesh) — run checkMesh before submit"; fi
  # --- domain extent (MESHVOL 3D, MESHAREA 2D): a mesh that fills only part of the domain (a swapped grading triplet,
  #     a wrong block extent) has legal cells and good quality, so only its total volume shows it. checkMesh prints
  #     "Total volume = V." (the number ends before the sentence's full stop); -allTime/-allRegions print several, which
  #     count only when they agree. Within 1% PASS, to 10% WARN, beyond FAIL (_extent_class).
  local tvs="" tvn=0 tvol="" isnum='BEGIN{exit !(v ~ /^[+]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][-+]?[0-9]+)?$/ && v+0 > 0)}'
  if [ -n "$cmlog" ]; then
    tvs=$(printf '%s\n' "$cmlog" | grep -oE 'Total volume[[:space:]]*=[[:space:]]*[-+]?[0-9]*\.?[0-9]+([eE][-+]?[0-9]+)?' | sed -E 's/.*=[[:space:]]*//')
    tvn=$(printf '%s' "$tvs" | grep -c .)
    tvol=$(printf '%s\n' "$tvs" | awk 'NF{if(n++==0)f=$1; else {d=$1-f; if(d<0)d=-d; if(d>1e-6*(f<0?-f:f))bad=1}} END{if(n && !bad)print f}')
  fi
  local tvwhy=""
  if [ "$tvn" -eq 0 ]; then tvwhy="no 'Total volume' found in the checkMesh output — run checkMesh -allGeometry -allTopology > log.checkMesh in the case, then meshcheck again"
  elif [ -z "$tvol" ]; then tvwhy="the checkMesh output holds $tvn 'Total volume' lines that disagree ($(printf '%s' "$tvs" | tr '\n' ' ')) — ambiguous (-allTime/-allRegions?); run checkMesh -allGeometry -allTopology > log.checkMesh for the one mesh, then meshcheck again"; fi
  if [ -z "$dvol" ] && [ -z "$darea" ]; then
    row MESHVOL WARN "no expected domain volume given — pass the plan's physics_and_modeling.domain_volume_m3 (--domain-volume <m3>; a 2D mesh: its area, --domain-area <m2>) so a mesh that fills only part of the domain is caught"
  elif [ -n "$dvol" ]; then
    if ! awk -v v="$dvol" "$isnum"; then
      row MESHVOL WARN "expected domain volume '$dvol' is not a positive number of m^3 — pass the plan's physics_and_modeling.domain_volume_m3 (--domain-volume <m3>)"
    elif [ -n "$tvwhy" ]; then row MESHVOL WARN "expected domain volume $dvol m^3 given, but $tvwhy"
    else
      local vst vrel; read -r vst vrel <<<"$(_extent_class "$tvol" "$dvol")"
      case "$vst" in
        PASS) row MESHVOL PASS "mesh total volume $tvol m^3 matches the expected domain volume $dvol m^3 (${vrel}% off, within 1%)";;
        WARN) row MESHVOL WARN "mesh total volume $tvol m^3 vs expected domain volume $dvol m^3 (${vrel}% off: beyond 1%, within 10%) — check the expected value (a hand-computed volume misses curved walls or a provided grid's far field) and the mesh extent; a 2D mesh compares its area (--domain-area <m2>)";;
        *)    row MESHVOL FAIL "mesh total volume $tvol m^3 vs expected domain volume $dvol m^3 (${vrel}% off, > 10%) — the mesh does not span the domain (a swapped grading triplet, a wrong block extent); fix the mesh before submit (a 2D mesh whose span is not the plan's: compare --domain-area <m2>)";;
      esac
    fi
  fi
  if [ -n "$darea" ]; then
    if ! awk -v v="$darea" "$isnum"; then
      row MESHAREA WARN "expected domain area '$darea' is not a positive number of m^2 — pass the 2D domain's area (--domain-area <m2>)"
    elif [ -n "$tvwhy" ]; then row MESHAREA WARN "expected domain area $darea m^2 given, but $tvwhy"
    else
      # "Mesh has 2 geometric (non-empty/wedge) directions (1 1 0)" (older releases print -1 for the empty direction)
      # and "Overall domain bounding box (x0 y0 z0) (x1 y1 z1)": area = total volume / the box's extent along it.
      local gd box ar; gd=$(printf '%s\n' "$cmlog" | grep -E 'geometric \(non-empty/wedge\) directions' | sed -E 's/^[[:space:]]+//' | sort -u)
      box=$(printf '%s\n' "$cmlog" | grep -E 'Overall domain bounding box' | sed -E 's/^[[:space:]]+//' | sort -u)
      if [ "$(printf '%s' "$gd" | grep -c .)" -ne 1 ] || [ "$(printf '%s' "$box" | grep -c .)" -ne 1 ]; then ar="UNREAD"
      else ar=$(awk -v gd="$gd" -v box="$box" -v v="$tvol" 'BEGIN{
          n = gd; sub(/.*Mesh has /, "", n); n = n + 0
          c3 = gd; sub(/.*directions *\(/, "", c3); sub(/\).*/, "", c3); k = split(c3, c, " ")
          b = box; sub(/.*box *\(/, "", b); gsub(/[()]/, " ", b); m = split(b, x, " ")
          if (n != 2) { print "NOT2D " n; exit }
          if (k != 3 || m != 6) { print "UNREAD"; exit }
          e = 0; for (i = 1; i <= 3; i++) if (c[i] + 0 <= 0) { e++; dir = i }
          if (e != 1 || x[dir + 3] - x[dir] <= 0) { print "UNREAD"; exit }
          printf "AREA %.6g %s %.6g\n", v / (x[dir + 3] - x[dir]), substr("xyz", dir, 1), x[dir + 3] - x[dir] }'); fi
      local atag aval adir aext; read -r atag aval adir aext <<<"$ar"
      if [ "$atag" = NOT2D ]; then
        row MESHAREA WARN "the mesh is not 2D (checkMesh: $aval geometric directions) — the area check is for a 2D mesh; pass the domain volume instead (--domain-volume <m3>)"
      elif [ "$atag" != AREA ]; then
        row MESHAREA WARN "cannot read the empty direction and the bounding box from the checkMesh output (one 'Mesh has 2 geometric (non-empty/wedge) directions (…)' and one 'Overall domain bounding box' line) — area not checked; run checkMesh -allGeometry -allTopology > log.checkMesh, then meshcheck again"
      else
        local ast arel; read -r ast arel <<<"$(_extent_class "$aval" "$darea")"
        case "$ast" in
          PASS) row MESHAREA PASS "mesh area $aval m^2 (total volume $tvol m^3 over its $adir extent $aext m) matches the expected domain area $darea m^2 (${arel}% off, within 1%)";;
          WARN) row MESHAREA WARN "mesh area $aval m^2 (total volume $tvol m^3 over its $adir extent $aext m) vs expected domain area $darea m^2 (${arel}% off: beyond 1%, within 10%) — check the expected value (a hand-computed area misses curved walls or a provided grid's far field) and the mesh extent";;
          *)    row MESHAREA FAIL "mesh area $aval m^2 (total volume $tvol m^3 over its $adir extent $aext m) vs expected domain area $darea m^2 (${arel}% off, > 10%) — the mesh does not span the domain (a swapped grading triplet, a wrong block extent); fix the mesh before submit";;
        esac
      fi
    fi
  fi
  # === MESH-QUALITY GATE (two-tier — parse the NUMBERS, never trust the "Mesh OK" summary line). Tier-1
  #     degenerate topology → ALWAYS FAIL; Tier-2 metrics → FAIL above the hard threshold, else WARN. y+/first-cell
  #     spacing is SOLUTION-dependent → the post-run `gate.sh yplus`, not here. This is the gate #159 slipped. ===
  if [ -n "$cmlog" ]; then
    # --- TIER 1: degenerate topology (solver crashes / garbage) → ALWAYS FAIL, asserted explicitly ---
    local t1=""
    printf '%s\n' "$cmlog" | grep -qiE '(negative|zero).{0,20}cell volume|cell volume.{0,20}(negative|zero)|negative volume cell|min(imum)? volume[^.]*=[[:space:]]*-' && t1="$t1 negative/zero-cell-volume"
    printf '%s\n' "$cmlog" | grep -qiE 'incorrectly[- ]oriented' && t1="$t1 inside-out-face-pyramids"   # ONLY the FAILURE line ("...incorrectly oriented"); NEVER "Face pyramids OK." (the old |face-pyramid alt false-failed EVERY good mesh)
    printf '%s\n' "$cmlog" | grep -qiE '(negative|zero).{0,20}face area' && t1="$t1 zero/negative-face-area"
    # Skip the per-patch topology rows: OF-10 prints "ok (non-closed singly connected)" for every open patch of a GOOD
    # mesh. Not "***"-only: the illegal-cell and out-of-range face-vertex failures print without "***".
    printf '%s\n' "$cmlog" | grep -viE 'singly connected' | grep -qiE 'not closed|non[- ]?closed|open cells found|out[- ]of[- ]range' && t1="$t1 open/illegal-cells-or-faces"
    # OF-10 prints boundary openness as a VECTOR "(x y z)" and fails on cmptMax(|component|). Parse the MAX
    # magnitude across ALL components — a first-number parse silently misses a hole in the y/z boundary face.
    local op; op=$(printf '%s\n' "$cmlog" | grep -iE 'boundary openness' | head -1 | grep -oE '[-+]?[0-9]*\.?[0-9]+([eE][-+]?[0-9]+)?' | awk '{v=($1<0?-$1:$1); if(v>m)m=v} END{printf "%g", m+0}')
    [ -n "$op" ] && awk "BEGIN{exit !($op+0 > 1e-6)}" 2>/dev/null && t1="$t1 boundary-openness=$op(broken)"
    # (small determinant + concave cells are CAUTIONARY → WARN in the block below, NOT always-FAIL Tier-1: the
    #  proven CFL3D-validated NACA mesh carries 3230 small-det + 212 concave cells and still converges cleanly.)
    if [ -n "$t1" ]; then row MESHTOPO FAIL "DEGENERATE topology (Tier-1):$t1 — the solver will crash / produce garbage; never submit. Repair/reconvert the mesh."
    else row MESHTOPO PASS "no degenerate topology (volumes/pyramids/face-areas/closure/determinant)"; fi

    # --- TIER 2: numeric quality (FAIL above the hard threshold, else WARN) ---
    local no; no=$(printf '%s\n' "$cmlog" | grep -iE 'non-orthogonality Max' | sed -E 's/.*Max:?[[:space:]]*([0-9]+(\.[0-9]+)?).*/\1/' | head -1)
    if [ -n "$no" ]; then
      if   awk "BEGIN{exit !($no+0 > 85)}"; then row MESHNONORTH FAIL "max non-orthogonality ${no}° > 85 — near-degenerate (→90°); the non-orthogonal correction breaks down and the pressure-Poisson solve diverges. Fix the mesh. (70–85° is a CONDITIONAL pass — see NONORTHFIX.)"
      elif awk "BEGIN{exit !($no+0 > 65)}"; then row MESHNONORTH WARN "max non-orthogonality ${no}° > 65 — usable BUT the case MUST carry nNonOrthogonalCorrectors (see NONORTHFIX)"
      else row MESHNONORTH PASS "max non-orthogonality ${no}°"; fi
    fi
    local sk; sk=$(printf '%s\n' "$cmlog" | grep -iE 'Max skewness' | sed -E 's/.*skewness[[:space:]]*=?[[:space:]]*([0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?).*/\1/' | head -1)   # exponent group: a near-collapsed cell prints skewness in sci-notation (1.5e+06)
    if [ -n "$sk" ]; then
      if   awk "BEGIN{exit !($sk+0 > 20)}"; then row MESHSKEW FAIL "max skewness ${sk} > 20 — degenerate face-center miss; fix the mesh."
      elif awk "BEGIN{exit !($sk+0 > 4)}"; then row MESHSKEW WARN "max skewness ${sk} > 4 (OpenFOAM internal-face fail) — OK only if on boundary faces (<20); verify"
      else row MESHSKEW PASS "max skewness ${sk}"; fi
    fi
    # === CAUTIONARY METRICS (WARN-only, NEVER a hard-fail) — aspect ratio, small determinant, concave cells ===
    # Aspect ratio is the WRONG hard-fail metric: the proven, CFL3D-validated NACA mesh reports Max aspect ratio
    # 2.64e7 (verified by real checkMesh on Anvil) and converges cleanly. checkMesh's OWN number already EXCLUDES the
    # empty/spanwise direction (primitiveMeshTools::cellClosedness, guarded by meshD[dir]==1), so it IS the true
    # in-plane stretch — and the worst cell is typically a resolved-BL cell or a far-field/wake-cut cell in dead
    # free-stream (harmless). The REAL degeneracy tests are Tier-1 (pyramids/volumes/closure) + the post-run
    # convergence/residualfloor gate. (#159 was NOT caused by aspect ratio — a same-AR proven mesh converges.)
    local ar; ar=$(printf '%s\n' "$cmlog" | grep -iE 'Max aspect ratio' | head -1 | sed -E 's/.*aspect ratio[ =:]+([0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?).*/\1/')
    if [ -n "$ar" ]; then
      if   awk "BEGIN{exit !($ar+0 > $armax)}" 2>/dev/null; then row MESHASPECT WARN "Max aspect ratio $ar (> ${armax}) — VERY high, CAUTIONARY only (NOT a fail). Cross-check MESHTOPO (pyramids/volumes) + the post-run convergence gate; if those pass this is a resolved-BL or far-field/wake-cut cell (OF already excludes the empty span), not a defect."
      elif awk "BEGIN{exit !($ar+0 > 10000)}" 2>/dev/null; then row MESHASPECT WARN "Max aspect ratio $ar (>1e4) — normal for a wall-resolved BL; informational."
      else row MESHASPECT PASS "Max aspect ratio $ar"; fi
    fi
    local ndet; ndet=$(printf '%s\n' "$cmlog" | grep -iE 'small determinant' | grep -oiE 'number of cells:?[[:space:]]*[0-9]+' | grep -oE '[0-9]+' | tail -1)
    printf '%s\n' "$cmlog" | grep -qiE 'small determinant' && row MESHDET WARN "checkMesh: cells with small determinant (<1e-3)${ndet:+, ~$ndet cells} — cautionary (slivers); acceptable if MESHTOPO + convergence pass (proven NACA mesh: 3230, converges)."
    local ncc; ncc=$(printf '%s\n' "$cmlog" | grep -iE 'concave cells' | grep -oiE 'number of cells:?[[:space:]]*[0-9]+' | grep -oE '[0-9]+' | tail -1)
    [ -n "$ncc" ] && [ "${ncc:-0}" -gt 0 ] && row MESHCONCAVE WARN "checkMesh: $ncc concave cells (face-plane test) — cautionary; acceptable if MESHTOPO + convergence pass (proven NACA mesh: 212)."
    local ver; ver=$(printf '%s\n' "$cmlog" | grep -iE 'max.*volume ratio|cell volume ratio' | grep -oE '[0-9.eE+-]+' | tail -1)
    [ -n "$ver" ] && awk "BEGIN{exit !($ver+0 > 50)}" 2>/dev/null && row MESHVOLEXP WARN "adjacent cell volume-expansion ratio $ver > 50 — large jumps hurt gradient accuracy; check the wall→far-field transition."
  fi

  # --- TIER 3 cross-check: a high-non-orth MESH requires the SETUP to carry nNonOrthogonalCorrectors (fail the SETUP) ---
  if [ -n "${no:-}" ] && awk "BEGIN{exit !($no+0 > 70)}" 2>/dev/null; then
    local nc; nc=$(grep -oE 'nNonOrthogonalCorrectors[[:space:]]+[0-9]+' "$D/system/fvSolution" 2>/dev/null | grep -oE '[0-9]+' | head -1)
    if [ -z "$nc" ] || [ "$nc" -lt 1 ]; then row MESHNONORTHFIX FAIL "max non-orthogonality ${no}° > 70 but nNonOrthogonalCorrectors=${nc:-0} — the SETUP must carry ≥1 corrector for this mesh (add nNonOrthogonalCorrectors 1–2 to the SIMPLE/PIMPLE dict)."
    else row MESHNONORTHFIX PASS "non-orth ${no}° covered by nNonOrthogonalCorrectors=$nc"; fi
  fi
  # --- named patches (not a lone defaultFaces) ---
  local B="$D/constant/polyMesh/boundary"
  if [ -f "$B" ]; then
    local names; names=$(awk '
      /^[[:space:]]*[A-Za-z_][A-Za-z0-9_]*[[:space:]]*$/ { cand=$1 }
      /^[[:space:]]*\{/ { if(cand!="" && cand!="FoamFile"){print cand}; cand="" }' "$B" 2>/dev/null | sort -u | tr '\n' ' ')
    local npatch; npatch=$(printf '%s' "$names" | wc -w)
    if [ "$npatch" -le 1 ] && printf '%s' "$names" | grep -qiw defaultFaces; then
      row MESHPATCH FAIL "only 'defaultFaces' — plot3dToFoam never split named patches; the run cannot apply inlet/outlet/wall BCs. Split defaultFaces by location (cfd-initial-mesh §4b)."
    elif [ -n "$want" ]; then
      local miss="" p; local OIFS="$IFS"; IFS=,; for p in $want; do IFS="$OIFS"; printf '%s ' "$names" | grep -qiw "$p" || miss="$miss $p"; IFS=,; done; IFS="$OIFS"
      [ -n "$miss" ] && row MESHPATCH FAIL "missing expected patch(es):$miss (have: $names) — define them before submit." || row MESHPATCH PASS "expected patches present: $names"
    else row MESHPATCH PASS "$npatch named patches: $names"; fi
  else row MESHPATCH FAIL "no constant/polyMesh/boundary"; fi
}

check_freshcheck() { # INTEGRITY (the #150 net): a result counts as a REAL FRESH solve only if it (1) iterated
  # enough, (2) has a finite+physical QoI, and (3) has a wall-time CONSISTENT with the iteration count. Rejects
  # the three #150 failure modes: copy-and-present-as-fresh (1932 iters that "ran" in 4s = #146 copied),
  # diverged (Cl=5e109), and collapsed/under-iterated (Cl~0 in 12-45 iters).
  # args: <case_dir> [min_iters] [walltime_s] [--qoi <file>]. --qoi names the QoI's history (absolute, or relative to
  # the case), the table `converged` judges. Without it the gate picks one: the newest forceCoeffs*.dat, else the
  # series `converged` picks (_qoi_history). The newest .dat by mtime was often yPlus.dat, written at write times only,
  # and a valid 2000-iteration run FAILed. The count is of unique times: a continuation repeats the times it restarts
  # from, and comment, header and blank lines are no samples.
  local qf="" _pos=()
  while [ $# -gt 0 ]; do case "$1" in
    --qoi)   qf="${2:-}"; shift; [ $# -gt 0 ] && shift;;
    --qoi=*) qf="${1#*=}"; shift;;
    *) _pos+=("$1"); shift;;
  esac; done
  set -- ${_pos[@]+"${_pos[@]}"}
  local D="${1:-}" mn="${2:-200}" wt="${3:-}"; GATE_CASE="$D"
  echo "### gate.sh freshcheck: $D (min_iters=$mn, walltime=${wt:-unknown}s${qf:+, QoI file $qf})"
  [ -d "$D" ] || { row FRESH FAIL "case dir not found: $D"; return 9; }
  local FC="" what
  if [ -n "$qf" ]; then
    case "$qf" in /*) FC="$qf";; *) FC="${D%/}/$qf";; esac
    [ -f "$FC" ] || { row FRESH FAIL "the named QoI file $qf is not a file (an absolute path, or one relative to the case)"; return 0; }
    what="$FC, the named QoI file"
  else
    FC=$(ls -t "$D"/postProcessing/*/*/forceCoeffs*.dat 2>/dev/null | head -1)
    [ -z "$FC" ] && FC="$(_qoi_history "$D")"
    what="$FC, the gate's own pick: name the QoI's history with --qoi <file> if this is not it"
  fi
  if [ -z "$FC" ]; then row FRESH WARN "no postProcessing QoI history (.dat) — cannot verify a real solve; register a QoI FO (cfd-convergence)"; return 0; fi
  local niter; niter=$(awk '!/^[[:space:]]*(#|$)/ && $1 ~ /^[-+]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][-+]?[0-9]+)?$/ {t[sprintf("%.15g", $1)]=1}
      END{n=0; for (k in t) n++; print n}' "$FC" 2>/dev/null)
  local val; val=$(grep -vE '^[[:space:]]*#' "$FC" 2>/dev/null | tail -1 | awk '{m=0; for(i=2;i<=NF;i++){v=$i+0; a=(v<0?-v:v); if(a==a && a>m)m=a} printf "%g", m}')
  # (1) enough iterations
  if [ "${niter:-0}" -lt "$mn" ]; then
    row FRESHITERS FAIL "only ${niter:-0} unique QoI times (< $mn) in $what — NOT a real converged solve (diverged/collapsed early, or a stub). A high-Re RANS solve needs ~1000s of iterations."
  else row FRESHITERS PASS "${niter} unique QoI times recorded in $what"; fi
  # (2) DIVERGED = the QoI blew up (non-finite / astronomically large). This is a GENERAL divergence test, not a
  #     per-quantity magnitude band: a real physical coefficient/force/pressure is far below 1e6; a diverged run
  #     explodes to ~1e9+/inf (issue #150 hit 5e109). Whether a FINITE value is the RIGHT physics is NOT this
  #     gate's job — that is the plan's pre-declared expected_behavior + the judge's recompute (case-general).
  if [ -z "$val" ]; then row FRESHFINITE WARN "could not parse final QoI from $(basename "$FC")"
  elif awk "BEGIN{v=$val+0; exit !(v>1e12 || v!=v)}" 2>/dev/null; then
    row FRESHFINITE FAIL "final |QoI|=$val is non-finite / a true divergence signature (>1e12; #150 hit 5e109) — the run DIVERGED. Apply the high-Re startup-robustness recipe (potentialFoam init + bounded schemes + low relaxation, cfd-case-setup A7b) and re-solve. (NOTE: this sentinel is deliberately far above ANY physical QoI incl. raw dimensional forces/pressures — whether a finite value is the RIGHT physics is the plan's expected_behavior + the judge's recompute, never this gate.)"
  else row FRESHFINITE PASS "final |QoI|=$val is finite (not diverged) — correctness vs expected is the judge's call"; fi
  # (3) wall-time consistent with the run (copy/no-op net). Judged on the solver log's LATEST run (after its last
  # `Exec :` banner), the run this job made. OpenFOAM prints that run's ClockTime, its wall seconds since it started,
  # and no run outlasts its job: a copied case carries the original's log (2000 iterations, ClockTime 25 s) into a
  # 2 s job. Without a ClockTime, the 0.01 s/iteration floor on the iterations that run solved (its `Time =` lines),
  # else on the QoI rows. The floor on rows alone passed a copy: a named table has one row per write, not per
  # iteration. The floor is not applied to solved iterations when a ClockTime exists: a genuine 2-rank pitzDaily ran
  # 0.009 s per iteration.
  local LG RUN="" nsolv ct; LG=$(_solver_log "$D")
  [ -n "$LG" ] && RUN=$(awk '/^Exec[[:space:]]+:/ {n=0; ct=""} /^Time = / {n++}
      /ClockTime = / {for (i = 1; i < NF; i++) if ($i == "ClockTime") ct = $(i+2)} END {print n+0, ct}' "$LG" 2>/dev/null)
  read -r nsolv ct <<<"${RUN:-0}"
  local nwt="$niter" per="QoI rows"; [ "${nsolv:-0}" -gt 0 ] && { nwt="$nsolv"; per="iterations of the log's latest run"; }
  if [ -z "$wt" ]; then
    row FRESHWALLTIME WARN "no wall_time_s provided — record sacct Elapsed as wall_time_s so a copy/no-op (fast wall-time vs iterations) can be caught"
  elif [ -n "$LG" ] && [ "${nsolv:-0}" -eq 0 ]; then
    row FRESHWALLTIME FAIL "the latest run in $(basename "$LG") has no 'Time =' line: this job solved no iterations, so the results in the case are not its own. Solve the case genuinely in its OWN dir; never copy a prior converged case."
  elif [ -n "$ct" ] && awk -v c="$ct" -v w="$wt" 'BEGIN{exit !(c + 0 > w + 2)}' 2>/dev/null; then
    row FRESHWALLTIME FAIL "the latest run in $(basename "$LG") reports ClockTime ${ct}s for ${nsolv} iterations, longer than the job's wall time ${wt}s: this log was not written by this job — a COPY (a prior solve copied in, the #150 integrity bug), NOT a fresh solve. Solve the case genuinely in its OWN dir; never copy a prior converged case."
  elif [ -n "$ct" ]; then
    row FRESHWALLTIME PASS "the latest run in $(basename "$LG"): ${nsolv} iterations in ClockTime ${ct}s, within the job's wall time ${wt}s"
  elif [ "${nwt:-0}" -gt 0 ] && awk "BEGIN{exit !($wt/$nwt < 0.01)}" 2>/dev/null; then
    row FRESHWALLTIME FAIL "wall-time ${wt}s for ${nwt} ${per} = $(awk "BEGIN{printf \"%.4f\", $wt/$nwt}")s each — IMPOSSIBLY fast; this is a COPY / no-op (a converged case that 'ran' in seconds = a prior solve copied in, the #150 integrity bug), NOT a fresh solve. Solve the case genuinely in its OWN dir; never copy a prior converged case."
  elif [ "${nwt:-0}" -gt 0 ]; then row FRESHWALLTIME PASS "wall-time ${wt}s / ${nwt} ${per} is consistent with a genuine solve"
  else row FRESHWALLTIME WARN "no iterations to compare the wall time with: no solver log and no QoI rows"; fi
}

_run_start() { # _run_start <log>: when the log's latest solver run started, as YYYYMMDDHHMMSS, or nothing for a log
  # that holds no solver run. Read from OpenFOAM's banner (Exec / Date / Time), the last one that is not a -postProcess
  # run: a rerun that crashed at startup still has its banner, a renamed older log keeps its older one, and a
  # post-processing run appended later is not a solve. A log without a banner counts by its mtime if it started a time
  # loop. File times alone misled: an appended -postProcess run made the first job's log the newest.
  local k
  k=$(grep -E '^(Exec|Date|Time) +:' "$1" 2>/dev/null | awk '
    BEGIN { n = split("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec", M, " "); for (i = 1; i <= n; i++) mon[M[i]] = sprintf("%02d", i) }
    /^Exec/ { pp = ($0 ~ /-postProcess/) }
    /^Date/ { d = ($3 in mon) ? sprintf("%04d%s%02d", $5, mon[$3], $4) : "" }
    /^Time/ { if (!pp && d != "") { t = $3; gsub(":", "", t); if (t ~ /^[0-9][0-9][0-9][0-9][0-9][0-9]$/) last = d t } }   # mawk: no {6}
    END { if (last != "") print last }')
  if [ -n "$k" ]; then printf '%s' "$k"
  elif grep -q -m1 'Starting time loop' "$1" 2>/dev/null; then date -r "$1" +%Y%m%d%H%M%S; fi
}

_solver_log() { # THE SOLVER'S LOG, not the newest log. A case dir also holds postProcess / foamToVTK / wrapper logs
  # written AFTER the solve; picking the newest `log.*` read those, so every solver signature came back absent and the
  # rows WARNed while the gate printed PASS (found on 27 verified cases). Order: of log.<application> named in
  # system/controlDict and its suffixed logs (`runApplication -s 2 <app>` writes log.<app>.2 for a continuation in a new
  # job), the one whose latest solver run started last (_run_start), log.<app> on a tie; else log.<app>; else the
  # newest log.*Foam that is not a utility; else the newest log.* containing solver iterations. Prints nothing when no
  # solver log exists, and every caller treats that as a FAIL.
  local D="$1" app f x k best=""
  app=$(sed -n 's/^[[:space:]]*application[[:space:]]\{1,\}\([A-Za-z0-9_]\{1,\}\)[[:space:]]*;.*/\1/p' "$D/system/controlDict" 2>/dev/null | head -1)
  if [ -n "$app" ]; then
    f=""
    for x in "$D/log.$app" "$D/log.$app".*; do
      [ -f "$x" ] || continue
      k=$(_run_start "$x"); [ -n "$k" ] || continue
      if [ -z "$best" ] || [[ "$k" > "$best" ]]; then best="$k"; f="$x"; fi
    done
    [ -z "$f" ] && [ -f "$D/log.$app" ] && f="$D/log.$app"
    if [ -n "$f" ]; then echo "$f"; return 0; fi
  fi
  f=$(ls -t "$D"/log.*Foam 2>/dev/null | grep -viE 'decomposePar|reconstructPar|blockMesh|checkMesh|potentialFoam' | head -1)
  if [ -n "$f" ]; then echo "$f"; return 0; fi
  for f in $(ls -t "$D"/log.* 2>/dev/null); do
    grep -q -m1 'Solving for' "$f" 2>/dev/null && { echo "$f"; return 0; }
  done
  return 0
}

_open_patches() { # the names of the case's `type patch;` boundaries with faces (inlets, outlets, open sides), or nothing
  # on a closed or periodic domain (walls, symmetry, empty, cyclic, wedge only) or with no boundary file. The union
  # over the reconstructed constant/polyMesh/boundary and every processor*'s (a patch can have faces on some
  # subdomains only, and a case kept decomposed has no reconstructed file).
  local bs=() f
  for f in "$1/constant/polyMesh/boundary" "$1"/processor*/constant/polyMesh/boundary; do [ -f "$f" ] && bs+=("$f"); done
  [ "${#bs[@]}" -gt 0 ] || return 0
  py - "${bs[@]}" <<'PY'
import re, sys
names = []
for path in sys.argv[1:]:
    t = re.sub(r"/\*.*?\*/|//[^\n]*", "", open(path, errors="replace").read(), flags=re.S)
    for name, body in re.findall(r"([^\s{}()]+)\s*\{([^{}]*)\}", t):
        nf = re.search(r"\bnFaces\s+(\d+)", body)
        if re.search(r"\btype\s+patch\s*;", body) and (nf is None or int(nf.group(1)) > 0) and name not in names:
            names.append(name)
print(" ".join(names))
PY
}

_massbalance() { # _massbalance <case_dir> <tol%> [<open patches>]: the net mass flux over the open boundaries as a
  # fraction of the throughput, from the flux FOs (patchFlowRate / surfaceFieldValue sum(phi); sign convention:
  # outflow +, inflow -). Only an FO on a boundary patch counts, read from its `# Region type : patch <name>` header,
  # and with the open patches given (_open_patches) only those: a faceZone or interior flow-rate monitor carries the
  # throughput itself, and adding it made a conserved run read 100 % imbalanced. One FO per patch, its latest time
  # folder (a continuation starts a second one). Prints "PASS|FAIL<TAB>net, its %, each flux"; "WARN<TAB>why" when
  # an open patch has no flux FO or fewer than two patches carry one (no balance to judge); "NONE<TAB>" with none.
  # Shared by `conservation` (MASSBALANCE) and runcheck's RUNCONS on an open domain.
  local FLUX; FLUX=$(ls "$1"/postProcessing/*/*/surfaceFieldValue.dat 2>/dev/null)
  py - "$2" "${3:-}" $FLUX <<'PY'
import sys, re, os
tol, opened = float(sys.argv[1]), sys.argv[2].split()
latest, ignored = {}, []
for f in sys.argv[3:]:
    fo, t = os.path.basename(os.path.dirname(os.path.dirname(f))), os.path.basename(os.path.dirname(f))
    try: tv = float(t)
    except ValueError: tv = -1.0
    try:
        header, region, last = "", None, None
        for line in open(f, errors="replace"):
            s = line.strip()
            if s.startswith('#'):
                header = s
                m = re.match(r"#\s*Region type\s*:\s*(\S+)\s+(\S+)", s)
                if m: region = m.groups()
                continue
            p = s.split()
            if p:
                try: last = float(p[-1])
                except ValueError: pass
    except Exception: continue
    if last is None or not re.search(r'phi|flowRate|flux', header, re.I): continue
    if region is None or region[0] != "patch" or (opened and region[1] not in opened):
        ignored.append(fo); continue
    if region[1] not in latest or tv > latest[region[1]][0]: latest[region[1]] = (tv, last)
if not latest: print("NONE\t"); sys.exit(0)
vals = sorted((n, v) for n, (_t, v) in latest.items())
detail = ", ".join("%s=%.3g" % nv for nv in vals) + ("; not an open patch, not counted: %s" % ", ".join(sorted(set(ignored))) if ignored else "")
miss = [n for n in opened if n not in latest]
if miss:
    print("WARN\tno flux FO on the open patch(es) %s, so the balance cannot be closed [%s]" % (", ".join(miss), detail)); sys.exit(0)
if len(vals) < 2:
    print("WARN\tonly %s carries a flux FO: no inflow/outflow pair to balance [%s]" % (vals[0][0], detail)); sys.exit(0)
net = sum(v for _, v in vals); through = max(abs(v) for _, v in vals) or 1e-30
rel = 100 * abs(net) / through; ok = rel <= tol
print("%s\tnet=%.2g = %.2f%% of throughput (%s %.1f%%) [%s]" % ("PASS" if ok else "FAIL", net, rel, "<=" if ok else ">", tol, detail))
PY
}

check_runcheck() { # THE RUN'S MECHANICAL SIGNATURES, IN ONE CALL. The worker previously made five separate
  # tool calls (tail the log, grep nProcs, grep "solution converged", grep "Finalising parallel run", cat the
  # QoI history) and then applied a four-part rule by hand. Every part of that is mechanical, and the worker is
  # the most expensive agent in the system by turn count, so it belongs in one command that returns a verdict.
  # Pair with `gate.sh converged <case>` for the QoI-plateau half; this covers the parallel/shutdown/preprocess
  # half. args: <case_dir> [expected_ranks]
  local D="$1" WANT="${2:-}"
  echo "### gate.sh runcheck: $D"
  [ -d "$D" ] || { row RUN FAIL "case dir not found: $D"; return 9; }
  local LOG; LOG=$(_solver_log "$D")
  [ -z "$LOG" ] && { row RUNLOG FAIL "no solver log in $D (log.<application> from system/controlDict, a log.*Foam, or any log with 'Solving for' lines) — nothing to verify; a run with no log is not a run"; return 1; }
  row RUNLOG PASS "solver log: $(basename "$LOG") (the solver's log, not merely the newest log.*)"

  # (1) did it actually decompose across ranks? "ran in parallel" is a claim; nProcs is the record.
  local NP; NP=$(grep -m1 -oE 'nProcs[[:space:]]*:[[:space:]]*[0-9]+' "$LOG" 2>/dev/null | grep -oE '[0-9]+$')
  if [ -z "$NP" ]; then
    row RUNPROCS WARN "no \`nProcs\` line in the log — a serial run, or the log is truncated. State which."
  elif [ -n "$WANT" ] && [ "$NP" != "$WANT" ]; then
    row RUNPROCS FAIL "ran on $NP rank(s), $WANT expected — the decomposition is not what was planned, so the wall time and the cost model are both wrong"
  else
    row RUNPROCS PASS "decomposed across $NP rank(s)"
  fi

  # (2) residual floor. Its ABSENCE is not failure: residualControl tighter than the physical floor reaches
  # endTime without the line. That is why this is a WARN that defers to the QoI plateau, never a FAIL.
  if grep -qE 'solution converged|SIMPLE solution converged' "$LOG" 2>/dev/null; then
    row RUNFLOOR PASS "solver reported its residual floor reached"
  else
    row RUNFLOOR WARN "no 'solution converged' line — residualControl may be tighter than the physical floor (16 of 27 verified cases print none). NOT a failure and NOT success: \`gate.sh residualfloor\` is the FAIL-capable decay guard and \`gate.sh converged\` decides on the QoI plateau"
  fi

  # (3) clean shutdown. A missing finalise with a populated log is a kill, an OOM or a node failure — all of
  # which leave plausible-looking partial output.
  if grep -qE 'Finalising parallel run|^End$' "$LOG" 2>/dev/null; then
    row RUNFINAL PASS "clean shutdown"
  else
    row RUNFINAL FAIL "no 'Finalising parallel run' / 'End' — the solver did not exit cleanly (killed, OOM, node failure, or wall limit). Partial output from an unclean exit still looks like output"
  fi
  # (3b) the LATEST run in the log. A continuation appends to the first run's log (`tee -a`: residualfloor reads the
  # whole history), so RUNFINAL finds the first run's `End` even when the continuation then FATALed. It did on
  # pitzDaily: its newest time folder held only wallShearStress (`cannot find file ".../p"`), and sacct said
  # COMPLETED. So nothing may follow the last `End` except a run that is still to end: a FATAL there, or a new run's
  # `Exec :` banner with no `End` after it, is a failed latest run.
  local LAST; LAST=$(awk '/Finalising parallel run|^End$/ {e=NR; f=0; s=0; next}
      /^Exec[[:space:]]+:/ {n++; if (e) s=NR}
      e && !f && /FOAM FATAL|MPI_Abort|MPI_ABORT/ {f=NR}
      END {print e+0, f+0, s+0, n+0}' "$LOG" 2>/dev/null)
  local _e _f _s _n; read -r _e _f _s _n <<<"${LAST:-0 0 0 0}"; [ "${_n:-0}" -gt 0 ] || _n=1   # a log with no banner holds one run
  if [ "${_e:-0}" -eq 0 ]; then
    row RUNLATEST N/A "no 'End' in the log: RUNFINAL covers it"
  elif [ "${_f:-0}" -gt 0 ]; then
    row RUNLATEST FAIL "a FATAL at line $_f of $(basename "$LOG"), after its last 'End' (line $_e): the latest run, a continuation appended to the log, crashed, and RUNFINAL read the earlier run's 'End'. Read that FATAL block; 'cannot find file \".../p\"' means the newest time folder held only a function object's field (the cfd-case-setup A6.1 block writes none: objects ();)"
  elif [ "${_s:-0}" -gt 0 ]; then
    row RUNLATEST FAIL "a run started at line $_s of $(basename "$LOG") (its 'Exec :' banner), after the last 'End' (line $_e), and never reached its own: the latest run was killed, ran out of memory or time, or is still running"
  else
    row RUNLATEST PASS "the latest of the $_n run(s) in $(basename "$LOG") ended cleanly"
  fi

  # (4) preprocessing. A FATAL here explains a solver failure that looks mysterious downstream.
  local PREP=""; for f in "$D"/log.blockMesh "$D"/log.decomposePar "$D"/log.checkMesh; do
    [ -f "$f" ] && grep -qE 'FOAM FATAL|FATAL ERROR' "$f" 2>/dev/null && PREP="$PREP $(basename "$f")"
  done
  if [ -n "$PREP" ]; then
    row RUNPREP FAIL "FATAL in preprocessing:$PREP — diagnose THIS before the solver log; a malformed decomposeParDict aborts MPI and the solver log then shows only the abort"
  else
    row RUNPREP PASS "no FATAL in blockMesh/decomposePar/checkMesh logs"
  fi

  # (6) CONSERVATION — the third signal of the dual gate, and the one it was missing. Low residuals and a flat
  # QoI can both hold while the solve is UNCONSERVED, and nothing else in the stack notices. OpenFOAM prints
  # the continuity errors every step, so the cheap leg costs one log read:
  #   global      ~ machine-zero  -> the step balances
  #   cumulative  not growing     -> no slow leak over the run
  # Judged over the FINAL window only. The cumulative error is a running sum from iteration 1, so first-vs-last
  # measures the start-up transient, not a leak: that rule failed the verified NASA hump (cumulative -0.0087 ->
  # -0.111) while its final-window drift was 1.0e-6. A leak is a ONE-SIGNED drift: the window's net change is a large
  # fraction of the local error summed over the same window. Thresholds from the 27 verified MITTCL cases: max
  # |global| in the window 7.7e-9 (limit 1e-6), max one-signed fraction 0.05 (limit 0.5), plus a 1e-8 noise floor.
  # Those limits hold on a periodic or closed domain only. On an OPEN one (a `type patch;` boundary: an inlet, an
  # outlet) the global error is the net boundary flux over the domain volume, a dimensional number: every stock
  # pitzDaily run sat at 1e-5 to 1e-3 and FAILed. There the STRONG leg decides instead, the relative inlet/outlet
  # balance `conservation` computes (_massbalance, 1 %), and with no flux FO to compute it the row WARNs.
  local CONSOUT="" OPEN=""
  command -v python3 >/dev/null 2>&1 && OPEN=$(_open_patches "$D")
  if [ -n "$OPEN" ]; then
    local MB; MB=$(_massbalance "$D" 1.0 "$OPEN")
    case "${MB%%$'\t'*}" in
      PASS) CONSOUT="PASS"$'\t'"open domain (${OPEN:0:60}): the inlet/outlet flux balances, ${MB#*$'\t'}";;
      FAIL) CONSOUT="FAIL"$'\t'"open domain (${OPEN:0:60}): mass flux IMBALANCE, ${MB#*$'\t'} — mass created or destroyed; check the BCs";;
      WARN) CONSOUT="WARN"$'\t'"open domain (${OPEN:0:60}): ${MB#*$'\t'} — register a patchFlowRate FO on each open patch (cfd-convergence Step 2) and run \`gate.sh conservation <case>\`";;
      *)    CONSOUT="WARN"$'\t'"open domain (${OPEN:0:60}): the log's continuity limits hold on periodic and closed domains only, and no inlet/outlet flux FO was found — register a patchFlowRate (or surfaceFieldValue sum(phi)) FO on each open patch (cfd-convergence Step 2) and run \`gate.sh conservation <case>\`";;
    esac
  elif command -v python3 >/dev/null 2>&1; then
    CONSOUT=$(py - "$LOG" <<'PY'
import re, sys
rows = re.findall(r"time step continuity errors : sum local = ([-0-9.eE+]+), global = ([-0-9.eE+]+), cumulative = ([-0-9.eE+]+)",
                  open(sys.argv[1], errors="replace").read())
if not rows:
    print("WARN\tno 'time step continuity errors' line — conservation not verifiable from this log; the gate then runs on two signals, not three"); sys.exit()
v = [(float(a), float(b), float(c)) for a, b, c in rows]
n = len(v); w = min(200, max(20, n // 10)); tail = v[-w:]
gmax = max(abs(g) for _, g, _ in tail)
drift = tail[-1][2] - tail[0][2]
lsum = sum(abs(s_) for s_, _, _ in tail)
frac = abs(drift) / lsum if lsum > 0 else 0.0
if gmax > 1e-6:
    print("FAIL\tglobal continuity error reaches %.2e in the last %d steps — the step does not balance. Low residuals and a flat QoI can BOTH hold on an unconserved solve; this is the leg that catches it" % (gmax, w))
elif abs(drift) > 1e-8 and frac > 0.5:
    print("FAIL\tcumulative continuity drifted %+.2e over the last %d steps and %.0f%% of the local error over them is one-signed — a slow leak, not noise" % (drift, w, 100 * frac))
else:
    print("PASS\tlast %d steps: max |global| %.1e, cumulative drift %+.1e (%.0f%% one-signed) — conserved" % (w, gmax, drift, 100 * frac))
PY
)
  fi
  if [ -z "$CONSOUT" ]; then
    row RUNCONS WARN "continuity not parsed (no python3, or an unreadable log)"
  else
    row RUNCONS "${CONSOUT%%$'\t'*}" "${CONSOUT#*$'\t'}"
  fi
  # (5) a solve that lasted seconds is not a solve, whatever the log says.
  local ET; ET=$(grep -oE 'ExecutionTime = [0-9.]+' "$LOG" 2>/dev/null | tail -1 | grep -oE '[0-9.]+')
  if [ -n "$ET" ]; then
    if awk -v t="$ET" 'BEGIN{exit !(t < 10)}'; then
      row RUNTIME FAIL "ExecutionTime ${ET}s — a solve this short did not converge anything; check it is not a copied or immediately-diverged case"
    else row RUNTIME PASS "ExecutionTime ${ET}s"; fi
  else
    row RUNTIME WARN "no ExecutionTime in the log"
  fi
  return 0
}

check_ofcheck() { # ENFORCE the PROJECT INVARIANT: every solve runs on OpenFOAM 10. FoamAgent is built on OF-10 and
  # BOTH Anvil and Perlmutter run source-built OF-10, so a system module like `openfoam/8` is the WRONG OpenFOAM —
  # its dict syntax + solver behaviour differ from the OF-10 the case was authored for (the #153 bug: the worker
  # `module load`ed openfoam/8 despite cfd-hpc-site forbidding it, and got a physically-invalid result). This is a
  # project-wide invariant, NOT a case-specific value. Run it pre-submit (script check) AND post-run (log check).
  # args: <case_dir>
  local D="$1"
  echo "### gate.sh ofcheck: $D (project invariant: OpenFOAM 10)"
  [ -d "$D" ] || { row OF FAIL "case dir not found: $D"; return 9; }
  # (1) PRE-SUBMIT: run/batch scripts must NOT `module load openfoam` — use the site's VERIFIED OF-10 source (cfd-hpc-site)
  local badmod; badmod=$(grep -rilE '^[[:space:]]*module[[:space:]]+load[[:space:]]+openfoam' "$D"/*.sh "$D"/*.slurm "$D"/Allrun* 2>/dev/null | head -1)
  if [ -n "$badmod" ]; then
    row OFMODULE FAIL "$(basename "$badmod") does \`module load openfoam\` — a SYSTEM OpenFOAM module (e.g. openfoam/8) is the WRONG version. Use the site's VERIFIED OF-10 source: \`plan.environment.of_source\` (the active site's row in HPC_SITES.md, skill cfd-hpc-site). Remove the module load and re-submit."
  else row OFMODULE PASS "no \`module load openfoam\` in run scripts (uses the site OF-10 source)"; fi
  # (2) POST-RUN: the solver log header records the ACTUAL OF version that ran — it MUST be 10
  local LOG; LOG=$(_solver_log "$D")
  if [ -z "$LOG" ]; then
    row OFVERSION WARN "no solver log yet — cannot confirm the OF version that ran; re-run ofcheck after the solve"
  else
    local ver; ver=$(grep -m1 -iE 'Version[[:space:]]*:' "$LOG" 2>/dev/null | sed -E 's/.*[Vv]ersion[[:space:]]*:[[:space:]]*v?([0-9]+).*/\1/')
    if ! printf '%s' "$ver" | grep -qE '^[0-9]+$'; then row OFVERSION WARN "could not read the OpenFOAM version from $(basename "$LOG") header"
    elif [ "$ver" = "10" ]; then row OFVERSION PASS "solver ran on OpenFOAM $ver (correct)"
    else row OFVERSION FAIL "solver ran on OpenFOAM $ver, NOT 10 — the project standard is OpenFOAM 10 (FoamAgent + both clusters). An OF-$ver result is INVALID (dict/solver differences); switch to the site OF-10 source (cfd-hpc-site) and re-run."; fi
  fi
}

check_converged() { # GENERALIZABLE QoI-plateau (the mechanical half of the dual gate) — reads the run's own QoI history.
  # args: <case_dir> [tol%=2] [window=5] [<qoi_table> [<col>]]. With a table (absolute, or relative to the case) it
  # judges THAT series: whitespace columns, `#` comment and header lines skipped, <col> a 1-based number or a header
  # name, the last column by default. Without one it judges the series _qoi_history picks, which may not be the named
  # QoI: the newest wallShearStress.dat's first vector component (min τ_x, which settles while the reattachment point
  # still moves) or another .dat's last column. THE RECORD names the file and column judged and whether they were
  # named; `complete` dates the record against that file.
  local D="$1" tol="${2:-2}" win="${3:-5}" TABLE="${4:-}" COL="${5:-}"
  echo "### gate.sh converged: $D (tol ${tol}% over last $win QoI samples${TABLE:+; named table $TABLE${COL:+, column $COL}})"
  [ -d "$D" ] || { echo "  CONVERGED FAIL: dir not found: $D"; fail=$((fail+1)); return 9; }
  if ! [[ "$tol" =~ ^([0-9]+\.?[0-9]*|\.[0-9]+)([eE][-+]?[0-9]+)?$ && "$win" =~ ^[1-9][0-9]*$ ]]; then
    row CONVERGED FAIL "tol% ($tol) and window ($win) must be numbers (the window a whole number), and they come before the table: converged <case> <tol%> <window> <qoi_table> [<col>]"; return 0; fi
  local DAT series judged named=false
  if [ -n "$TABLE" ]; then
    case "$TABLE" in /*) DAT="$TABLE";; *) DAT="${D%/}/$TABLE";; esac
    [ -f "$DAT" ] || { row CONVERGED FAIL "the named QoI table $TABLE is not a file (an absolute path, or one relative to the case) — write the QoI as a table first; a QoI that is not a column as a two-column 'time value' table, one scalar per time (a reattachment length: postprocess_lib.py reattach-series <case> <patch>; cfd-convergence Step 6)"; return 0; }
    named=true
    local out hd; out=$(py - "$DAT" "$COL" <<'PY'
import re, sys
path, want = sys.argv[1], sys.argv[2]
num = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$")
names, rows = None, []
for line in open(path, errors="replace"):
    s = line.strip()
    if not s: continue
    toks = s.lstrip("#").split()
    if s.startswith("#") or not num.match(toks[0]):
        if toks and not rows: names = toks      # the last comment or header line before the data names the columns
        continue
    rows.append(toks)
if not rows: print("error: no data rows (a line whose first column is a number)"); sys.exit(0)
if not want: ci = len(rows[-1]) - 1
elif want.isdigit(): ci = int(want) - 1
elif names and want in names: ci = names.index(want)
else: print("error: no column %r in the header %s: pass a 1-based number or a header name" % (want, names)); sys.exit(0)
if ci < 0: print("error: columns count from 1"); sys.exit(0)
if ci == 0 and len(rows[-1]) > 1: print("error: column 1 is the table's first column, its time axis, not a QoI: name the QoI's column"); sys.exit(0)
vals = [r[ci] for r in rows if ci < len(r) and num.match(r[ci])]
if not vals: print("error: column %d holds no numbers" % (ci + 1)); sys.exit(0)
head = names[ci] if names and len(names) == len(rows[-1]) and ci < len(names) else None
print("column %d%s%s" % (ci + 1, " (%s)" % head if head else "", "" if want else ", the last"))   # first line: what is judged
print("\n".join(vals))
PY
)
    hd="${out%%$'\n'*}"
    case "$hd" in
      "column "*) judged="$hd"; series="$(printf '%s\n' "$out" | tail -n +2)";;
      *) row CONVERGED FAIL "the named QoI table $TABLE could not be judged: ${hd#error: }"; return 0;;
    esac
  else
    DAT="$(_qoi_history "$D")"
    if [ -z "$DAT" ]; then row CONVERGED FAIL "MISSING QoI history: no postProcessing .dat — the plateau CANNOT be verified, so convergence is UNSUBSTANTIATED (absent instrumentation is a FAIL, not a silent pass). Register a dense QoI FO (cfd-convergence Step 2) and re-run."; return 0; fi
    # representative scalar per row: vector -> first component of first (…); scalar -> last column
    series=$(grep -vE '^[[:space:]]*#' "$DAT" 2>/dev/null | awk '{
        if ($0 ~ /\(/){ s=$0; sub(/^[^(]*\(/,"",s); split(s,a,/[ )]/); print a[1] } else { print $NF } }' | grep -E '^[+-]?[0-9.]')
    if grep -vE '^[[:space:]]*#' "$DAT" 2>/dev/null | grep -q '('; then judged="the first component of the first (…) vector"; else judged="the last column"; fi
  fi
  GATE_REC_EXTRA=$(python3 -c 'import json, os, sys
f, d = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
print(json.dumps({"judged": {"file": os.path.relpath(f, d) if f.startswith(d + os.sep) else f, "column": sys.argv[3], "named": sys.argv[4] == "true"}}))' "$DAT" "$D" "$judged" "$named" 2>/dev/null)
  # what was judged, in every row: the named table, or the gate's own pick with the way to name the QoI instead
  local what="$(basename "$DAT"), $judged"
  [ "$named" = true ] || what="$what: the gate's own pick, which may not be the named QoI — pass its table: converged <case> $tol $win <qoi_table> [<col>] (a reattachment length: postprocess_lib.py reattach-series <case> <patch> writes it)"
  local last5; last5=$(printf '%s\n' "$series" | tail -"$win"); local m; m=$(printf '%s\n' "$last5" | grep -c .)
  if [ "$m" -lt "$win" ]; then row CONVERGED FAIL "only $m QoI samples (<$win) in $what — too sparse to verify a plateau, so convergence is UNSUBSTANTIATED. Widen the QoI write window (denser writeInterval + purgeWrite 0) and re-run."; return 0; fi
  local drift; drift=$(printf '%s\n' "$last5" | awk '{v=$1+0; if(NR==1){mn=mx=v} if(v<mn)mn=v; if(v>mx)mx=v; s+=v} END{mean=s/NR; am=(mean<0?-mean:mean); printf "%.3f", (am>0?100*(mx-mn)/am:999)}')
  if awk "BEGIN{exit !($drift+0 >= $tol)}"; then
    row CONVERGED FAIL "QoI last-$win drift ${drift}% >= ${tol}% ($what) — NOT plateaued (stopped on endTime, not physics). Extend endTime / tighten residualControl; do NOT report converged (the #71 kEpsilon bug)"
  else row CONVERGED PASS "QoI last-$win drift ${drift}% < ${tol}% — plateaued ($what)"; fi
}

check_residualfloor() { # RESIDUAL half of the dual gate (the QoI-plateau half is `converged`). Parses the solver-log
  # 'Initial residual' history per field and asserts the MOMENTUM+PRESSURE residuals actually DECAYED to a floor —
  # "residuals must decay AND plateau", the half the audit found was prose-only. Field-appropriate: p/U are the
  # bellwethers (hard FAIL if they didn't drop >=100x AND reach < floor); turbulence fields (k/epsilon/omega/nuTilda)
  # are reported but only WARN if they barely moved. Plus a plateau sanity on p (still-descending => WARN, ran too short).
  # Generalizes across case/Re (decay ratio, not a hardcoded number). args: <case_dir> [floor=1e-3] [window=20]
  local D="$1" ceil="${2:-1e-3}" win="${3:-20}"
  echo "### gate.sh residualfloor: $D (momentum/pressure residual < ${ceil}, plateau window ${win})"
  [ -d "$D" ] || { row RESID FAIL "case dir not found: $D"; return 9; }
  local LOG; LOG=$(_solver_log "$D")
  [ -z "$LOG" ] && { row RESID FAIL "MISSING solver log in $D — the residual half of convergence CANNOT be verified (absent instrumentation is a FAIL, not a silent pass). Run the solve and re-run residualfloor on its log."; return 0; }
  command -v python3 >/dev/null 2>&1 || { row RESID WARN "no python3 to parse residuals in $(basename "$LOG")"; return 0; }
  local out; out=$(py - "$LOG" "$ceil" "$win" "$D" <<'PY'
import sys, re, os
log, ceil, win = sys.argv[1], float(sys.argv[2]), int(sys.argv[3])
case_dir = sys.argv[4] if len(sys.argv) > 4 else ""
# DEGENERATE COMPONENTS. A component that is identically ~0 (Uy on a 1-D channel, Uy/Uz of a stock-SST duct with no
# secondary flow, the transverse component of a 2-D case) or a pressure that is uniform (periodic domains driven by a
# momentum source) has a residual normalised by ~nothing: it stays O(1) on a converged solve. The verified channel
# failed here on Uy (0.4) and p (0.12) while its force balance closed to 0.03%. Excluded only when the FIELD says so:
# max|Ui| < 1e-8 max|U|, or (pmax - pmin) < 1e-8 * 0.5 max|U|^2. A real secondary flow (~1e-2 of the bulk) stays checked.
def _latest_dir(d):
    best = None
    for name in (os.listdir(d) if d and os.path.isdir(d) else []):
        try: t = float(name)
        except ValueError: continue
        if t > 0 and os.path.isfile(os.path.join(d, name, "U")) and (best is None or t > best[0]): best = (t, name)
    return os.path.join(d, best[1]) if best else None
def _internal(path, vector):
    txt = open(path, errors="replace").read()
    m = re.search(r"internalField\s+uniform\s+(\([^)]*\)|[-0-9.eE+]+)", txt)
    if m: return [[float(x) for x in m.group(1).strip("()").split()]]
    m = re.search(r"internalField\s+nonuniform\s+List<\w+>\s*\d+\s*\(", txt)
    if not m: return None
    body = txt[m.end():].split("\n)")[0]
    if vector: return [[float(x) for x in t.split()] for t in re.findall(r"\(([^()]*)\)", body)]
    return [[float(x)] for x in body.split()]
def _field_dirs(d):
    # A parallel run that was never reconstructed keeps its fields ONLY in processor*/<time>/. Read every subdomain:
    # the maximum over all of them is the field's maximum, so the degeneracy test stays exact.
    top = _latest_dir(d)
    if top: return [top]
    procs = sorted(x for x in (os.listdir(d) if d and os.path.isdir(d) else []) if re.fullmatch(r"processor\d+", x))
    return [x for x in (_latest_dir(os.path.join(d, q)) for q in procs) if x]
degenerate = {}
try:
    U, P, p_everywhere = [], [], True
    dirs = _field_dirs(case_dir)
    for fd in dirs:
        U += _internal(os.path.join(fd, "U"), True) or []
        pp = os.path.join(fd, "p")
        pl = _internal(pp, False) if os.path.isfile(pp) else None
        if pl: P += pl
        else: p_everywhere = False
    if U:
        umax = max(sum(c * c for c in u) ** 0.5 for u in U)
        if umax > 0:
            for i, c in enumerate("xyz"):
                r = max(abs(u[i]) for u in U) / umax
                if r < 1e-8: degenerate["U" + c] = r
            if P and p_everywhere:
                pv = (max(x[0] for x in P) - min(x[0] for x in P)) / (0.5 * umax * umax)
                if pv < 1e-8: degenerate["p"] = pv
except Exception:
    degenerate = {}
txt = open(log, errors="replace").read()
series = {}
for m in re.finditer(r'Solving for (\w+),\s*Initial residual\s*=\s*([0-9.eE+\-]+)', txt):
    try: series.setdefault(m.group(1), []).append(float(m.group(2)))
    except ValueError: pass
def emit(n, s, msg): print("%s\t%s\t%s" % (n, s, msg))
if not series:
    emit("RESIDFLOOR", "FAIL", "no 'Initial residual' lines in the solver log — cannot verify the residual half of convergence (is this the solver log?)"); sys.exit(0)
def is_core(f): return f in ("p", "p_rgh") or re.match(r'^U[xyz]?$', f)
core_fail, notes, excluded = [], [], []
for f in sorted(series):
    v = series[f]
    if len(v) < 3: continue
    if f in degenerate:
        excluded.append("%s(%.0e)" % (f, degenerate[f])); continue
    final = v[-1]; early = max(v[:max(1, len(v)//5)])
    drop = (early/final) if final > 0 else 9e99
    if is_core(f):
        if not (final < ceil and drop >= 100):
            core_fail.append("%s(final=%.2g, dropped %.0fx, <%.0g:%s)" % (f, final, drop, ceil, final < ceil))
        else:
            notes.append("%s=%.1g(%.0fx)" % (f, final, drop))
    else:
        notes.append("%s=%.1g(%.0fx%s)" % (f, final, drop, ",low" if drop < 10 else ""))
if core_fail:
    emit("RESIDFLOOR", "FAIL", "momentum/pressure residuals did NOT decay to a floor: %s — they must drop >=100x to below %.0g. Run longer / tighten residualControl; high residuals = not converged (the residual half of the dual gate)." % ("; ".join(core_fail), ceil))
else:
    emit("RESIDFLOOR", "PASS", "momentum+pressure residuals decayed to floor [%s]%s" % (" ".join(notes[:6]),
         ("; excluded degenerate components (field ~0 relative to the flow, residual normalisation meaningless): " + " ".join(excluded)) if excluded else ""))
# plateau sanity on p: is it STILL descending in the last window? (residual analog of the QoI-plateau)
pf = next((f for f in ("p", "p_rgh", "Ux", "Uy", "Uz") if f in series and f not in degenerate), None)
if pf and len(series[pf]) >= 2*win:
    w = series[pf][-win:]; h = win//2
    head = sum(w[:h])/h; tail = sum(w[h:])/(len(w)-h)
    ratio = (head/tail) if tail > 0 else 9e99
    if ratio >= 10:
        emit("RESIDPLATEAU", "WARN", "p residual STILL DESCENDING over the last %d steps (%.0fx within the window) — the run stopped MID-descent, not on a plateau; extend endTime (residual analog of the QoI plateau)." % (win, ratio))
    else:
        emit("RESIDPLATEAU", "PASS", "%s residual flat over the last %d steps (plateaued)" % (pf, win))
PY
)
  while IFS=$'\t' read -r n s dd; do [ -n "$n" ] && row "$n" "$s" "$dd"; done <<< "$out"
}

check_stationary() { # UNSTEADY convergence: is the QoI time-series STATISTICALLY STATIONARY, not merely "endTime reached"?
  # For STEADY runs use `converged` (a QoI plateau). For UNSTEADY runs (pimpleFoam / LES / DES / vortex shedding) the QoI
  # NEVER plateaus — it fluctuates, and "converged" means STATIONARY: a flat mean under its own noise (drift/noise < 1),
  # transient removed, time-averaged with an autocorrelation-corrected CI. This is the unsteady twin of 'endTime != converged'
  # (a limit cycle with a flat mean is done; a monotone creep of the SAME amplitude is not — a pure amplitude test cannot tell
  # them apart, the trend-vs-noise test can). Reads the run's own forceCoeffs history. Case/quantity-general. args: <case_dir> [coeff=Cd] [flat_tol=0.02]
  local D="$1" coeff="${2:-Cd}" tol="${3:-0.02}"
  echo "### gate.sh stationary: $D (coeff $coeff, flatness tol $(awk "BEGIN{printf \"%.1f\", ${tol}*100}")%)"
  [ -d "$D" ] || { echo "  STATIONARY FAIL: dir not found: $D"; fail=$((fail+1)); return 9; }
  local libp; libp="$(_find_lib postprocess_lib.py)"      # beside this gate (tools/, flat), then in cfd-postprocess-lib/
  { [ -n "$libp" ] && [ -f "$libp" ]; } || { row STATIONARY WARN "postprocess_lib.py not found beside this gate or in its cfd-postprocess-lib/ — cannot assess unsteady stationarity; stage it in tools/ next to gate.sh"; return 0; }
  local FC; FC=$(ls -t "$D"/postProcessing/*/*/forceCoeffs*.dat 2>/dev/null | head -1)
  if [ -z "$FC" ]; then row STATIONARY WARN "no forceCoeffs history under $D/postProcessing — unsteady stationarity needs a forceCoeffs (or probe) time-series. If this is a STEADY run, use 'converged' instead; if UNSTEADY, register a forceCoeffs FO and re-run."; return 0; fi
  local FCDIR; FCDIR=$(dirname "$(dirname "$FC")")           # postProcessing/<foName>
  command -v python3 >/dev/null 2>&1 || { row STATIONARY WARN "no python3 to assess stationarity"; return 0; }
  local out; out=$(py - "$libp" "$FCDIR" "$coeff" "$tol" <<'PY'
import sys, os
libp, fcdir, coeff, tol = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
sys.path.insert(0, os.path.dirname(libp))
def emit(n, s, m): print("%s\t%s\t%s" % (n, s, m))
try: import postprocess_lib as L
except Exception as e: emit("STATIONARY", "WARN", "postprocess_lib import failed (%s)" % e); sys.exit(0)
try: t, v = L.extract_forces(fcdir, coeff)
except Exception as e: emit("STATIONARY", "WARN", "could not read %s from %s (%s)" % (coeff, fcdir, e)); sys.exit(0)
s = L.forces_summary(t, v, tol=tol); mode = s.get("mode"); val = s.get("value"); det = s.get("detail") or ""
if mode == "steady":
    emit("STATIONARY", "PASS", "%s settled to a STEADY plateau (%s=%.6g, spread %.2f%%) — steady run: the QoI-plateau gate 'converged' is the applicable check, stationarity N/A." % (coeff, coeff, val, 100*s.get("spread", 0)))
elif mode == "too_short":
    emit("STATIONARY", "FAIL", "only %d QoI samples — too short to judge unsteady stationarity; extend endTime and write the QoI densely." % s.get("n", 0))
else:
    verdict = s.get("verdict", "")
    if verdict == "STATIONARY_CONVERGED":
        emit("STATIONARY", "PASS", "unsteady QoI is STATIONARY: %s = %s. Report the TIME-AVERAGE (+ amplitude), never the last instantaneous value." % (coeff, det))
    elif verdict == "STATIONARY_BUT_IMPRECISE":
        emit("STATIONARY", "WARN", "unsteady QoI is stationary but the error bar is wide: %s. Average over MORE periods to tighten the CI before quoting a precise value." % det)
    elif verdict == "STILL_DRIFTING":
        emit("STATIONARY", "FAIL", "unsteady QoI is STILL DRIFTING (mean trend exceeds its own noise): %s. This is 'endTime reached != converged' for an unsteady run — extend endTime and re-judge." % det)
    else:  # NEED_MORE_DATA
        emit("STATIONARY", "FAIL", "unsteady convergence UNSUBSTANTIATED: %s" % det)
PY
)
  while IFS=$'\t' read -r n s dd; do [ -n "$n" ] && row "$n" "$s" "$dd"; done <<< "$out"
}

check_conservation() { # GLOBAL CONSERVATION: (1) solver continuity errors bounded, (2) for THROUGH-FLOW, inlet mass flux ≈ outlet.
  # OF10 logs 'time step continuity errors : sum local = A, global = B, cumulative = C'. 'sum local' is INFORMATIVE (should stay
  # small & bounded); global/cumulative are ~machine-zero BY CONSTRUCTION, so we do NOT gate on them (a gate on a machine-zero is
  # noise). The PHYSICAL check is net mass imbalance across OPEN boundaries — needs a flux FO (patchFlowRate / surfaceFieldValue
  # sum(phi)); rel_imbalance = |Σ patch fluxes| / throughput. N/A for periodic/closed domains. Case-general (a ratio, not an absolute).
  # args: <case_dir> [imbalance_tol_%=1.0]
  local D="$1" tol="${2:-1.0}"
  echo "### gate.sh conservation: $D (mass-flux imbalance tol ${tol}% of throughput)"
  [ -d "$D" ] || { echo "  CONSERV FAIL: dir not found: $D"; fail=$((fail+1)); return 9; }
  command -v python3 >/dev/null 2>&1 || { row CONSERV WARN "no python3 to parse conservation"; return 0; }
  local LOG; LOG=$(_solver_log "$D")
  local out; out=$(py - "${LOG:-}" <<'PY'
import sys, re, os
log = sys.argv[1]
def emit(n, s, m): print("%s\t%s\t%s" % (n, s, m))
# (1) solver-level continuity 'sum local' — bounded & not growing
if log and os.path.isfile(log):
    txt = open(log, errors="replace").read()
    loc = [float(x) for x in re.findall(r'continuity errors\s*:\s*sum local\s*=\s*([0-9.eE+\-]+)', txt)]
    if len(loc) >= 5:
        srt = sorted(loc); med = srt[len(srt)//2]; last = loc[-1]
        w = loc[-min(len(loc)//2, 50):]
        growing = (last > 5*med) and (w[0] <= 0 or last > 10*w[0])
        if growing:
            emit("CONTINUITY", "WARN", "time-step continuity 'sum local' is GROWING (last=%.2g vs median=%.2g) — mass conservation is degrading; check BCs / flux consistency / Courant number." % (last, med))
        else:
            emit("CONTINUITY", "PASS", "time-step continuity 'sum local' bounded (last=%.2g, median=%.2g) — solver-level conservation OK (global/cumulative are machine-zero by construction, not gated)." % (last, med))
    else:
        emit("CONTINUITY", "WARN", "no 'continuity errors : sum local' history in the solver log — is this the solver log?")
else:
    emit("CONTINUITY", "WARN", "no solver log found — solver-level continuity not checked.")
PY
)
  while IFS=$'\t' read -r n s dd; do [ -n "$n" ] && row "$n" "$s" "$dd"; done <<< "$out"
  # (2) physical mass balance across OPEN boundaries (the flux FOs; RUNCONS reads the same balance on an open domain)
  local open mb; open="$(_open_patches "$D")"; mb=$(_massbalance "$D" "$tol" "$open")
  case "${mb%%$'\t'*}" in
    PASS) row MASSBALANCE PASS "inlet/outlet mass flux balances: ${mb#*$'\t'}";;
    FAIL) row MASSBALANCE FAIL "mass flux IMBALANCE: ${mb#*$'\t'} — mass created/destroyed; not physically converged. Check BCs / that inflow=outflow.";;
    WARN) row MASSBALANCE WARN "${mb#*$'\t'} — register a patchFlowRate FO on each open patch (cfd-convergence Step 2)";;
    *)    if [ -n "$open" ]; then row MASSBALANCE WARN "open domain ($open) but no flux FO on its patches (patchFlowRate / surfaceFieldValue sum(phi)) — the physical mass balance is not checked; register a patchFlowRate FO on each open patch (cfd-convergence Step 2)"
          else row MASSBALANCE INFO "no inlet/outlet flux FO (patchFlowRate / surfaceFieldValue sum(phi)) found — physical mass-balance not checked. N/A for periodic/closed domains; for THROUGH-FLOW register a patchFlowRate FO on inlet+outlet to enable it."; fi;;
  esac
}

_newest_u() { # _newest_u <dir>: the newest time folder of <dir> (a case, or one of its processor* dirs) holding a U field,
  # or nothing. Never time 0, the initial condition: a mapped or non-uniform start passed OPPOINT before the run had
  # changed it. Never a folder a function object wrote alone (wallShearStress every 50 steps): it holds no U.
  local t
  for t in $(ls "$1" 2>/dev/null | grep -E '^[-+]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][-+]?[0-9]+)?$' | sort -g -r); do
    awk -v t="$t" 'BEGIN{exit !(t + 0 > 0)}' && [ -f "$1/$t/U" ] && { printf '%s' "$t"; return 0; }
  done
  return 0
}

check_operatingpoint() { # PHYSICS-SANITY: did the flow reach its intended operating point? (the #87 backstop)
  # A driven internal/periodic flow declares a target bulk velocity (meanVelocityForce Ubar). If the
  # ACHIEVED velocity is far below it, the flow is under-driven -> effective Re + Cf normalization are
  # INVALID even though the run "converged". Catches the #87 fixed-force-instead-of-meanVelocityForce bug.
  # args: <case_dir> [Ubar] [--re <target Re> --uref <U_ref> --lref <L_ref>] — the flags feed OPRE (below).
  local re_t="" u_ref="" l_ref="" _pos=()
  while [ $# -gt 0 ]; do case "$1" in
    --re)     re_t="${2:-}"; shift; [ $# -gt 0 ] && shift;;
    --re=*)   re_t="${1#*=}"; shift;;
    --uref)   u_ref="${2:-}"; shift; [ $# -gt 0 ] && shift;;
    --uref=*) u_ref="${1#*=}"; shift;;
    --lref)   l_ref="${2:-}"; shift; [ $# -gt 0 ] && shift;;
    --lref=*) l_ref="${1#*=}"; shift;;
    *) _pos+=("$1"); shift;;
  esac; done
  set -- ${_pos[@]+"${_pos[@]}"}
  local D="${1:-}" ubar="${2:-}"; GATE_CASE="$D"
  echo "### gate.sh operatingpoint: $D (intended Ubar=${ubar:-auto}${re_t:+, target Re=$re_t})"
  [ -d "$D" ] || { echo "  OPPOINT FAIL: dir not found: $D"; fail=$((fail+1)); return 9; }
  # OPRE — the Reynolds number the case RUNS at vs the task's. OPPOINT compares |U| with the case's OWN Ubar (0.3–3x),
  # so a case set up at Re ~7767 for a task at Re 5600 passed it. Re = |U_ref|·L_ref/ν: U_ref measured the way the
  # plan's physics_and_modeling.Re_definition defines it (passed in), ν read from the case. Before OPPOINT, whose
  # early returns (inlet-driven, no U field) must not skip it. Without the flags, or without python3, it WARNs in
  # bash: the rest of this mode is bash/awk only and must keep running on a host with no python3.
  local opre="" _miss=""
  [ -n "$re_t" ] || _miss="$_miss --re"; [ -n "$u_ref" ] || _miss="$_miss --uref"; [ -n "$l_ref" ] || _miss="$_miss --lref"
  if [ -n "$_miss" ]; then
    row OPRE WARN "no${_miss} given — pass the plan's physics_and_modeling.Re_definition: target Re, U_ref measured as it defines, L_ref (--re <Re> --uref <U_ref> --lref <L_ref>), so a case run at another Reynolds number than the task's is caught"
  elif ! command -v python3 >/dev/null 2>&1; then
    row OPRE WARN "no python3: Re not checked — compute |U_ref|·L_ref/ν by hand against the task's Re (ν from constant/physicalProperties or transportProperties), or run this gate where python3 is"
  else opre=$(py - "$D" "$re_t" "$u_ref" "$l_ref" <<'PY'
import io, os, re, sys
out = io.open(sys.stdout.fileno(), "w", encoding="utf-8", closefd=False)   # a C-locale python 3.6 cannot print "—"
def say(st, msg): out.write("%s|%s\n" % (st, msg)); out.flush(); sys.exit(0)
D = sys.argv[1]; given = list(zip(("--re", "--uref", "--lref"), sys.argv[2:5]))   # all three given (checked in bash)
def num(s):
    try: x = float(s)
    except ValueError: return None
    return x if (x == x and x not in (0.0, float("inf"), float("-inf"))) else None
vals = [num(v) for _, v in given]
bad = ["%s %r" % (k, v) for (k, v), x in zip(given, vals) if x is None]
if bad:
    say("WARN", "%s: not a nonzero number — pass the plan's physics_and_modeling.Re_definition: target Re, U_ref measured as it "
        "defines, L_ref (--re <Re> --uref <U_ref> --lref <L_ref>)" % ", ".join(bad))
NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
nu = src = None; why = []
for name in ("physicalProperties", "transportProperties"):   # OpenFOAM 10 reads physicalProperties first
    p = os.path.join(D, "constant", name)
    if not os.path.isfile(p): continue
    txt = open(p, errors="replace").read()
    txt = re.sub(r"//[^\n]*", " ", re.sub(r"/\*.*?\*/", " ", txt, flags=re.S))
    # nu 1e-05;   nu [0 2 -1 0 0 0 0] 1e-05;   nu nu [0 2 -1 0 0 0 0] 1e-05;
    vs = sorted(set(float(x) for x in re.findall(r"(?m)^\s*nu\s+(?:nu\s+)?(?:\[[^\]]*\]\s*)?(" + NUM + r")\s*;", txt)))
    if not vs:
        why.append("constant/%s has no numeric nu entry" % name); continue
    if len(vs) > 1 or vs[0] <= 0:
        why.append("constant/%s holds nu %s, not one positive value" % (name, vs[:4])); break
    nu, src = vs[0], "constant/" + name; break
if nu is None:
    say("WARN", "cannot read ν from the case (%s) — Re not checked; give the case one numeric `nu` in constant/physicalProperties "
        "(or transportProperties)" % ("; ".join(why) or "no constant/physicalProperties or constant/transportProperties"))
re_t, u, l = abs(vals[0]), abs(vals[1]), abs(vals[2])
re_a = u * l / nu; d = re_a / re_t - 1
txt = "Re = |U_ref|·L_ref/ν = %.6g·%.6g/%.6g = %.6g vs target Re %.6g (%+.2f%%" % (u, l, nu, re_a, re_t, 100 * d)
if abs(d) > 0.02:
    say("FAIL", txt + ", beyond 2%%) — the case runs at another Reynolds number than the task's: check ν in %s, the driving "
        "velocity (Ubar) and L_ref against the plan's Re_definition before any result counts" % src)
say("PASS", txt + ", within 2%%; ν from %s)" % src)
PY
)
  fi
  [ -n "$opre" ] && row OPRE "${opre%%|*}" "${opre#*|}"
  if [ -z "$ubar" ]; then   # derive |Ubar| from meanVelocityForce in fvConstraints
    # The SETTING line only: a comment such as "// Ubar (volume average ...)" came first and was parsed as 0,
    # which turned every driven case into "N/A" — an under-driven run included.
    local uvec; uvec=$(grep -hE '^[[:space:]]*Ubar[[:space:]]*\(' "$D"/system/fvConstraints "$D"/constant/fvConstraints 2>/dev/null | head -1 | grep -oE '\([^)]*\)' | head -1 | tr -d '()')
    [ -n "$uvec" ] && ubar=$(echo "$uvec" | awk '{printf "%.6g", sqrt($1*$1+$2*$2+$3*$3)}')
  fi
  if [ -z "$ubar" ] || awk "BEGIN{exit !($ubar+0<=0)}"; then row OPPOINT WARN "no meanVelocityForce Ubar — N/A for an EXTERNAL/inlet-driven case (BFS, airfoil, hump: the operating point is set by the inlet BC, reached by construction). This check targets INTERNALLY-driven flows (periodic hill / channel) where a fixed force can under-drive."; return 0; fi
  # The newest solved, reconstructed U (_newest_u). A decomposed time newer than it means the result was never
  # reconstructed: judging the older field would pass a run on a state it has left.
  local LT PT; LT=$(_newest_u "$D"); PT=$(_newest_u "$D/processor0")
  [ -z "$LT" ] && { row OPPOINT FAIL "MISSING reconstructed U field at a solved time (0/ is the initial condition, never the result) for a DRIVEN case (Ubar=$ubar) — the operating point CANNOT be verified, so the #87 under-drive check is unsubstantiated (absent instrumentation is a FAIL, not a silent pass). reconstructPar (every time) and re-run."; return 0; }
  if [ -n "$PT" ] && awk -v p="$PT" -v r="$LT" 'BEGIN{exit !(p + 0 > r + 0)}'; then
    row OPPOINT FAIL "the newest reconstructed U is at time $LT, but processor0 holds U at time $PT: the result was not reconstructed, so the operating point would be judged on an older field. reconstructPar -newTimes and re-run."; return 0; fi
  local stats=""
  if command -v foamDictionary >/dev/null 2>&1; then
    stats=$(foamDictionary -entry internalField -value "$D/$LT/U" 2>/dev/null | tr '()' '  ' | awk '
      {for(i=1;i<=NF-2;i+=3){a=$i;b=$(i+1);d=$(i+2); if(a+0==a && d+0==d){m=sqrt(a*a+b*b+d*d); if(m>mx)mx=m; s+=m; n++}}}
      END{if(n>0)printf "%.5f %.5f %d",mx,s/n,n; else print "0 0 0"}')
  fi
  [ -z "$stats" ] && stats=$(sed -n '/internalField/,/;/p' "$D/$LT/U" 2>/dev/null | grep -oE '\(-?[0-9.eE+-]+ -?[0-9.eE+-]+ -?[0-9.eE+-]+\)' | tr -d '()' | awk '{m=sqrt($1*$1+$2*$2+$3*$3); if(m>mx)mx=m; s+=m; n++} END{if(n>0)printf "%.5f %.5f %d",mx,s/n,n; else print "0 0 0"}')
  local umax umean un; read -r umax umean un <<<"$stats"
  if [ "${un:-0}" -lt 10 ]; then row OPPOINT FAIL "could not parse the U field in $LT/U (n=${un:-0}) for a DRIVEN case — the operating point is unverifiable; confirm reconstructPar produced a readable internalField and re-run."; return 0; fi
  local rmax rmean; rmax=$(awk "BEGIN{printf \"%.2f\", $umax/$ubar}"); rmean=$(awk "BEGIN{printf \"%.2f\", $umean/$ubar}")
  if awk "BEGIN{exit !($umax < 0.5*$ubar)}"; then
    row OPPOINT FAIL "$LT/U: |U|max=$umax < 0.5*Ubar ($ubar) — flow did NOT reach its operating point (UNDER-DRIVEN; max/Ubar=${rmax}). Effective Re ~${rmax}x target => Cf/normalization INVALID. Use meanVelocityForce (fvConstraint) to MAINTAIN Ubar; a fixed semiImplicitSource does NOT (the #87 bug)."
  elif awk "BEGIN{exit !($umean < 0.3*$ubar || $umean > 3.0*$ubar)}"; then
    row OPPOINT FAIL "$LT/U: mean|U|=$umean outside [0.3,3]*Ubar ($ubar) — operating point off (mean/Ubar=${rmean}); check the driving force / Ubar target."
  else row OPPOINT PASS "$LT/U: |U|max=$umax mean=$umean vs Ubar=$ubar (max/Ubar=${rmax}, mean/Ubar=${rmean}) — reached operating point"; fi
}

check_refcheck() { # REFERENCE AUTHENTICITY — judge the file by its OWN header, not the analyst's claim (the #94 net)
  # Catches: wrong-Re reference, a leftover marked "secondary/cross-check", a mislabel, and stale leftovers.
  local F="$1" run_re="${2:-}" fresher_than="${3:-}"
  echo "### gate.sh refcheck: $F (run Re=${run_re:-?})"
  [ -f "$F" ] || { echo "  REFCHECK FAIL: file not found: $F"; fail=$((fail+1)); return 9; }
  local hdr; hdr=$(grep -E '^[[:space:]]*#' "$F" 2>/dev/null | head -10)
  # 0) multi-ZONE / multi-VARIABLE Tecplot structure (#15/#16). Each ZONE is a different condition
  #    (alpha / x-station / Re); a whole-file/global read MIXES them, and a companion reference can order
  #    its NAMED columns differently. Pass the SINGLE extracted zone here, never the raw multi-zone file.
  #    Worked cases + the concrete numbers live in cfd-examples/references/multizone_tecplot.md.
  local nzone; nzone=$(grep -icE '^[[:space:]]*ZONE([[:space:],]|$)' "$F" 2>/dev/null || true)
  if [ "${nzone:-0}" -gt 1 ]; then
    row REFZONES FAIL "reference is MULTI-ZONE ($nzone ZONEs: $(grep -iE '^[[:space:]]*ZONE' "$F" | sed -E 's/.*[Tt]=[[:space:]]*"?([^"]*)"?.*/\1/' | tr '\n' '|' | cut -c1-80)) — each ZONE is a different condition (alpha / x-station / Re); a whole-file/global read MIXES them (#15/#16). EXTRACT the ONE zone whose label matches THIS run's condition and pass that single-zone file; never a cross-zone min/max/mean (worked cases: cfd-examples/references/multizone_tecplot.md)."
  elif [ "${nzone:-0}" = "1" ]; then row REFZONES PASS "single ZONE (condition-specific)"; fi
  local rvars; rvars=$(grep -iE '^[[:space:]]*VARIABLES' "$F" 2>/dev/null | head -1 | grep -oE '"[^"]+"' | tr '\n' ',' | sed 's/,$//' | cut -c1-90)
  [ -n "$rvars" ] && row REFVARS WARN "reference declares NAMED columns ($rvars) — select comparison columns by VARIABLE NAME, never by position; a companion reference for the same case can differ in column order/count (#16)."
  # 1) the file's OWN declared Re must match the run Re (catches a Re=10595 file used for a Re=5600 run)
  local file_re; file_re=$(echo "$hdr" | grep -oiE 'Re[=_ ,]?[[:space:]]*[0-9][0-9,]{2,6}' | head -1 | grep -oE '[0-9][0-9,]*' | tr -d ',')
  if [ -n "$run_re" ] && [ -n "$file_re" ]; then
    if [ "$file_re" != "$run_re" ]; then row REFRE FAIL "reference FILE header declares Re=$file_re but the run is Re=$run_re — wrong-Re / mislabel (#94: a Re=10595 Breuer file was reported as DNS Re=5600). Derive the matching-Re reference."
    else row REFRE PASS "reference file Re=$file_re matches run Re=$run_re"; fi
  elif [ -z "$file_re" ]; then row REFRE WARN "reference header declares no Re — state the source + Re in the header so it can be verified"; fi
  # 2) leftover "secondary/cross-check/not-primary" marker => not a valid primary reference
  if echo "$hdr" | grep -qiE 'secondary|cross-check|not[[:space:]_]*re[= ]|do not use|placeholder'; then
    row REFPRIMARY FAIL "reference header marks it SECONDARY/cross-check/NOT-primary — not a valid comparison reference (#94 reused such a leftover): $(echo "$hdr" | grep -iE 'secondary|cross-check|not[[:space:]_]*re' | head -1 | sed 's/^[[:space:]]*#//' | cut -c1-70)"
  fi
  # 3) freshness: must be produced THIS run (newer than a model output), not a stale leftover
  if [ -n "$fresher_than" ] && [ -f "$fresher_than" ]; then
    if [ "$F" -ot "$fresher_than" ]; then row REFFRESH FAIL "reference is OLDER than the model output ($(basename "$fresher_than")) — a STALE leftover, not produced this run (#94). Derive/fetch it fresh."
    else row REFFRESH PASS "reference is fresh (newer than the model output)"; fi
  fi
  # 4) has a real source citation
  echo "$hdr" | grep -qiE 'source|citation|http|doi|et al' && row REFCITE PASS "reference header cites a source" || row REFCITE WARN "reference header has no source citation — add the verbatim source/DOI"
}

check_deliverable() { # DELIVERABLE-completeness gate for a compare-vs-reference study — reads the run manifest.
  # The analyst self-runs it before "done"; the cosolver RE-RUNS it independently before posting.
  # Verifies (from the durable manifest, not prose): every populated model passed qoicheck; a reference
  # is present+qoicheck-PASS OR an honest gap is recorded; the deliverable plot exists; reattachment (if
  # a Cf/reattachment study) is present. Quantity-general — works for Cf, Cp, profiles, forces. A defined sweep with no
  # models of its own is judged on its points in phases/sweep_result.json (_sweep_facts).
  local M="$1" T="${2:-}"
  echo "### gate.sh deliverable: $M${T:+  (+ reportcheck vs posted text: $T)}"
  if [ -n "$T" ] && [ ! -f "$T" ]; then row POSTED FAIL "posted text $T not found — the write-up to be posted cannot be checked"; fi
  [ -f "$M" ] || { echo "  DELIVERABLE FAIL: manifest not found: $M"; fail=$((fail+1)); return 9; }
  command -v python3 >/dev/null 2>&1 || { row DELIVER WARN "no python3 to parse manifest JSON — verify the manifest by hand"; return 0; }
  local out
  out=$(py - "$M" "$T" "$(_sweep_facts "$M")" <<'PY'
import json, sys, os, re
try:
    m = json.load(open(sys.argv[1]))
except Exception as e:
    print("MANIFEST\tFAIL\tnot valid JSON: %s" % e); sys.exit(0)
_posted_arg = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else None
_posted = _posted_arg if (_posted_arg and os.path.isfile(_posted_arg)) else None
def _lim_heading(text):
    # Offset of the first Limitations heading line, outside code fences, or None. A heading line is one whose text,
    # once markup is stripped (#, list and number markers, quotes, table pipes, **/__, HTML tags), starts with
    # "Limitations" or "Known limitations" and is short ("## 6. Limitations and caveats", "**Limitations:** L1",
    # "<h2>Limitations</h2>"); "## Summary: no limitations" or a prose sentence is not. Linear in the text.
    off, fence = 0, False
    for ln in text.splitlines(True):
        st = ln.strip()
        if st.startswith("```") or st.startswith("~~~"):
            fence = not fence; off += len(ln); continue
        if not fence:
            t = re.sub(r"<[^<>]{0,200}>", " ", st)
            t = re.sub(r"^[>|\s]+", "", t)
            t = re.sub(r"^#{1,6}\s*", "", t)
            t = re.sub(r"^(?:[-+]|\*(?=\s))\s+", "", t)
            t = t.strip("*_ \t")
            t = re.sub(r"^\d+[.)]\s*", "", t).strip("*_ \t")
            mm = re.match(r"(?i)(?:known\s+)?limitations?(?![a-z])(.*)$", t)
            if mm:
                rest = mm.group(1).strip().lstrip("*_").strip()
                if not rest or rest[0] in ":(|" or len(rest.split()) <= 5:
                    return off
        off += len(ln)
    return None
rows = []
# ======================= STUDY RECORD rows: VERDICTS + JUDGECHECKS (docs/STUDY_RECORD_SPEC.md §3, §8) =======================
# A review that lives only in a chat reply is not a verdict. verdicts/<role>_verdict.json next to the manifest
# must exist for analyst + judge, be produced by the SUB-AGENT (producer_kind != cosolver), and carry the sha256
# of the CURRENT manifest (a stale verdict is not a verdict). On a campaign the judge must have re-derived the DB
# minimum and the stop decision (checks_run: db_min, stop_rederived) — both were wrong on #208 and nobody recomputed.
import hashlib
_base = os.path.dirname(os.path.abspath(sys.argv[1]))
def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""): h.update(ch)
    return h.hexdigest()
def _provenance_rows(d):
    # Declared -> opened skills, and declared -> provisioned environment. Runs for EVERY deliverable, campaign or
    # not, because both exits of this gate call it (they used to live in campaigncheck, below an early exit).
    out = []
    def emit(n, ok, msg): out.append((n, "PASS" if ok else "FAIL", msg))
    def warn(n, msg): out.append((n, "WARN", msg))
    # --- SKILLREAD: declared -> OPENED. A trigger is a hope; a read is a fact. Same move as the anchor
    # (declared -> executed) and the results DB (reported -> complete by rule). A WARN, never a FAIL: the records are
    # self-reported, and a FAIL here pushed two agents of a live run into writing read records for skills never opened.
    _sqr=[str(x) for x in (((d.get("plan") or {}).get("skills_required")) or [])]
    _srd=None
    _srp=os.path.join(_base,"skills_read.json")
    if os.path.isfile(_srp):
        try: _srd=json.load(open(_srp))
        except Exception as e: _srd="INVALID"
    if not _sqr:
        warn("SKILLREAD","plan.skills_required is empty — nothing to check (declare it so this becomes checkable)")
    elif _srd is None:
        warn("SKILLREAD", f"{len(_sqr)} skill(s) declared but no skills_read.json records that any was opened — the records are self-reported: record only skills actually opened (campaign_lib.record_skill_read); an untriggered skill is LISTED, never injected, so open the ones whose steps you follow")
    elif _srd == "INVALID":
        warn("SKILLREAD", "skills_read.json is not valid JSON, so it shows no read — the records are self-reported: repair it, keeping only skills actually opened")
    else:
        # `role:name` must be opened by THAT reader; a bare `name` by anyone (campaign_lib.skills_read_problems).
        _reads=[(str(r.get("role","")), str(r.get("name"))) for r in (_srd.get("read") or []) if isinstance(r,dict)]
        _unread=[q for q in _sqr if not any(n==q.rpartition(":")[2] and (not q.rpartition(":")[0] or rr==q.rpartition(":")[0]) for rr,n in _reads)]
        # Name who DID open each unmet skill: a reader recorded under a different spelling ("worker" for "cfd_worker")
        # otherwise reads as "never opened", which sends the fix to the wrong place.
        _seen={q: sorted({rr for rr,n in _reads if n==q.rpartition(":")[2]}) for q in _unread}
        _unread=[q + (f" (opened only by: {', '.join(_seen[q])})" if _seen[q] else "") for q in _unread]
        if _unread: warn("SKILLREAD", f"declared but never opened: {_unread} — the records are self-reported: record only skills actually opened; open one a step still needs, or say in the report why it was not needed")
        else: emit("SKILLREAD", True, f"all {len(_sqr)} declared skill(s) recorded as opened")
    # --- ENVRESOLVED / ENVSELFCODED: environment provenance. Deliberately at the TOP level of this block, not
    # inside the results-DB branch: whether the run was provisioned as planned is independent of whether a
    # results_db exists, and a row that only fires when some other artifact is present is a row you cannot rely on.
    _pe=((d.get("plan") or {}).get("environment") or {})
    # The record is the file `campaign_lib.py resolve_env` writes beside the manifest; an `environment_resolved`
    # block inside the manifest (the form cfd-run-manifest used to show) is read only when that file is absent.
    _rvp=os.path.join(_base,"environment_resolved.json")
    _rv=(d.get("environment_resolved") or {})
    if os.path.isfile(_rvp):
        try: _rv=json.load(open(_rvp))
        except Exception: _rv="INVALID"
        if not isinstance(_rv,dict) or not _rv: _rv="INVALID"
    _pk=_pe.get("packages")
    _badpk=(_pk is not None and not isinstance(_pk,list)) or any(not (isinstance(x,dict) and x.get("package")) for x in (_pk if isinstance(_pk,list) else []))
    if _pe.get("required") and not _pk:
        emit("ENVRESOLVED", False, "plan.environment lists `required`, which nothing reads: name the packages under `packages` (skill environment §DECLARE), or none of them is probed or checked")
    elif _badpk:
        emit("ENVRESOLVED", False, f"plan.environment.packages must be a list of {{\"package\": <the name you import>, \"version\": <pin>}} (skill environment §DECLARE); an entry of another shape is checked by nothing - got {json.dumps(_pk)[:120]}")
    elif _rv == "INVALID":
        emit("ENVRESOLVED", False, "environment_resolved.json beside the manifest is not a valid, non-empty JSON object")
    elif not _rv:
        if _pe.get("interpreter") or _pe.get("packages"):
            emit("ENVRESOLVED", False, "plan.environment declared an interpreter/packages but no environment_resolved.json beside the manifest records what the run got (campaign_lib.py resolve_env <the manifest's folder> <manifest>) - the declaration is unverifiable (skill environment §RESOLVE)")
        else:
            warn("ENVRESOLVED","no environment_resolved.json (nothing was declared either)")
    else:
        _rp={}
        for _ek in ("provided_by_site","installed"):
            for _ex in (_rv.get(_ek) or []):
                if isinstance(_ex,dict) and _ex.get("package"): _rp[str(_ex["package"])]=str(_ex.get("version",""))
        _dp={str(x.get("package")):str(x.get("version","")) for x in (_pe.get("packages") or []) if isinstance(x,dict) and x.get("package")}
        _un={str(x.get("package")) for x in (_rv.get("unavailable") or []) if isinstance(x,dict) and x.get("package")}
        _ep2=[]
        _miss=[k for k in _dp if k not in _rp and k not in _un]
        if _miss: _ep2.append(f"declared but neither resolved nor listed unavailable: {_miss}")
        _why=str(_rv.get("delta_reason","")).strip()
        _delta=[f"{k}: planned {_dp[k]} got {_rp[k]}" for k in _dp if k in _rp and _dp[k] and _rp[k] and _dp[k].lstrip("=~^>< ")!=_rp[k]]
        if _delta and not _why: _ep2.append(f"version divergence with no `delta_reason`: {_delta[:3]} (pin exact versions, or explain the difference in `delta_reason`)")
        _ri=(_rv.get("interpreter") or {}); _di=(_pe.get("interpreter") or {})
        if _di.get("module") and _ri.get("module") and _di["module"]!=_ri["module"] and not _why:
            _ep2.append(f"interpreter divergence with no `delta_reason`: planned {_di['module']} got {_ri['module']}")
        # the version is the interpreter fact the record measures (resolve_env copies the module from the plan)
        _dv=str(_di.get("version") or "").lstrip("=~^>< "); _gv=str(_ri.get("version") or "")
        if _dv and _gv and _gv!=_dv and not _gv.startswith(_dv+".") and not _why:
            _ep2.append(f"interpreter divergence with no `delta_reason`: planned python {_dv} got {_gv} (pin the exact version, or explain the difference in `delta_reason`)")
        emit("ENVRESOLVED", not _ep2, (f"{len(_rp)} package(s) resolved ({len(_rv.get('provided_by_site') or [])} from the site, {len(_rv.get('installed') or [])} installed), interpreter={_ri.get('module') or _ri.get('version')}" + ("; delta explained" if _why else "")) if not _ep2 else "; ".join(_ep2))
    _impl=[]
    def _collect(o,path="manifest"):
        if isinstance(o,dict):
            if isinstance(o.get("implementation"),dict): _impl.append((path,o["implementation"]))
            for _ck,_cv in o.items(): _collect(_cv,f"{path}.{_ck}")
        elif isinstance(o,list):
            for _ci,_cv in enumerate(o): _collect(_cv,f"{path}[{_ci}]")
    _collect(d)
    _sc=[(q,i) for q,i in _impl if str(i.get("method","")).lower()=="self_coded"]
    if not _impl:
        warn("ENVSELFCODED","no `implementation` block declared - state module | library | self_coded for anything this run executes (skill environment)")
    elif not _sc:
        emit("ENVSELFCODED", True, f"{len(_impl)} implementation block(s), none self-coded")
    else:
        _bsc=[]
        for q,i in _sc:
            if not str(i.get("reason","")).strip(): _bsc.append(f"{q}: self_coded with no `reason`")
            _kat=i.get("known_answer_test") or {}
            if not (isinstance(_kat,dict) and _kat.get("path") and "PASS" in str(_kat.get("result","")).upper()):
                _bsc.append(f"{q}: self_coded with no PASSING `known_answer_test` {{path,result}}")
        emit("ENVSELFCODED", not _bsc, f"{len(_sc)} self-coded routine(s), each with a reason and a passing known-answer test" if not _bsc else "; ".join(_bsc) + " - 'no library covers this case' means no library IMPLEMENTS the method, not that it is not installed here")
    # --- IMPORTCHECK: an imported piece (campaign_lib.py import-piece) is trusted only after one check in this study
    _pdir=os.path.join(_base,"phases"); _imp=[]
    for _fn in (sorted(os.listdir(_pdir)) if os.path.isdir(_pdir) else []):
        if not _fn.endswith("_result.json"): continue
        try: _pd=json.load(open(os.path.join(_pdir,_fn)))
        except Exception: continue
        if isinstance(_pd,dict) and _pd.get("producer")=="import" and not _pd.get("verified"): _imp.append(_fn[:-len("_result.json")])
    if _imp: warn("IMPORTCHECK", f"imported piece(s) {_imp} never checked in this study: re-evaluate the imported parameters once and record it (campaign_lib.py verify-import), or say in the report that they are taken on trust")
    # --- EVALANCHOR: a result judged by an official or hidden scorer (plan.evaluation_protocol.scorer, skill
    # benchmark-evaluation) needs a reproduced evaluation_anchor: the scorer shown to return a known answer first.
    _epl=d.get("plan") if isinstance(d.get("plan"),dict) else {}
    _ep=d.get("evaluation_protocol") if isinstance(d.get("evaluation_protocol"),dict) else (_epl.get("evaluation_protocol") if isinstance(_epl.get("evaluation_protocol"),dict) else {})
    if str(_ep.get("scorer","")).strip().lower() in ("official","hidden"):
        _ea=next((x for x in (d.get("evaluation_anchor"), _epl.get("evaluation_anchor"), (d.get("domain") if isinstance(d.get("domain"),dict) else {}).get("evaluation_anchor")) if isinstance(x,dict) and x), {})
        _s=lambda x: str(x).replace("\n"," ").replace("\r"," ").replace("\t"," ").replace("|","/")   # manifest text never forges a row
        if not _ea: emit("EVALANCHOR", False, "the result is judged by an official or hidden scorer but no evaluation_anchor is recorded — reproduce a known score with that metric before any campaign or model step (skill benchmark-evaluation)")
        elif _ea.get("status")=="reproduced" and _ea.get("run_log"):
            _tk="tol" if _ea.get("tol") is not None else "tol_frac"   # anchor-check's phases/anchor_result.json says tol_frac
            _rl=str(_ea.get("run_log")); _ex,_go,_tl,_at=_ea.get("expected"),_ea.get("got"),_ea.get(_tk),_ea.get("abs_tol")
            _num=lambda x: (isinstance(x,float) and x==x and abs(x)!=float("inf")) or (isinstance(x,int) and not isinstance(x,bool) and abs(x)<1e300)
            _miss=([k for k,v in (("expected",_ex),("got",_go)) if not _num(v)]+[k for k in ("tol","tol_frac","abs_tol") if _ea.get(k) is not None and not (_num(_ea.get(k)) and _ea.get(k)>=0)]
                   +(["tol (or abs_tol)"] if _tl is None and _at is None else []))
            _bd=None if _miss else max((_tl*abs(_ex) if _ex else _tl) if _num(_tl) else 0.0, _at if _num(_at) else 0.0)
            if not os.path.isfile(_rl if os.path.isabs(_rl) else os.path.join(_base,_rl)): emit("EVALANCHOR", False, f"the anchor's run_log {_s(_rl)} is not a file (a path relative to the manifest, or absolute): a reproduced anchor points at the run that reproduced it")
            elif _miss: emit("EVALANCHOR", False, f"the anchor says reproduced, but {', '.join(_miss)} {'is' if len(_miss)==1 else 'are'} not recorded as {'a number' if len(_miss)==1 else 'numbers'} (finite; a tolerance >= 0): record expected and got as numbers, with tol (relative; tol_frac is read when tol is absent) or abs_tol, so the claim can be checked (benchmark-evaluation §2)")
            elif not abs(_go-_ex)<=_bd: emit("EVALANCHOR", False, f"the anchor says reproduced, but got {_s(_go)} vs expected {_s(_ex)} is beyond its own tolerance ({_s(_bd)}): it is a mismatch, find the cause first (benchmark-evaluation §2)")
            else: emit("EVALANCHOR", True, f"scorer anchored ({_s(_ea.get('level'))}): expected {_s(_ea.get('expected'))}, got {_s(_ea.get('got'))}")
        elif _ea.get("status") in ("unanchored","mismatch") and str(_ea.get("reason") or "").strip() and str(_ea.get("accepted") or "").startswith(("http://","https://")): warn("EVALANCHOR", f"the scorer is {_s(_ea.get('status'))} ({_s(_ea.get('reason'))[:120]}), accepted by the owner ({_s(_ea.get('accepted'))}): the report must say so")
        else: emit("EVALANCHOR", False, f"evaluation_anchor is {_ea.get('status')!r} — it needs status 'reproduced' with its run_log, or 'unanchored'/'mismatch' with a reason and the link to the owner's acceptance; a scorer that does not reproduce a known answer makes every later number suspect")
    # --- TEAMAPPROVAL: every approval point the task named (plan.team.approvals[].id, recorded by the architect) has its
    # go-ahead in approvals.json (campaign_lib.py record-approval: the link to the owner's comment, or why the guarded
    # step never ran). Kept out of the manifest, so recording one never makes a verdict stale. The run with the posted
    # text (before posting) FAILs on an open one; earlier runs (analyst, judge) show how many are still open.
    _team=(d.get("plan") or {}).get("team")
    _apps=_team.get("approvals") if isinstance(_team,dict) else None
    if _apps is not None and _apps!=[]:      # no approval point named by the task: nothing to check, no row
        if not isinstance(_apps,list) or not all(isinstance(a,dict) and str(a.get("id") or "").strip() for a in _apps):
            emit("TEAMAPPROVAL", False, "plan.team.approvals must be a list of {id, point, owner, before_step} objects, each with an id (A1, A2, ...)")
        else:
            _apf=os.path.join(_base,"approvals.json"); _apd=None
            if os.path.isfile(_apf):
                try: _apd=json.load(open(_apf))
                except Exception: _apd="INVALID"
            if _apd=="INVALID" or (_apd is not None and not isinstance(_apd,dict)):
                emit("TEAMAPPROVAL", False, "approvals.json is not a JSON object — write it only with campaign_lib.py record-approval")
            else:
                _rec={str(a.get("id")) for a in ((_apd or {}).get("approvals") or []) if isinstance(a,dict) and (str(a.get("link") or "").startswith(("http://","https://")) or str(a.get("skipped") or "").strip())}
                _miss=[f"{a['id']} ({str(a.get('point') or '')[:60]})" for a in _apps if str(a["id"]) not in _rec]
                if not _miss: emit("TEAMAPPROVAL", True, f"all {len(_apps)} approval point(s) the task named have a recorded go-ahead (approvals.json)")
                elif _posted: emit("TEAMAPPROVAL", False, f"approval point(s) with no recorded go-ahead: {_miss[:4]} — the task said these steps wait for their owner: record the link to the owner's go-ahead comment with campaign_lib.py record-approval (or --skipped with why the step never ran); if a step ran without it, say so in the report and ask the owner")
                else: out.append(("TEAMAPPROVAL", "INFO", f"{len(_apps)-len(_miss)} of {len(_apps)} approval point(s) recorded; still open: {_miss[:4]} — each needs its go-ahead in approvals.json before posting (the run with the posted text FAILs without it)"))
    return out
def _verdict_rows(is_campaign):
    out = []
    vdir = os.path.join(_base, "verdicts")
    if not os.path.isdir(vdir):
        out.append(("VERDICTS", "WARN", "no verdicts/ directory next to the manifest — pre-spec study, or the analyst/judge have not written their files yet; POST requires verdicts/analyst_verdict.json + judge_verdict.json (§3): subagent-produced, verdict PASS, subject.manifest_sha256 == current manifest"))
        if is_campaign: out.append(("JUDGECHECKS", "WARN", "no verdicts/judge_verdict.json — checks_run (db_min, stop_rederived) cannot be verified"))
        return out
    cur = _sha(sys.argv[1]); probs = []; judge = None; _pwl = []
    for role in ("analyst", "judge"):
        p = os.path.join(vdir, "%s_verdict.json" % role)
        if not os.path.isfile(p): probs.append("%s_verdict.json missing" % role); continue
        try: v = json.load(open(p))
        except Exception as e: probs.append("%s_verdict.json not valid JSON: %s" % (role, e)); continue
        if not isinstance(v, dict): probs.append("%s_verdict.json is not an object" % role); continue
        if role == "judge": judge = v
        if v.get("role") != role: probs.append("%s: role=%r" % (role, v.get("role")))
        pk = v.get("producer_kind")
        if pk not in ("subagent", "cosolver", "human"): probs.append("%s: producer_kind %r invalid" % (role, pk))
        elif pk == "cosolver": probs.append("%s: producer_kind=cosolver — the lead wrote its own review (self-certification); the %s sub-agent must produce it" % (role, role))
        vv = v.get("verdict")
        if vv not in ("PASS", "PASS_WITH_LIMITATIONS", "FAIL", "REVISE"): probs.append("%s: verdict %r invalid" % (role, vv))
        elif vv == "PASS_WITH_LIMITATIONS":
            _pwl.append(role)
            lims = v.get("limitations")
            _ids = [str(x.get("id")) for x in lims if isinstance(x, dict)] if isinstance(lims, list) else []
            if not isinstance(lims, list) or not lims or any((not isinstance(x, dict)) or not all(str(x.get(k, "")).strip() for k in ("id", "limitation", "evidence", "effect_on_claim")) for x in lims):
                probs.append("%s: PASS_WITH_LIMITATIONS needs limitations[] each with id, limitation, evidence, effect_on_claim" % role)
            elif len(set(_ids)) != len(_ids):
                probs.append("%s: limitation ids are not unique %s (the report cites them)" % (role, _ids))
            elif any(not re.fullmatch(r"[A-Za-z]+[0-9]+", i) for i in _ids):
                probs.append("%s: limitation ids must look like L1, L2 (letters then digits) so the report can cite them unambiguously: %s" % (role, _ids))
            elif _posted:
                _pt = open(_posted, errors="replace").read()
                _hoff = _lim_heading(_pt)
                _head = _hoff is not None
                _after = _pt[_hoff:] if _head else ""
                _undis = [i for i in _ids if not re.search(r"(?<![A-Za-z0-9.])" + re.escape(i) + r"(?![A-Za-z0-9]|\.\d)", _after)]
                if not _head: probs.append("%s: the posted text has no Limitations heading (e.g. `## Limitations`, `**Limitations**`, `Limitations:`) — a PASS_WITH_LIMITATIONS posts its limitations, by id, under one" % role)
                elif _undis: probs.append("%s: limitation(s) %s not under the Limitations heading of the posted text" % (role, _undis))
        elif vv == "FAIL":
            bl = v.get("blockers") or []
            if not bl: probs.append("%s: FAIL with no blockers" % role)
            elif any((not isinstance(b, dict)) or not str(b.get("fix_owner", "")).strip() for b in bl): probs.append("%s: FAIL blocker(s) lack a fix_owner" % role)
            else: probs.append("%s verdict is FAIL (%d blocker(s), fix_owner %s) — not postable until REVISE closes them" % (role, len(bl), sorted({str(b.get("fix_owner")) for b in bl})))
        elif vv == "REVISE": probs.append("%s verdict is REVISE — not postable" % role)
        sha = (v.get("subject") or {}).get("manifest_sha256")
        if sha != cur: probs.append("%s: STALE — subject.manifest_sha256 %s != current manifest %s; re-run the %s" % (role, str(sha)[:12], cur[:12], role))
    if _pwl and not _posted: probs.append("%s verdict(s) are PASS_WITH_LIMITATIONS: run `gate.sh deliverable <manifest> <posted text>` — the limitations must be checked against the text that is posted" % _pwl)
    out.append(("VERDICTS", "PASS" if not probs else "FAIL",
                "analyst + judge verdicts present, subagent-produced, %s, fresh (manifest sha %s)%s" % (
                    (judge or {}).get("verdict", "PASS"), cur[:12],
                    "; limitations disclosed in the posted text" if (judge or {}).get("verdict") == "PASS_WITH_LIMITATIONS" and _posted else
                    ("; NOT YET CHECKED that the limitations are disclosed: run `gate.sh deliverable <manifest> <posted text>` before posting" if (judge or {}).get("verdict") == "PASS_WITH_LIMITATIONS" else "")) if not probs
                else "; ".join(probs[:4]) + (" ..." if len(probs) > 4 else "") + " — a verdict in a chat reply, a cosolver-written review, or a verdict on a previous manifest is not a verdict (§3)"))
    if is_campaign or (judge is not None and os.path.isfile(os.path.join(vdir, "judge_checks.json"))):
        if judge is None: out.append(("JUDGECHECKS", "WARN", "judge_verdict.json absent/unreadable — checks_run cannot be verified (VERDICTS carries the failure)"))
        else:
            cr = judge.get("checks_run") or []; miss = [k for k in ("db_min", "stop_rederived") if k not in cr] if is_campaign else []
            jprobs = []
            if miss: jprobs.append("checks_run lacks %s — on a campaign the judge re-derives the DB minimum and the stop decision (#208: both were wrong and nobody recomputed them)" % miss)
            # §3b: the deterministic runner's file. The judge's FAIL must rest on a FAILed check or a contradicted
            # claim; PASS over a FAILed check is impossible; stale checks and silent flips are refused.
            cpath = os.path.join(vdir, "judge_checks.json"); cdoc = None
            if os.path.isfile(cpath):
                try: cdoc = json.load(open(cpath))
                except Exception as e: jprobs.append("judge_checks.json not valid JSON: %s" % e)
                if cdoc is not None and not isinstance(cdoc, dict): jprobs.append("judge_checks.json is not a JSON object"); cdoc = None
            if cdoc is not None and isinstance(cdoc, dict):
                vs = (judge.get("subject") or {}).get("inputs_sha256"); cs = cdoc.get("inputs_sha256")
                if vs and cs and vs != cs: jprobs.append("stale checks: subject.inputs_sha256 %s != judge_checks %s — re-run campaign_lib.py judge-checks" % (str(vs)[:12], str(cs)[:12]))
                if not vs: jprobs.append("verdict lacks subject.inputs_sha256 (copy it from judge_checks.json)")
                failed = [c.get("name") for c in (cdoc.get("checks") or []) if isinstance(c, dict) and c.get("status") == "FAIL"]
                claims = judge.get("claims"); contradicted = []
                if claims is None: jprobs.append("verdict lacks claims[] (claim -> evidence file+value -> verified|contradicted|unverifiable)")
                elif not isinstance(claims, list): jprobs.append("claims must be a list")
                else:
                    for i, c in enumerate(claims):
                        if not isinstance(c, dict) or not str(c.get("claim", "")).strip() or not str(c.get("evidence", "")).strip() or c.get("status") not in ("verified", "contradicted", "unverifiable"):
                            jprobs.append("claims[%d] needs claim, evidence, status in verified|contradicted|unverifiable" % i)
                        elif c.get("status") == "contradicted": contradicted.append(c)
                vv = judge.get("verdict")
                if vv in ("PASS", "PASS_WITH_LIMITATIONS") and failed: jprobs.append("judge %s over FAILed deterministic check(s) %s — a judge may not pass what the runner failed" % (vv, failed))
                _ax = judge.get("axes"); _cax = cdoc.get("axes") if isinstance(cdoc.get("axes"), dict) else {}
                if vv == "REVISE": _ax = None
                elif _cax and not isinstance(_ax, dict): jprobs.append("verdict lacks axes {integrity, scientific_validity} — the runner reports axes, so the verdict must state both")
                if isinstance(_ax, dict):
                    _i, _sv = _ax.get("integrity"), _ax.get("scientific_validity")
                    if _cax.get("integrity") and _i != _cax.get("integrity"): jprobs.append("axes.integrity %r != the runner's %r (integrity is the runner's to decide)" % (_i, _cax.get("integrity")))
                    _want = "FAIL" if "FAIL" in (_i, _sv) else _sv
                    if _sv not in ("PASS", "PASS_WITH_LIMITATIONS", "FAIL") or vv != _want: jprobs.append("verdict %r does not follow the axes (integrity %r, science %r)" % (vv, _i, _sv))
                if vv == "FAIL" and not failed and not contradicted: jprobs.append("judge FAIL without evidence (no FAILed check, no contradicted claim) — objections need a cited file and value; otherwise they are questions[]")
                prev = judge.get("previous")
                if isinstance(prev, dict) and prev.get("inputs_sha256") and vs and prev.get("inputs_sha256") == vs and prev.get("verdict") and prev.get("verdict") != vv and not str(judge.get("change_reason", "")).strip():
                    jprobs.append("verdict flipped %s -> %s on UNCHANGED inputs without change_reason (same files, same verdict)" % (prev.get("verdict"), vv))
                detail_ok = "judge checks_run ok; judge_checks.json: %s, floor %s, inputs sha matches; %d claim(s), %d question(s)" % (cdoc.get("summary"), cdoc.get("verdict_floor"), len(claims or []), len(judge.get("questions") or []))
            else:
                detail_ok = "judge checks_run includes db_min + stop_rederived (%d checks)" % len(cr)
            if not jprobs and cdoc is None and not miss:
                out.append(("JUDGECHECKS", "WARN", detail_ok + " — but no verdicts/judge_checks.json: the deterministic runner (campaign_lib.py judge-checks) was not run; legacy tolerance, new studies must have it"))
            else:
                out.append(("JUDGECHECKS", "PASS" if not jprobs else "FAIL", detail_ok if not jprobs else "; ".join(jprobs[:4]) + (" ..." if len(jprobs) > 4 else "")))
    if is_campaign:
            # DESIGNREVIEW: the judge reviewed the plan + contract against the issue BEFORE the campaign spent (§2.1
            # DESIGN_REVIEWED); it counts on the CURRENT contract only. Absent -> WARN (studies before the review existed).
            _drp = os.path.join(vdir, "design_review.json"); _cp = os.path.join(_base, "contracts", "design.contract.json")
            if not os.path.isfile(_drp):
                out.append(("DESIGNREVIEW", "WARN", "no verdicts/design_review.json — the campaign design was never reviewed against the issue before it ran"))
            else:
                try: _dr = json.load(open(_drp))
                except Exception as e: _dr = None; out.append(("DESIGNREVIEW", "FAIL", "design_review.json not valid JSON: %s" % e))
                if _dr is not None and not isinstance(_dr, dict): out.append(("DESIGNREVIEW", "FAIL", "design_review.json is not a JSON object"))
                if isinstance(_dr, dict):
                    _dp = []
                    if _dr.get("stage") != "design": _dp.append("stage %r != 'design'" % _dr.get("stage"))
                    if _dr.get("producer_kind") not in ("subagent", "human"): _dp.append("producer_kind %r — the judge sub-agent (or a human) writes the design review, never the lead" % _dr.get("producer_kind"))
                    if _dr.get("verdict") == "REVISE": _dp.append("REVISE with %d finding(s) never closed by a re-review" % (len(_dr["findings"]) if isinstance(_dr.get("findings"), list) else 0))
                    elif _dr.get("verdict") != "PASS": _dp.append("verdict %r" % _dr.get("verdict"))
                    if not os.path.isfile(_cp):
                        if _dp: out.append(("DESIGNREVIEW", "FAIL", "; ".join(_dp)))
                        else: out.append(("DESIGNREVIEW", "WARN", "a design review exists but there is no contracts/design.contract.json to tie it to — not checked"))
                    else:
                        if (_dr.get("subject") or {}).get("contract_sha256") != _sha(_cp): _dp.append("stale or untied: subject.contract_sha256 is not the contract the campaign ran")
                        out.append(("DESIGNREVIEW", "PASS" if not _dp else "FAIL", "design reviewed against the issue on the current contract" if not _dp else "; ".join(_dp)))
    return out
# A CAMPAIGN deliverable (plan mode E) is not a per-model comparison: there is no set of named
# turbulence models, there is a best PARAMETER SET chosen over generations. Judging it by the
# per-model rows would FAIL every campaign and make it unpostable, so route it to its own rows
# and defer the campaign's own provenance to `gate.sh campaigncheck`.
# An empty dict is falsy, so a chained `or` silently dropped the mode-E case and sent it
# down the per-model path ("no populated models" instead of "no campaign_result.best").
_is_campaign = ("campaign_result" in m) or ((m.get("plan") or {}).get("mode") == "E")
_cr = (m.get("campaign_result") or {}) if _is_campaign else None
if _cr is not None:
    _best = (_cr or {}).get("best") or {}
    rows.append(("CAMPBEST", "PASS" if (_best.get("parameters") and _best.get("objective") is not None)
                 else "FAIL",
                 f"best parameter set recorded: {_best.get('parameters')} objective={_best.get('objective')}"
                 if (_best.get("parameters") and _best.get("objective") is not None)
                 else "campaign deliverable has no campaign_result.best{parameters,objective} — the claim of a "
                      "campaign IS the chosen parameter set and its score; without both there is nothing to judge"))
    _gens = (_cr or {}).get("generations") or []
    rows.append(("CAMPHIST", "PASS" if _gens else "FAIL",
                 f"{len(_gens)} generation(s) of history" if _gens
                 else "no generation history — a single reported number cannot be distinguished from a lucky draw"))
    rows.append(("CAMPGATE", "WARN",
                 "run `gate.sh campaigncheck <manifest>` for the campaign's own provenance (anchor RUN, "
                 "failure_rate per generation, results DB, test evaluated once) — this gate does not repeat it"))
    _plot = ((m.get("deliverable") or {}).get("plot")) or (_cr or {}).get("plot")
    rows.append(("PLOT", "PASS" if _plot else "FAIL",
                 f"plot recorded: {_plot}" if _plot
                 else "no plot recorded — a campaign needs its objective history/landscape shown, not only a number"))
    rows += _verdict_rows(True) + _provenance_rows(m)
    for r in rows:
        print("%s\t%s\t%s" % r)
    sys.exit(0)
models = m.get("models", {}) or {}
present = {k: v for k, v in models.items() if v and (v.get("case_dir") or v.get("cf_csv") or v.get("job_id"))}
# A defined sweep (shape 4, state SWEEP) records its points in phases/sweep_result.json, not as manifest models
# (_sweep_facts). With no models of its own, the manifest is judged on those points: each passed its gates (its
# verdict.json on disk) and traces to its case and job.
_sw = json.loads(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] else None
if not present and _sw:
    for k, v in _sw["models"].items():
        cd = v.get("case_dir"); cdp = (cd if os.path.isabs(cd) else os.path.join(_base, cd)) if cd else None
        vj_ok = bool(cdp and os.path.isfile(os.path.join(cdp, "verdict.json")))
        at = ", ".join("%s=%g" % kv for kv in v["params"].items()) or "no parameter values"
        if v.get("gate") != "PASS":
            rows.append(("MODEL:%s" % k, "FAIL", "sweep point (%s) records gate=%s in %s — a point is reported only once its case passed its gates" % (at, v.get("gate"), _sw["file"])))
        elif cd and not vj_ok:
            rows.append(("MODEL:%s" % k, "FAIL", "sweep point (%s) CLAIMS gate=PASS but %s/verdict.json is NOT on disk — no proof gate.sh ran on this case (the #83 'claimed but never run' pattern); run gate.sh case/converged/qoicheck there" % (at, cd)))
        else:
            rows.append(("MODEL:%s" % k, "PASS", "sweep point (%s) gate=PASS%s" % (at, " (verdict.json on disk)" if vj_ok else " (no case_dir — token unverifiable on disk)")))
        _miss = [x for x in ("case_dir", "job_id") if not v.get(x)]
        rows.append(("PROV:%s" % k, "FAIL" if _miss else "PASS",
                     "the sweep point records no %s in %s — each point records its values, case dir, job id, QoI and gate status (cfd-experiment), or its numbers do NOT trace to a run" % (" or ".join(_miss), _sw["file"]) if _miss
                     else "sweep point traces to %s, job %s (%s)" % (v["case_dir"], v["job_id"], _sw["file"])))
elif not present:
    rows.append(("MODELS", "FAIL", "manifest has no populated models"))
for k, v in present.items():
    q = v.get("gate_qoicheck"); c = v.get("gate_converged")
    cd = v.get("case_dir")
    vj = os.path.join(cd, "verdict.json") if cd else None
    vj_ok = bool(vj and os.path.isfile(vj))
    if q != "PASS":
        rows.append(("MODEL:%s" % k, "FAIL", "qoicheck=%s converged=%s" % (q, c)))
    elif cd and not vj_ok:
        # #83 closure: don't trust a self-written PASS token — require the on-disk verdict.json that
        # gate.sh case writes, i.e. proof a gate actually ran on this case, not just a claim in JSON.
        rows.append(("MODEL:%s" % k, "FAIL", "gate_qoicheck=PASS is CLAIMED but %s/verdict.json is NOT on disk — no on-disk proof gate.sh actually ran on this case (the #83 'claimed but never run' pattern). Run gate.sh case/converged/qoicheck in the case dir so verdict.json exists." % cd))
    else:
        note = "qoicheck=%s converged=%s%s" % (q, c, " (verdict.json on disk)" if vj_ok else " (no case_dir in manifest — token unverifiable on disk)")
        rows.append(("MODEL:%s" % k, "PASS", note))
    # PROVENANCE (the un-bypassable "numbers trace to a file" rule): the QoI must point at a real source file
    src = v.get("cf_csv") or v.get("source_file") or v.get("qoi_csv")
    rows.append(("PROV:%s" % k, "PASS" if src else "FAIL",
                 ("QoI source recorded: %s" % src) if src else
                 "no cf_csv/source_file — the reported numbers do NOT trace to a file; record the extracted-QoI CSV path so they are auditable, not asserted"))
    # SETUP AUDITABILITY (the #173 k-e gap: wall treatment was unverifiable): record RAS model + wall treatment
    ras = v.get("ras_model"); wf = v.get("wall_functions") or v.get("wall_treatment")
    rows.append(("SETUP:%s" % k, "PASS" if (ras and wf) else "WARN",
                 ("ras_model=%s wall=%s" % (ras, wf)) if (ras and wf) else
                 "ras_model/wall_functions not recorded — near-wall setup not auditable (a wall-treatment mismatch like #173 k-e would be undetectable). This is a MISSING-detail WARN, NOT a block: record them if easy (case constant/momentumTransport + 0/nut); a reviewer can also request them by comment. Correctness of what IS reported matters more than completeness of every field."))
ref = m.get("reference", {}) or {}
rq = ref.get("gate_qoicheck"); note = ref.get("note", "")
if rq == "PASS":
    rows.append(("REFERENCE", "PASS", "present, qoicheck PASS (%s)" % ref.get("source", "")[:60]))
elif note:
    rows.append(("REFERENCE", "WARN", "gap recorded honestly: %s" % note[:80]))
else:
    rows.append(("REFERENCE", "FAIL", "no reference qoicheck-PASS and no honest gap note — a compare-vs-reference deliverable needs the reference (or a recorded gap)"))
# REF_RE — the reference Re MUST match the run Re (the #87 cross-Re-comparison bug)
ref_blob = " ".join(str(ref.get(kk, "")) for kk in ("source", "note", "Re", "Re_mismatch", "Re_mismatch_note"))
run_m = re.search(r'[Rr]e[_ ]?(\d{3,6})', m.get("study", ""))
ref_m = re.search(r'[Rr]e[=_ ,]?\s*(\d[\d,]{2,6})', ref_blob)
if re.search(r'mismatch|not\s+re[=: ]?\d|different\s+re', ref_blob, re.I):
    rows.append(("REF_RE", "FAIL", "reference records a Re MISMATCH — a cross-Re comparison is invalid; derive the same-Re reference (#87): %s" % ref_blob[:80]))
elif run_m and ref_m and run_m.group(1) != ref_m.group(1).replace(",", ""):
    rows.append(("REF_RE", "FAIL", "reference Re (%s) != run Re (%s) — cross-Re comparison invalid; derive the same-Re reference (#87)" % (ref_m.group(1).replace(",", ""), run_m.group(1))))
elif run_m and ref_m:
    rows.append(("REF_RE", "PASS", "reference Re matches run Re (%s)" % run_m.group(1)))
d = m.get("deliverable", {}) or {}
plot = d.get("plot", "") or ""
if plot and os.path.isfile(plot) and os.path.getsize(plot) > 20000:
    rows.append(("PLOT", "PASS", "exists (%d bytes): %s" % (os.path.getsize(plot), plot)))
elif plot and os.path.isfile(plot):
    rows.append(("PLOT", "WARN", "exists but <20KB (maybe an empty render): %s" % plot))
elif plot:
    rows.append(("PLOT", "WARN", "path recorded but not on this node (may be local to the analyst): %s" % plot))
else:
    rows.append(("PLOT", "FAIL", "no deliverable.plot recorded"))
# QoI deliverable maps (generalized: reattachment, separation, cf_peak, cl, cd, ...) — a compare study carries its key QoIs
def _isref(kk):
    k = re.sub(r'[\s\-_]', '', str(kk).lower()).replace('ε', 'epsilon').replace('ω', 'omega')
    return k in ('dns', 'reference', 'les', 'dnsles', 'ref', 'cfl3d', 'cfl3dsa', 'exp', 'experiment', 'experimental') or 'cfl3d' in k or 'dns' in k
nqoi = 0
for qk, qv in d.items():
    if not isinstance(qv, dict) or qk.endswith("_pct") or "metric" in qk.lower(): continue
    vv = {kk: x for kk, x in qv.items() if isinstance(x, (int, float))}
    if any(not _isref(kk) for kk in vv):   # >=1 non-reference model value = a real model->value QoI map (ANY model name, de-hardcoded)
        rows.append(("QOI:%s" % qk, "PASS", "present for %d model(s): %s" % (len(vv), vv))); nqoi += 1
if nqoi == 0 and not present and _sw:
    for qk, qv in _sw["qoi"].items():
        rows.append(("QOI:%s" % qk, "PASS", "present for %d sweep point(s) in %s: %s" % (len(qv), _sw["file"], qv))); nqoi += 1
if nqoi == 0:
    rows.append(("QOI", "WARN", "no model->value QoI map in deliverable (reattachment/separation/cf_peak/...) — a compare-vs-reference study should carry its key QoIs so render/reportcheck can verify them"))
# RUN PROVENANCE (PR-minimal): record what THIS run produced so a stale/mismatched PR link is contradicted by the record
prov = m.get("provenance", {}) or m.get("run", {}) or {}
if prov.get("branch"):
    rows.append(("RUNPROV", "PASS", "run branch recorded: %s%s" % (prov.get("branch"), (" @ %s" % prov.get("commit")) if prov.get("commit") else "")))
else:
    rows.append(("RUNPROV", "WARN", "no provenance.branch — record this run's branch + deliverable_files so the judge can flag a stale/mismatched PR link (PR-minimal; PR posting itself stays with the cosolver/core)"))
rows += _verdict_rows(False) + _provenance_rows(m)
for n, s, dd in rows:
    print("%s\t%s\t%s" % (n, s, dd))
PY
)
  while IFS=$'\t' read -r n s dd; do [ -n "$n" ] && row "$n" "$s" "$dd"; done <<<"$out"
  # AUTO-CHAIN reportcheck: with the posted text, a rendered table missing from it or differing from the record FAILs
  # the deliverable here. It reads only those pasted tables (and the campaign block, an identifiability claim, wall
  # times), never numbers typed in the prose: the judge compares those with the tables.
  if [ -n "$T" ] && [ -f "$T" ]; then
    echo "  --- auto-chaining reportcheck (posted text vs manifest) ---"
    check_reportcheck "$T" "$M"
  else
    row REPORTCHK WARN "no posted-text arg — run 'gate.sh deliverable <manifest> <posted_text>' before posting: reportcheck then checks that every table 'gate.sh render' prints is pasted in the write-up unchanged. It reads only those tables (and the campaign block, an identifiability claim, wall times), not numbers typed in the prose, so quote results through the rendered tables. The cfd_judge re-runs this independently."
  fi
  # verdict.json next to the manifest so the cosolver can re-read the exact result
  local VD; VD="$(dirname "$M")/deliverable_verdict.json"
  { printf '{"manifest":"%s","pass":%d,"fail":%d,"rows":[' "$M" "$pass" "$fail"
    local first=1; for r in "${ROWS[@]}"; do IFS='|' read -r n s d <<<"$r"
      [ $first -eq 1 ] || printf ','; first=0
      printf '{"check":"%s","status":"%s","detail":"%s"}' "$n" "$s" "$(echo "$d"|sed 's/"/\\"/g')"; done
    printf ']}\n'; } > "$VD" 2>/dev/null && echo "  (wrote $VD)"
}

_sweep_facts() { # _sweep_facts <manifest.json>: a defined sweep's points as the models `deliverable` and `reportcheck` judge,
  # as one JSON object; nothing without phases/sweep_result.json beside the manifest (STUDY_RECORD_SPEC §2.1 SWEEP,
  # written by `campaign_lib.py phase-result . sweep`) or with no points. A point is named by its `name`, `id` or
  # `eval_id`, else by its case folder. Its parameters are `values` (or `params`) and its QoIs `qoi`; in a point with
  # neither, a number named as a QoI in the plan (acceptance, expected_behavior anchors, the mesh study's tracked
  # quantities, the mesh levels' qoi) or in the phase file's `qoi` is a QoI, and any other number a parameter.
  py - "$1" <<'PY'
import json, math, os, sys
def num(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
def load(p):
    try: return json.load(open(p))
    except Exception: return None
def dct(x): return x if isinstance(x, dict) else {}
m = dct(load(sys.argv[1])); base = os.path.dirname(os.path.abspath(sys.argv[1]))
d = dct(load(os.path.join(base, "phases", "sweep_result.json")))
pts = [p for p in (d.get("points") if isinstance(d.get("points"), list) else []) if isinstance(p, dict)]
if not pts: sys.exit(0)
plan = dct(m.get("plan"))
named = {str(a.get("quantity")) for a in (m.get("acceptance") or plan.get("acceptance") or []) if isinstance(a, dict) and a.get("quantity")}
named |= {str(a.get("quantity")) for a in (dct(plan.get("expected_behavior")).get("anchors") or []) if isinstance(a, dict) and a.get("quantity")}
def names(x): return {x} if isinstance(x, str) else {str(q) for q in x} if isinstance(x, (list, dict)) else set()
named |= names(dct(dct(plan.get("numerics_strategy")).get("mesh_plan")).get("tracked_quantities"))
named |= {str(q) for lv in (dct(m.get("mesh")).get("levels") or []) if isinstance(lv, dict) for q in dct(lv.get("qoi"))}
named |= names(d.get("qoi"))
SKIP = {"case_dir", "job_id", "gate", "status", "name", "id", "eval_id", "label", "wall_time_s", "wall_s", "verdict",
        "cf_csv", "source_file", "qoi_csv", "converged", "fidelity", "mesh", "cells"}
models, qoi = {}, {}
for i, p in enumerate(pts):
    nm = str(p.get("name") or p.get("id") or p.get("eval_id") or os.path.basename(str(p.get("case_dir") or "").rstrip("/")) or "point_%02d" % i)
    nm = nm if nm not in models else "%s_%02d" % (nm, i)
    flat = {k: float(v) for k, v in p.items() if num(v) and k not in SKIP and not k.startswith("gate")}
    q = {k: float(v) for k, v in dct(p.get("qoi")).items() if num(v)} if isinstance(p.get("qoi"), dict) else {k: v for k, v in flat.items() if k in named}
    pr = p.get("values") if isinstance(p.get("values"), dict) else p.get("params")
    pr = {k: float(v) for k, v in pr.items() if num(v)} if isinstance(pr, dict) else {k: v for k, v in flat.items() if k not in q}
    g = p.get("gate_qoicheck", p.get("gate"))
    if isinstance(g, dict):   # one status per gate mode: PASS when every one passed (a WARN or N/A beside a PASS too)
        st = {str(x) for x in g.values()}
        g = "PASS" if "PASS" in st and st <= {"PASS", "WARN", "N/A"} else next((x for x in sorted(st) if x != "PASS"), None)
    models[nm] = {"case_dir": p.get("case_dir"), "job_id": p.get("job_id"), "gate": g if isinstance(g, str) else None, "params": pr, "qoi": q}
    for k, v in q.items(): qoi.setdefault(k, {})[nm] = v
print(json.dumps({"file": "phases/sweep_result.json", "models": models, "qoi": qoi}))
PY
}

_campaign_facts() { # _campaign_facts <manifest.json>: the campaign numbers `render` prints and `reportcheck` (REPORTCAMP)
  # checks, as one JSON object, so the block and its check read the record the same way; nothing when the manifest has
  # no campaign_result.best with a numeric objective. best: campaign_result.best (tuning_lib campaign-result). The
  # baseline at the BEST's fidelity, never another: phases/baseline_result.json objective_<fidelity> (the BASELINE_DONE
  # record, at its top level or under `baseline`), else a results_db baseline/anchor row there. held_out: the latest
  # feasible results_db row of phase `final` (final-eval) run on the best's parameters. The DB: results_db.jsonl next to
  # the manifest, else campaign_result.results_db (relative to the manifest); rows another row supersedes are left out.
  py - "$1" <<'PY'
import json, math, os, sys
def num(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
def load(p):
    try: return json.load(open(p))
    except Exception: return None
m = load(sys.argv[1]); base = os.path.dirname(os.path.abspath(sys.argv[1]))
c = m.get("campaign_result") if isinstance(m, dict) else None
b = c.get("best") if isinstance(c, dict) else None
if not isinstance(b, dict) or not num(b.get("objective")): sys.exit(0)
fid = b.get("fidelity"); params = b.get("parameters") or b.get("params"); params = params if isinstance(params, dict) else {}
rows = []
for p in [os.path.join(base, "results_db.jsonl")] + ([os.path.join(base, str(c["results_db"]))] if c.get("results_db") else []):
    if os.path.isfile(p):
        try: rows = [r for r in (json.loads(l) for l in open(p) if l.strip()) if isinstance(r, dict)]; break
        except Exception: rows = []
gone = {str(x) for r in rows if isinstance(r.get("supersedes"), list) for x in r["supersedes"]}
rows = [r for r in rows if str(r.get("eval_id")) not in gone]
def same(x, y):
    return isinstance(x, dict) and isinstance(y, dict) and set(x) == set(y) and all(
        abs(x[k] - y[k]) <= 1e-9 * max(1.0, abs(x[k]), abs(y[k])) if num(x[k]) and num(y[k]) else x[k] == y[k] for k in x)
bl = None
bp = load(os.path.join(base, "phases", "baseline_result.json"))
key = "objective_%s" % fid
for blk in ((bp, bp.get("baseline")) if isinstance(bp, dict) else ()):
    if isinstance(blk, dict) and num(blk.get(key)):
        bl = {"objective": float(blk[key]), "fidelity": fid, "source": "phases/baseline_result.json %s" % key}; break
if bl is None:
    r = next((r for r in reversed(rows) if r.get("phase") in ("baseline", "anchor") and r.get("fidelity") == fid
              and r.get("feasible") is not False and num(r.get("objective"))), None)
    if r: bl = {"objective": float(r["objective"]), "fidelity": fid, "source": "results_db %s (phase %s)" % (r.get("eval_id"), r.get("phase"))}
ho = next((r for r in reversed(rows) if r.get("phase") == "final" and r.get("feasible") is True and num(r.get("objective"))
           and same(r.get("params"), params)), None)
best = float(b["objective"])
print(json.dumps({"best": {"objective": best, "eval_id": b.get("eval_id"), "fidelity": fid, "parameters": params},
                  "baseline": bl,
                  "improvement_pct": 100.0 * (bl["objective"] - best) / abs(bl["objective"]) if bl and bl["objective"] else None,
                  "held_out": {"objective": float(ho["objective"]), "eval_id": ho.get("eval_id"), "fidelity": ho.get("fidelity")} if ho else None}))
PY
}

check_reportcheck() { # CONSISTENCY gate: the POSTED deliverable TEXT vs the durable manifest.
  # Enforces MECHANICALLY the single source of truth: every results table `gate.sh render` prints from the record (a
  # deliverable QoI's, a defined sweep's) is in the write-up as printed, and equals what render prints now (TABLE rows);
  # the campaign block equals the record (REPORTCAMP); a joint-identifiability claim stays within the verdict
  # (IDENTCLAIM); a wall time matches wall_time_s (TIMECONFAB). The net for the #100/#107 failure: numbers confabulated
  # into a write-up instead of quoted from the record. Run it on the EXACT text about to be posted.
  #   gate.sh reportcheck <deliverable_text_file> <manifest.json>
  local T="$1" M="$2"
  echo "### gate.sh reportcheck: text=$T  manifest=$M"
  [ -f "$T" ] || { echo "  REPORTCHK FAIL: deliverable text not found: $T"; fail=$((fail+1)); return 9; }
  [ -f "$M" ] || { echo "  REPORTCHK FAIL: manifest not found: $M"; fail=$((fail+1)); return 9; }
  command -v python3 >/dev/null 2>&1 || { row REPORTCHK WARN "no python3 — cannot scan the write-up; verify every number-vs-manifest by hand"; return 0; }
  local out
  out=$(py - "$T" "$M" "$(_campaign_facts "$M")" "$(_sweep_facts "$M")" "$(check_render "$M" 2>/dev/null)" <<'PY'
import json, sys, re, os
txt = open(sys.argv[1], encoding="utf-8", errors="replace").read()
try:
    m = json.load(open(sys.argv[2]))
except Exception as e:
    print("REPORTCHK\tFAIL\tmanifest not valid JSON: %s" % e); sys.exit(0)

rows = []
lines = txt.splitlines()
# --- the rendered tables (the #100/#107 net: a Results table saying 7.744/5.964 while a Key-Findings list said
#     3.405/3.422). A results number reaches the write-up as a table `gate.sh render` prints from the record, never
#     hand-typed (the lead's rule), and this check compares each such table in the write-up with what render prints NOW
#     (argv[5]): every row (by its first cell) and every cell, a number at the precision render prints it, any other cell
#     as text. Each table render prints for a deliverable QoI or a defined sweep must be there, under its heading; a
#     pasted Execution Summary is checked too. Numbers typed elsewhere are not read: tying free text to models and points
#     was guesswork that passed wrong reports and failed correct ones (four review rounds, 2026-11-10/11), so the judge
#     compares the prose's numbers with these tables. The campaign block is REPORTCAMP's, below.
_HEAD = re.compile(r"^\s*#{1,6}\s*\**\s*(.+?)\s*\**\s+[—–-]+\s+rendered from\b", re.I)
def _blocks(text):                 # [(title, heading line, table rows as cell lists)] for each rendered heading
    out_, ls_ = [], text.splitlines()
    for i_, l_ in enumerate(ls_):
        mo_ = _HEAD.match(l_)
        if not mo_: continue
        t_, rr_, j_ = re.sub(r"\s+", " ", mo_.group(1).strip().lower()), [], i_ + 1
        while j_ < len(ls_) and not ls_[j_].strip(): j_ += 1
        while j_ < len(ls_) and ls_[j_].strip().startswith("|"):
            rr_.append([c_.strip() for c_ in ls_[j_].strip().strip("|").split("|")]); j_ += 1
        out_.append((t_, l_.strip(), rr_))
    return out_
def _plain(c):                     # a cell without Markdown emphasis, its dashes and minus signs made one kind
    c = re.sub(r"[*`]|(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])", "", c).replace("−", "-").strip()
    return "—" if c in ("-", "–", "—") else re.sub(r"\s+", " ", c)
_ONE = re.compile(r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(%?)")
def _num(c):                       # (number as printed, "%" or "") when the cell is one number, else None
    mo_ = _ONE.fullmatch(_plain(c))
    return (mo_.group(1), mo_.group(2)) if mo_ else None
def _half(raw):                    # half a unit of the last digit raw is printed with, scientific notation included
    mo_ = re.fullmatch(r"[-+]?\d*(?:\.(\d*))?(?:[eE]([-+]?\d+))?", raw)
    return 0.5 * 10.0 ** (int(mo_.group(2) or 0) - len(mo_.group(1) or ""))
def _cell_ok(want, got):
    wn, gn = _num(want), _num(got)
    if wn:                         # at render's precision: a coarser or re-typed number is not the record's
        return bool(gn) and gn[1] == wn[1] and abs(float(gn[0]) - float(wn[0])) <= _half(wn[0]) * (1 + 1e-9)
    return _plain(got).lower() == _plain(want).lower()
def _slug(t): return re.sub(r"[^a-z0-9]+", "_", t).strip("_")   # a row name has no spaces
def _required(heading):            # a deliverable QoI's table or a defined sweep's, not the campaign block (REPORTCAMP)
    return re.search(r"rendered from (?:the run manifest|phases/sweep_result\.json)", heading, re.I) is not None
exp_blocks = [b for b in _blocks(sys.argv[5] if len(sys.argv) > 5 else "") if b[0] != "campaign result"]
got_blocks = [b for b in _blocks(txt) if b[0] != "campaign result"]
_RENDER = "paste the table `gate.sh render %s` prints, as printed (the lead's rule: a number that reaches a report comes from the record, rendered, never hand-typed)" % sys.argv[2]
for t_, h_, want in exp_blocks:
    got = [g_ for tt_, _h, g_ in got_blocks if tt_ == t_]
    if not got:
        if _required(h_):
            rows.append(("TABLE:%s" % _slug(t_), "FAIL", "no rendered '%s' table in the write-up, so its numbers are not checked against the record — %s" % (h_.lstrip("# "), _RENDER)))
        continue
    for g_ in got:
        prob = []
        if len(want) < 2 or len(g_) < 2 or [_plain(x).lower() for x in g_[0]] != [_plain(x).lower() for x in want[0]]:
            prob.append("its columns are %s, render prints %s" % (g_[0] if g_ else "none", want[0] if want else "none"))
        else:
            wrows = {_plain(r_[0]).lower(): r_ for r_ in want[2:] if r_}
            grows = {}
            for r_ in g_[2:]:
                if r_: grows.setdefault(_plain(r_[0]).lower(), []).append(r_)
            for k_, wr_ in wrows.items():
                for gr_ in grows.get(k_) or [None]:
                    if gr_ is None: prob.append("no row %s (render prints %s)" % (wr_[0], " | ".join(wr_[1:]))); continue
                    if len(gr_) != len(wr_): prob.append("row %s has %d cells, render prints %d" % (wr_[0], len(gr_), len(wr_))); continue
                    for col_, w_, g1_ in zip(want[0][1:], wr_[1:], gr_[1:]):
                        if not _cell_ok(w_, g1_): prob.append("%s %s is %s, render prints %s" % (wr_[0], col_, g1_ or "empty", w_))
            prob += ["row %s, which render does not print" % rr_[0][0] for kk_, rr_ in grows.items() if kk_ not in wrows]
        if prob:
            rows.append(("TABLE:%s" % _slug(t_), "FAIL", "the rendered '%s' table differs from the record: %s — a number re-typed, or a table rendered before the record changed; %s" % (t_, "; ".join(prob[:4]), _RENDER)))
        else:
            rows.append(("TABLE:%s" % _slug(t_), "PASS", "the rendered '%s' table matches the record: %d row(s), every cell at render's precision" % (t_, len(want) - 2)))
for t_, h_, g_ in got_blocks:
    if t_ not in {b[0] for b in exp_blocks}:
        rows.append(("TABLE:%s" % _slug(t_), "FAIL", "a rendered '%s' table that render no longer prints from this record (a stale paste, or another study's) — %s" % (t_, _RENDER)))
if not any(_required(h_) for _t, h_, _w in exp_blocks):
    rows.append(("REPORTCHK", "WARN", "the record has no deliverable QoI map (model -> value) and no defined sweep, so render prints no results table to check the write-up against"))

# --- time-consistency: write-up wall-time claims vs manifest wall_time_s (the #117 "9h 36m" units net) ---
models = m.get("models", {}) or {}
truth_secs = [float(mm["wall_time_s"]) for k, mm in (models.items() if isinstance(models, dict) else [])
              if isinstance(mm, dict) and isinstance(mm.get("wall_time_s"), (int, float))]
TIMECUE = re.compile(r'wall\s*[- ]?time|elapsed|runtime|wall\s*clock', re.I)
def to_secs(h, mi, se): return h * 3600 + mi * 60 + se
# a TIMECUE line marks itself + the next 10 lines (covers a table body under a "Wall time"/"Elapsed" header)
time_region = [False] * len(lines)
for i, ln in enumerate(lines):
    if TIMECUE.search(ln):
        for j in range(i, min(len(lines), i + 11)): time_region[j] = True
claim_secs = []
for i, ln in enumerate(lines):
    if not time_region[i]:
        continue
    hms = []
    for mo in re.finditer(r'(\d+)\s*h\s*(\d+)\s*m(?:\s*(\d+)\s*s)?', ln, re.I):        # 9h 36m [12s]
        claim_secs.append((to_secs(int(mo.group(1)), int(mo.group(2)), int(mo.group(3) or 0)), mo.group(0)))
        hms.append(mo.span())
    for mo in re.finditer(r'(?<![:\dh])(\d+)\s*m\s*(\d+)\s*s', ln, re.I):              # 9m 36s, not inside 1h 02m 03s
        if not any(a <= mo.start() < b for a, b in hms):
            claim_secs.append((to_secs(0, int(mo.group(1)), int(mo.group(2))), mo.group(0)))
    for mo in re.finditer(r'(?<!\d)(\d{1,2}):(\d{2}):(\d{2})(?!\d)', ln):              # HH:MM:SS
        claim_secs.append((to_secs(int(mo.group(1)), int(mo.group(2)), int(mo.group(3))), mo.group(0)))
if claim_secs and not truth_secs:
    rows.append(("TIMECHK", "WARN", "write-up states wall-time(s) %s but manifest has no models.*.wall_time_s to "
                 "verify — store sacct Elapsed as wall_time_s so render/reportcheck can check" % ", ".join(s for _, s in claim_secs)))
elif claim_secs and truth_secs:
    def tclose(a, b): return abs(a - b) <= max(60.0, 0.15 * max(a, b))   # 15% or 1-min tolerance
    for secs, s in claim_secs:
        if not any(tclose(secs, t) for t in truth_secs):
            near = min(truth_secs, key=lambda t: abs(t - secs))
            rows.append(("TIMECONFAB", "FAIL", "write-up wall-time '%s' (=%ds) matches NO manifest wall_time_s "
                         "(nearest %ds) -- a units/format confabulation (the #117 '9h 36m' vs 9m36s slip); render "
                         "the Execution Summary from wall_time_s, do not hand-type it" % (s, int(secs), int(near))))


# --- IDENTCLAIM (STUDY_RECORD_SPEC §8): the prose may not claim MORE jointly-identifiable parameters than the
#     identifiability verdict jointly modelled: its jointly_modelled_count (0 when the joint fit was underdetermined,
#     while active_vars_modelled still lists the active set), else the length of active_vars_modelled (a verdict
#     written without the count). Reads identifiability_verdict.json NEXT TO THE MANIFEST; absent => not asked.
_ivp = os.path.join(os.path.dirname(os.path.abspath(sys.argv[2])), "identifiability_verdict.json")
if os.path.isfile(_ivp):
    try: _iv = json.load(open(_ivp))
    except Exception as e: _iv = None; rows.append(("IDENTCLAIM", "FAIL", "identifiability_verdict.json not valid JSON: %s" % e))
    if _iv is not None:
        _ji = _iv.get("joint_identifiability") or {}
        _mod = _ji.get("active_vars_modelled")
        _jc = next((x for x in (_iv.get("jointly_modelled_count"), _ji.get("jointly_modelled_count"))
                    if isinstance(x, int) and not isinstance(x, bool) and x >= 0), None)
        if not isinstance(_mod, list) and _jc is None:
            rows.append(("IDENTCLAIM", "WARN", "identifiability_verdict.json has neither jointly_modelled_count nor a joint_identifiability.active_vars_modelled list — the prose claim cannot be checked"))
        else:
            _nm = _jc if _jc is not None else len(_mod)
            _what = ("jointly_modelled_count; active set " if _jc is not None else "") + (", ".join(map(str, _mod)) if isinstance(_mod, list) else "not listed")
            # a flat direction (tuning_lib: joint_identifiability.flattest_direction_if_near_zero, {name: component}, set when
            # the smallest Hessian eigenvalue is near zero) is one combination the data does not fix, whatever its member
            # count (one member: that parameter is free), so at most jointly_modelled_count - 1 are identified
            _flat = _ji.get("flattest_direction_if_near_zero")
            if isinstance(_flat, dict) and _flat:
                _nm = max(0, _nm - 1); _what = "one less for the flat direction %s; %s" % ("+".join(map(str, _flat)), _what)
            _W = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
            _NUM = r"(\d+|" + "|".join(_W) + ")"
            def _n(sx):
                sx = sx.lower(); return int(sx) if sx.isdigit() else _W.get(sx)
            _claims = []
            # same-line only ([ \t]) and alphabetic filler words: a claim never spans a blank line, and a stray
            # "Re_b=5600" two lines above a "5 of 7 ..." sentence must not become "5600 jointly identifiable".
            # campaign_lib's judge check ident_claims uses these three patterns too (_IDENT_CLAIMS): keep them in step
            _SP = r"[ \t]+"; _WD = r"(?:[A-Za-z][\w\-]*[ \t]+)"
            for mo in re.finditer(r"\b(?:all|every)" + _SP + _NUM + _SP + _WD + r"{0,6}?jointly[ \t\-]+identifiable", txt, re.I): _claims.append((_n(mo.group(1)), mo.group(0)))
            for mo in re.finditer(r"(?<![\w.=])" + _NUM + _SP + r"(?:of|out of)" + _SP + _NUM + _SP + _WD + r"{0,4}?jointly", txt, re.I): _claims.append((_n(mo.group(1)), mo.group(0)))
            for mo in re.finditer(r"(?<![\w.=])(?<!of[ \t])" + _NUM + _SP + _WD + r"{0,4}?(?:are|were|remain|proved|found|is)" + _SP + r"jointly[ \t\-]+identifiable", txt, re.I): _claims.append((_n(mo.group(1)), mo.group(0)))   # not the M of "N of M"
            _over = [(n, sx) for n, sx in _claims if n is not None and n > _nm]
            if _over: rows.append(("IDENTCLAIM", "FAIL", "write-up claims %d jointly identifiable parameter(s) (%r) but identifiability_verdict.json jointly modelled %d (%s) — the claim exceeds what the joint analysis covered; quote the verdict, do not round it up" % (_over[0][0], _over[0][1].strip()[:60], _nm, _what[:80])))
            elif _claims: rows.append(("IDENTCLAIM", "PASS", "joint-identifiability claim(s) %s within the %d jointly modelled (%s)" % (sorted({n for n, _ in _claims if n is not None}), _nm, _what[:70])))
            else: rows.append(("IDENTCLAIM", "PASS", "no 'all N ... jointly identifiable' / 'N of M jointly' claim in the write-up; verdict jointly modelled %d" % _nm))

# --- REPORTCAMP (STUDY_RECORD_SPEC §8): a campaign's numbers reach the write-up as the block `gate.sh render` prints
#     from the record (_campaign_facts), and each number in that block equals the record at the precision it is printed
#     with (half a unit of its last digit), scientific notation included. The lead's rule (cfd_scientist_agent §6): "A
#     number that reaches a report comes from the record, rendered — never hand-typed."
_cf = json.loads(sys.argv[3]) if sys.argv[3:] and sys.argv[3] else None
if _cf:
    _SCI = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
    def _same(raw, truth):
        mo = re.fullmatch(r"[-+]?\d*(?:\.(\d*))?(?:[eE]([-+]?\d+))?", raw)
        return abs(float(raw) - truth) <= 0.5 * 10.0 ** (int(mo.group(2) or 0) - len(mo.group(1) or "")) * (1 + 1e-9)
    _RULE = ("run `gate.sh render %s` and put its Campaign result block in the report as printed (the lead's rule: "
             "'A number that reaches a report comes from the record, rendered — never hand-typed')" % sys.argv[2])
    _ls = txt.splitlines()
    _h = next((i for i, l in enumerate(_ls) if re.search(r"campaign result\W+rendered from the run manifest", l, re.I)), None)
    if _h is None:
        rows.append(("REPORTCAMP", "FAIL", "the manifest records a campaign result (campaign_result.best %.6g) but the write-up has no rendered "
                     "'Campaign result — rendered from the run manifest' block, so its campaign numbers are hand-typed — %s" % (_cf["best"]["objective"], _RULE)))
    else:
        _cells = {}
        for l in _ls[_h + 1:]:
            l = l.strip()
            if not l and not _cells: continue
            if not l.startswith("|"): break
            _p = [x.strip() for x in l.strip("|").split("|")]
            if len(_p) >= 2: _cells.setdefault(_p[0], _p[1])
        def _cell(lab): return next((v for k, v in _cells.items() if re.match(lab, k, re.I)), None)
        _b, _bl, _ho = _cf["best"], _cf.get("baseline"), _cf.get("held_out")
        _want = [("Best objective", r"best objective", _b["objective"])]
        if _bl: _want.append(("Baseline at %s" % _bl["fidelity"], r"baseline at %s\b" % re.escape(str(_bl["fidelity"])), _bl["objective"]))
        if _bl and isinstance(_cf.get("improvement_pct"), (int, float)): _want.append(("Improvement", r"improvement", _cf["improvement_pct"]))
        if _ho: _want.append(("Held-out", r"held-out", _ho["objective"]))
        _pv = _cell(r"best parameters") or ""
        def _param(k):   # the record's name looked up literally: C-mu, kOmegaSST:betaStar and x[0] are names too
            mo = re.search(r"(?:^|,\s*)" + re.escape(str(k)) + r"\s*=\s*(" + _SCI + ")", _pv)
            return mo.group(1) if mo else None
        _want += [("parameter %s" % k, None, float(v)) for k, v in _b["parameters"].items() if isinstance(v, (int, float)) and not isinstance(v, bool)]
        _prob = []
        for lab, rx, truth in _want:
            v = _param(lab[len("parameter "):]) if rx is None else (re.search(_SCI, _cell(rx) or "") or [None])[0]
            if v is None: _prob.append("no %s in the block (the record: %.6g)" % (lab, truth))
            elif not _same(v, truth): _prob.append("%s %s, the record %.6g" % (lab, v, truth))
        for lab, rx, have in (("a held-out value", r"held-out", _ho), ("a baseline value", r"baseline", _bl)):
            if not have and re.search(_SCI, _cell(rx) or ""): _prob.append("%s the record does not have" % lab)
        if _prob:
            rows.append(("REPORTCAMP", "FAIL", "the rendered campaign block disagrees with the record: %s — a number re-typed, or a block rendered "
                         "before the record changed; %s" % ("; ".join(_prob[:4]), _RULE)))
        else:
            rows.append(("REPORTCAMP", "PASS", "the rendered campaign block matches the record: best %.6g (%s at %s), %d parameter(s)%s%s" % (
                _b["objective"], _b.get("eval_id"), _b.get("fidelity"), sum(1 for lab, rx, _t in _want if rx is None),
                ", baseline at %s %.6g, improvement %.2f%%" % (_bl["fidelity"], _bl["objective"], _cf.get("improvement_pct") or 0) if _bl else ", no baseline at the best's fidelity on record",
                ", held-out %.6g" % _ho["objective"] if _ho else "")))
for n, s, d in rows: print("%s\t%s\t%s" % (n, s, d))
PY
)
  while IFS=$'\t' read -r n s dd; do [ -n "$n" ] && row "$n" "$s" "$dd"; done <<<"$out"
  local VD; VD="$(dirname "$M")/reportcheck_verdict.json"
  { printf '{"text":"%s","manifest":"%s","pass":%d,"fail":%d,"rows":[' "$T" "$M" "$pass" "$fail"
    local first=1; for r in "${ROWS[@]}"; do IFS='|' read -r n s d <<<"$r"
      [ $first -eq 1 ] || printf ','; first=0
      printf '{"check":"%s","status":"%s","detail":"%s"}' "$n" "$s" "$(echo "$d"|sed 's/"/\\"/g')"; done
    printf ']}\n'; } > "$VD" 2>/dev/null && echo "  (wrote $VD)"
}

check_render() { # Phase 2: RENDER the canonical numeric deliverable sections FROM the manifest.
  # Every results number is LOOKED UP from the manifest, never hand-typed → the results tables cannot be
  # confabulated or self-contradict (the #100/#107 defect). The cosolver runs this to PRODUCE the tables,
  # writes its prose interpretation AROUND them, then runs `gate.sh reportcheck` before posting. A defined sweep's
  # points (phases/sweep_result.json) are one table, one row per point; reportcheck checks a pasted table by its header.
  #   gate.sh render <manifest.json>
  local M="$1"
  [ -f "$M" ] || { echo "RENDER FAIL: manifest not found: $M" >&2; return 9; }
  command -v python3 >/dev/null 2>&1 || { echo "RENDER FAIL: no python3 to render" >&2; return 9; }
  py - "$M" "$(_campaign_facts "$M")" "$(_sweep_facts "$M")" <<'PY'
import json, sys, re
m = json.load(open(sys.argv[1]))
cf = json.loads(sys.argv[2]) if sys.argv[2:] and sys.argv[2] else None
sw = json.loads(sys.argv[3]) if sys.argv[3:] and sys.argv[3] else None
def isnum(x): return isinstance(x, (int, float)) and not isinstance(x, bool)
def fam(k):
    k = re.sub(r'[\s\-_]', '', str(k).lower()).replace('ε', 'epsilon').replace('ω', 'omega')
    if k in ('dns', 'reference', 'les', 'dnsles', 'ref', 'cfl3d', 'cfl3dsa', 'exp', 'experiment', 'experimental'): return 'ref'
    if k in ('sa', 'spalartallmaras', 'spalart', 'spalartalmaras'): return 'sa'
    if 'kepsilon' in k: return 'kepsilon'
    if 'komega' in k or k == 'sst' or 'kwsst' in k: return 'komega'
    return k
LAB = {"ref": "Reference", "sa": "Spalart-Allmaras", "kepsilon": "k-epsilon", "komega": "k-omega SST"}
deliv = m.get("deliverable", {}) or {}
models = m.get("models", {}) or {}
refblk = m.get("reference", {}) or {}
# two record models of one family (kOmega and kOmegaSST) are two rows, each under its record name: reportcheck never
# merges distinct models, so neither does the table it checks
_RAW = {}
for kk in list(models.keys()) + [x for qv in deliv.values() if isinstance(qv, dict) for x in qv.keys()]:
    _RAW.setdefault(fam(kk), set()).add(re.sub(r'[\s\-_]', '', str(kk).lower()))
def rid(kk): return fam(kk) if fam(kk) == 'ref' or len(_RAW.get(fam(kk), ())) <= 1 else str(kk)
def lab(k):                        # a family's usual name only where it is the model's: a lone kOmega is not "k-omega SST"
    n = next(iter(_RAW.get(k, ())), '')
    if k == 'ref' or k == 'sa' or (k == 'komega' and 'sst' in n) or (k == 'kepsilon' and n == 'kepsilon'): return LAB[k]
    if k in LAB: return next((str(kk) for kk in list(models.keys()) + [x for qv in deliv.values() if isinstance(qv, dict) for x in qv.keys()]
                              if fam(kk) == k), k)
    return k if k not in _RAW else (str(k).replace('_', ' ').replace('-', ' ').strip().title() or k)
# MODORD is DERIVED from the manifest — 'ref' first, then whatever model families this run actually declares
# (models block + any deliverable QoI map), de-duped in declaration order. NOT a hardcoded SA/kε/kω list, so an
# LES {wale,smagorinsky}, an RSM {lrr,ssg}, two k-ε variants, or a 4-model / mesh-sweep study all render.
_seen = []
for kk in list(models.keys()) + [x for qv in deliv.values() if isinstance(qv, dict) for x in qv.keys()]:
    f = rid(kk)
    if f != 'ref' and f not in _seen: _seen.append(f)
MODORD = ['ref'] + _seen
def mrec(k):                       # the models block's entry for row k, keyed as the record keys it (SA, not sa)
    return next((v for kk, v in models.items() if isinstance(v, dict) and rid(kk) == k), None) or models.get(k) or {}
out = []

# --- CAMPAIGN RESULT (_campaign_facts): the best, the baseline AT THE BEST'S FIDELITY, the improvement on it, the
#     held-out result. reportcheck's REPORTCAMP finds this block by its heading and checks each number against the record.
if cf:
    cb, cbl, cho = cf["best"], cf.get("baseline"), cf.get("held_out")
    def g(x): return "%.6g" % x if isnum(x) else str(x)
    out += ["\n### Campaign result — rendered from the run manifest (single source of truth)\n",
            "| Quantity | Value | From |", "|---|---|---|",
            "| Best objective | %s | campaign_result.best: %s at fidelity %s |" % (g(cb["objective"]), cb.get("eval_id"), cb.get("fidelity")),
            "| Best parameters | %s | campaign_result.best.parameters |" % (", ".join("%s=%s" % (k, g(v)) for k, v in cb["parameters"].items()) or "none recorded")]
    if cbl:
        out.append("| Baseline at %s (the best's fidelity) | %s | %s |" % (cbl["fidelity"], g(cbl["objective"]), cbl["source"]))
        if isnum(cf.get("improvement_pct")):
            out.append("| Improvement on that baseline | %.2f%% | (baseline - best) / baseline |" % cf["improvement_pct"])
    else:
        out.append("| Baseline at %s (the best's fidelity) | not recorded | no phases/baseline_result.json objective_%s, no results_db baseline or anchor row there |" % (cb.get("fidelity"), cb.get("fidelity")))
    if cho:
        out.append("| Held-out (final) | %s | results_db %s at fidelity %s (final-eval) |" % (g(cho["objective"]), cho.get("eval_id"), cho.get("fidelity")))

# --- QoI COMPARISON: every deliverable key that maps model->number (reattachment, separation, cf_peak, cl, ...) ---
for qk, v in deliv.items():
    if not isinstance(v, dict) or qk.endswith('_pct') or 'metric' in qk.lower(): continue
    vals = {rid(kk): vv for kk, vv in v.items() if isnum(vv)}
    if not any(f != 'ref' for f in vals): continue     # a real model->value QoI map (>=1 non-ref model, any name)
    refv = vals.get('ref')
    if refv is None:
        rr = refblk.get(qk + '_x') or refblk.get(qk)
        if isnum(rr): refv = float(rr); vals['ref'] = refv
    title = qk.replace('_', ' ').strip().title()
    out += ["\n### %s — rendered from the run manifest (single source of truth)\n" % title,
            "| Model | %s | Δ vs reference |" % title, "|---|---|---|"]
    devs = []
    for k in MODORD:
        if k not in vals: continue
        val = vals[k]
        if k == 'ref' or refv is None or refv == 0:
            err = "—"
        else:
            p = (val - refv) / abs(refv) * 100.0; err = "%+.1f%%" % p; devs.append((abs(p), k, p))
        out.append("| %s | %.4g | %s |" % (lab(k), val, err))
    if devs:
        devs.sort(reverse=True); _, mk, mp = devs[0]
        out.append("\n> Largest deviation from reference: **%s %+.1f%%**. Whether that is expected for the model or a setup issue is for the reviewer to judge." % (lab(mk), mp))

# --- SETUP (auditable): RAS model + wall treatment per model, so the near-wall setup is verifiable from the deliverable ---
srows = []
for k in MODORD:
    if k == 'ref': continue
    mm = mrec(k)
    if not mm: continue
    ras = mm.get('ras_model') or "— **(NOT in manifest — record models.%s.ras_model)**" % k
    wf = mm.get('wall_functions') or mm.get('wall_treatment') or "— **(NOT in manifest — record wall_functions)**"
    if isinstance(wf, dict): wf = ", ".join("%s=%s" % (a, b) for a, b in wf.items())
    srows.append("| %s | %s | %s |" % (lab(k), ras, wf))
if srows:
    out += ["\n### Turbulence setup — auditable from the manifest\n",
            "| Model | RAS model | Wall treatment |", "|---|---|---|"] + srows

# --- CONVERGENCE (measured QoI drift) ---
crows = []
for k in MODORD:
    if k == 'ref': continue
    mm = mrec(k)
    if not mm: continue
    d = mm.get("qoi_drift_pct"); gc = mm.get("gate_converged") or mm.get("converged")
    ds = ("%.3f%%" % d) if isnum(d) else str(d)
    crows.append("| %s | %s | %s |" % (lab(k), ds, str(gc)))
if crows:
    out += ["\n### Convergence — measured QoI drift (from the manifest)\n",
            "| Model | QoI drift | Converged gate |", "|---|---|---|"] + crows

# --- EXECUTION (wall-time rendered from wall_time_s so a "9h 36m" units confabulation is impossible) ---
def fmt_hms(s):
    s = int(round(s)); h, r = divmod(s, 3600); mi, se = divmod(r, 60)
    return ("%dh %02dm %02ds" % (h, mi, se)) if h else (("%dm %02ds" % (mi, se)) if mi else "%ds" % se)
erows = []
for k in MODORD:
    if k == 'ref': continue
    mm = mrec(k)
    if not mm: continue
    jid = mm.get("job_id"); it = mm.get("iterations") or mm.get("endTime"); wt = mm.get("wall_time_s")
    erows.append("| %s | %s | %s | %s |" % (lab(k), jid if jid else "—",
                 it if it else "—", fmt_hms(wt) if isnum(wt) else "— (no wall_time_s)"))
if erows:
    out += ["\n### Execution Summary — rendered from the manifest (wall time from `wall_time_s`, never hand-typed)\n",
            "| Model | Job ID | Iterations | Wall time |", "|---|---|---|---|"] + erows

# --- SWEEP (a defined sweep's points, phases/sweep_result.json through _sweep_facts): one row per point, its parameter
#     columns and one column per QoI at the record's values. reportcheck reads it through its header, so the pasted
#     table always checks.
if sw and sw.get("models"):
    pn = sorted({n for v in sw["models"].values() for n in (v.get("params") or {})})
    qn = sorted(sw.get("qoi") or {})
    def g6(x): return "%.6g" % x if isnum(x) else "—"
    out += ["\n### Sweep — rendered from phases/sweep_result.json (single source of truth)\n",
            "| Point | %s |" % " | ".join(pn + qn), "|---|" + "---|" * (len(pn) + len(qn))]
    for k, v in sw["models"].items():
        out.append("| %s | %s |" % (k, " | ".join([g6((v.get("params") or {}).get(n)) for n in pn]
                                                  + [g6((v.get("qoi") or {}).get(q)) for q in qn])))

if refblk.get("source"):
    rq = refblk.get("gate_qoicheck", "")
    out.append("\n**Reference:** %s%s" % (refblk["source"], (" — `gate.sh qoicheck` %s" % rq) if rq else ""))

# --- RUN PROVENANCE (PR-minimal): what THIS run produced, so a stale-PR link is contradicted by the record ---
prov = m.get("provenance", {}) or m.get("run", {}) or {}
if prov:
    br = prov.get("branch"); co = prov.get("commit"); df = prov.get("deliverable_files")
    out.append("\n**Run provenance:** branch `%s`%s%s" % (br or "?", (" @ `%s`" % co) if co else "",
               (" — %d deliverable file(s)" % len(df)) if isinstance(df, list) else ""))

out.append("\n*Every number above is rendered directly from `%s` (the single source of truth) — do NOT re-type them elsewhere. "
           "Run `gate.sh reportcheck <post_text> %s` before posting.*" % (sys.argv[1], sys.argv[1]))
print("\n".join(out))
PY
}

check_magnitude() { # RELATIVE magnitude sanity across a comparison series — NEVER an absolute threshold.
  # Sibling-outlier (one MODEL >> its siblings) = mis-extraction FAIL (the SA-40x net, worker-facing);
  # reference-relative (reference peak far from the models' median) = WARN that any RMSE/whole-curve
  # ranking is magnitude-dominated -> rank by shape/reattachment (analyst/judge-facing, the #117 lesson).
  local libp; libp="$(_find_lib postprocess_lib.py)"      # beside this gate (tools/, flat), then in cfd-postprocess-lib/
  if [ -z "$libp" ] || [ ! -f "$libp" ]; then row MAGNITUDE WARN "postprocess_lib.py not found beside this gate or in its cfd-postprocess-lib/ — cannot run relative magnitude check; stage it in tools/ next to gate.sh"; return 0; fi
  if [ "$#" -lt 2 ]; then row MAGNITUDE WARN "need >=2 series CSVs (models [+ reference]) to compare"; return 0; fi
  local out verdict; out="$(python3 "$libp" magnitude "$@" 2>&1)"; verdict="$(printf '%s\n' "$out" | head -1 | awk '{print $1}')"
  case "$verdict" in
    SIBLING_OUTLIER)         row MAGNITUDE FAIL "$out" ;;
    REF_MAGNITUDE_DOMINATED) row MAGNITUDE WARN "$out" ;;
    NORM_SCALE_SUSPECT)      row MAGNITUDE WARN "$out" ;;   # curve tracks ref SHAPE at a ~constant offset -> verify U_ref/normalization before trusting magnitude/RMSE
    OK)                      row MAGNITUDE PASS "relative magnitudes consistent (no sibling outlier; reference peak comparable to the models)" ;;
    *)                       row MAGNITUDE WARN "magnitude check inconclusive: $out" ;;
  esac
  return 0
}

check_meshindep() { # SPATIAL V&V: is the QoI independent of mesh RESOLUTION? args: <tol%> <coarse> <medium> [<fine>]
  # Mesh-independent iff the relative change between the two FINEST meshes is below tol AND (with >=3 meshes)
  # the change is SHRINKING with refinement. A drifting QoI is mesh-DEPENDENT -> report provisional, refine.
  # tol = min(2, the improvement to be claimed / 10); run it once per tracked quantity (the optimized one included).
  local tol="${1:-2}"; shift || true
  local -a q=("$@")
  if [ "${#q[@]}" -lt 2 ]; then row MESHINDEP WARN "need a tol% + >=2 QoI values coarse..fine: gate.sh meshindep 2 <coarse> <medium> [fine]"; return 0; fi
  local n=${#q[@]}
  local fine="${q[$((n-1))]}" med="${q[$((n-2))]}" d_fine verdict detail
  d_fine=$(awk -v a="$med" -v b="$fine" 'BEGIN{ if(b==0){print 999.9} else {d=(b-a)/b; if(d<0)d=-d; printf "%.2f", d*100} }')
  if awk -v d="$d_fine" -v t="$tol" 'BEGIN{exit !(d<t)}'; then
    verdict=PASS; detail="finest-pair change ${d_fine}% < ${tol}% -> mesh-INDEPENDENT: the coarser mesh of the passing pair is the production mesh (record mesh.levels + mesh.production; gate.sh meshdepth checks them)"
  else
    verdict=FAIL; detail="finest-pair change ${d_fine}% >= ${tol}% -> mesh-DEPENDENT; value is PROVISIONAL, refine further (do NOT report as a converged result — spatial twin of 'endTime != converged')"
  fi
  if [ "$n" -ge 3 ]; then
    local coarse="${q[$((n-3))]}" shrink
    shrink=$(awk -v c="$coarse" -v m="$med" -v f="$fine" 'BEGIN{ dc=m-c; if(dc<0)dc=-dc; df=f-m; if(df<0)df=-df; print (df<=dc)?"yes":"no" }')
    if [ "$shrink" = no ]; then detail="$detail; WARNING: change is NOT shrinking with refinement -> non-asymptotic/oscillating, verdict unreliable"; [ "$verdict" = PASS ] && verdict=WARN; fi
  fi
  row MESHINDEP "$verdict" "$detail"
  return 0
}

check_judge() { # THE JUDGE'S MECHANICAL ARM: verify the COMMITTED artifacts vs the manifest, independently.
  # gate.sh judge <manifest.json> <committed_model_csv>...   (pass every model CSV that got committed)
  # Catches the #122 class: raw-tau_x/off-contract committed CSV, a committed file that doesn't match the
  # reported reattachment, and SCOPE creep (models committed that the task never asked for = stale k-eps/k-omega).
  local M="$1"; shift || true
  [ -f "$M" ] || { echo "  JUDGE FAIL: manifest not found: $M"; fail=$((fail+1)); return 9; }
  command -v python3 >/dev/null 2>&1 || { row JUDGE WARN "no python3 — verify committed artifacts vs manifest by hand"; return 0; }
  local libp; libp="$(_find_lib postprocess_lib.py)"      # beside this gate (tools/, flat), then in cfd-postprocess-lib/
  local out
  out=$(py - "$M" "$libp" "$@" <<'PY'
import sys, os, json, re, numpy as np
M, libp = sys.argv[1], sys.argv[2]; committed = sys.argv[3:]
sys.path.insert(0, os.path.dirname(libp))
try: import postprocess_lib as L
except Exception as e: print("JUDGE\tWARN\tpostprocess_lib unavailable (%s) — cannot re-verify"%e); sys.exit(0)
m = json.load(open(M))
task_models = set(str(k).lower() for k in (m.get("models",{}) or {}).keys())
reported = {str(k).lower(): v for k,v in ((m.get("deliverable",{}) or {}).get("reattachment",{}) or {}).items()}
def fam(s):
    s=re.sub(r'[\s\-_.]','',s.lower()); s=re.sub(r'^c[fp]','',s); s=re.sub(r'csv$','',s)
    if 'kepsilon' in s or 'keps' in s: return 'kepsilon'
    if 'komega' in s or 'komg' in s or 'komeg' in s: return 'komega'
    if 'dns' in s or 'les' in s or 'referen' in s: return 'reference'
    if s.startswith('sa') or 'spalart' in s: return 'sa'
    return s
rows=[]; committed_models=set(); cf_models=set()
for p in committed:
    name=fam(os.path.basename(p))
    if name=='reference': continue
    committed_models.add(name)
    hdr=""
    try:
        for ln in open(p):
            if ln.startswith('#'): hdr+=ln
            else: break
    except Exception as e:
        rows.append(("JUDGE:%s"%name,"FAIL","committed CSV unreadable: %s"%e)); continue
    if ('quantity=' not in hdr.lower()) or ('tau_x' in hdr.lower()):
        rows.append(("CONV:%s"%name,"FAIL","committed CSV header is OFF-CONTRACT — not an extract_cf/derive_cf output (raw-tau_x = the #122 model bug). header: %s"%(hdr.strip().replace(chr(10),' | ')[:90]))); continue
    # the series' declared quantity decides the check: a Cp curve is checked as Cp, and a reattachment is a Cf quantity;
    # only a Cp curve skips it (any other curve is checked as Cf, as before)
    qty=str(L.read_convention(p).get("quantity") or "Cf"); cf_like=not qty.lower().startswith("cp")
    if cf_like: cf_models.add(name)
    try:
        x,y=np.loadtxt(p,delimiter=",",comments="#",unpack=True); o=np.argsort(x); x,y=x[o],y[o]
        r=L.main_reattachment(x,y) if cf_like else None; ok,why=L.qoicheck(x,y,"Cf" if cf_like else qty)
    except Exception as e:
        rows.append(("JUDGE:%s"%name,"FAIL","recompute failed: %s"%e)); continue
    if not cf_like:
        rows.append(("QOI:%s:%s"%(name,qty),"PASS" if ok else "FAIL",("committed %s curve passes qoicheck %s (no reattachment: that is read from a Cf curve)"%(qty,qty)) if ok else "committed %s curve degenerate: %s"%(qty,why)))
        continue
    if not ok: rows.append(("QOI:%s"%name,"FAIL","committed curve degenerate: %s"%why))
    rep=reported.get(name)
    if rep is None: rows.append(("JUDGE:%s"%name,"WARN","no manifest reattachment to check %s against"%name))
    elif r is None: rows.append(("MATCH:%s"%name,"FAIL","committed CSV yields NO reattachment, but manifest reports %.3f — committed file is NOT the reported curve"%float(rep)))
    elif abs(r-float(rep))>0.1: rows.append(("MATCH:%s"%name,"FAIL","committed reattach %.3f != manifest %.3f"%(r,float(rep))))
    else: rows.append(("MATCH:%s"%name,"PASS","committed %.3f == manifest %.3f"%(r,float(rep))))
# with a reported reattachment, a model counts only through a Cf curve: a Cp curve never stands in for its missing one
scope_models=cf_models if reported else committed_models
extra=scope_models-task_models; missing=task_models-scope_models
if extra: rows.append(("SCOPE","FAIL","committed models %s are NOT in the task %s — stale/unwanted (the #122 k-eps/k-omega). Tell the cosolver to have the analyst remove them."%(sorted(extra),sorted(task_models))))
if missing: rows.append(("SCOPE","FAIL","task models %s missing from the committed deliverable"%sorted(missing)))
if not extra and not missing: rows.append(("SCOPE","PASS","committed models == task models %s"%sorted(task_models)))
for n,s,d in rows: print("%s\t%s\t%s"%(n,s,d))
PY
)
  while IFS=$'\t' read -r n s dd; do [ -n "$n" ] && row "$n" "$s" "$dd"; done <<<"$out"
  return 0
}

check_repaircheck() { # ENFORCE the FoamAgent-consult — the "natural but not ENFORCED" gap. A solve handed back as
  # BLOCKED/FAILED must carry PROOF that foam_agent_review was consulted with the FULL trio (problem statement +
  # complete case + the exact error) BEFORE escalating — the un-skippable half of the grad-student repair loop
  # (cfd-error-triage §CONSULT and §LEAVE THE PROOF). A gate cannot intercept the runtime MCP call, so it demands the
  # ARTIFACT the loop must leave behind: foamagent_repair.json. Provenance-aware: review only sees a case FoamAgent
  # AUTHORED (MODE B/C), so a non-authored case (MODE A = adapt a provided base) is NOT forced to fake a FoamAgent
  # record — it must instead document a REAL fallback (tutorial-grep + cfd-error-triage). A CONFIRMED clean success
  # (solver log ends 'End', no FATAL) needs no record. The JUDGE re-runs this on every blocked/failed hand-off.
  #   gate.sh repaircheck <case_dir> [<manifest.json>]
  local D="$1" M="${2:-}"
  echo "### gate.sh repaircheck: $D (enforce FoamAgent-consult before escalating)"
  [ -d "$D" ] || { row REPAIR FAIL "case dir not found: $D"; return 9; }
  [ -z "$M" ] && [ -f "$D/run_manifest.json" ] && M="$D/run_manifest.json"
  # A CONFIRMED clean success needs no repair record: newest solver log ends with 'End' AND no FOAM FATAL anywhere.
  local LOG; LOG=$(_solver_log "$D")
  local fatal; fatal=$(grep -lE 'FOAM FATAL' "$D"/log.* 2>/dev/null | head -1)
  local ended=0; [ -n "$LOG" ] && tail -n 40 "$LOG" 2>/dev/null | grep -qE '^[[:space:]]*End([[:space:]]|$)' && ended=1
  local REC="$D/foamagent_repair.json"
  if [ ! -f "$REC" ]; then
    if [ -z "$fatal" ] && [ "$ended" = 1 ]; then
      row REPAIR PASS "confirmed clean solve (log ends 'End', no FATAL) — no repair needed; foamagent_repair record not required"
    else
      row REPAIR FAIL "NOT a confirmed clean success (FATAL=$([ -n "$fatal" ] && echo yes || echo no), End=$ended) and NO $REC — you may NOT hand back blocked/failed without FIRST consulting foam_agent_review with the FULL trio (problem statement + complete case + exact error) and recording it in foamagent_repair.json. For a non-authored (MODE A) case where review can't see the case, record the documented tutorial-grep fallback instead. (cfd-error-triage §CONSULT)"
    fi
    return 0
  fi
  command -v python3 >/dev/null 2>&1 || { row REPAIR WARN "no python3 to parse $REC — verify the FoamAgent-consult record by hand"; return 0; }
  local out; out=$(py - "$REC" "${M:-/dev/null}" <<'PY'
import sys, json
rec_p, man_p = sys.argv[1], sys.argv[2]
def emit(n, ok, m): print("%s\t%s\t%s" % (n, "PASS" if ok else "FAIL", m))
try: r = json.load(open(rec_p))
except Exception as e: emit("REPAIRREC", False, "foamagent_repair.json not valid JSON: %s" % e); sys.exit(0)
# provenance: the record's own value wins; else plan.mode (A=not-authored, B/C=authored); else default authored (safer)
prov = str(r.get("provenance", "")).lower()
if prov not in ("foamagent-authored", "not-authored"):
    mode = None
    try: mode = (json.load(open(man_p)).get("plan") or {}).get("mode")
    except Exception: pass
    prov = "not-authored" if mode == "A" else "foamagent-authored"
attempts = r.get("attempts") or []
na = len(attempts) if isinstance(attempts, list) else 0
outcome = str(r.get("outcome", "")).lower()
if prov == "not-authored":
    fb = r.get("fallback_method")
    emit("REPAIRFALLBACK", na >= 1 and bool(fb),
         ("non-authored case: FoamAgent review N/A; documented fallback '%s' over %d attempt(s)" % (str(fb)[:60], na))
         if (na >= 1 and fb) else
         "non-authored (MODE A) case still needs a REAL documented repair attempt (tutorial-grep + cfd-error-triage) before escalating — set fallback_method and record attempts[]")
else:
    trio = r.get("trio") or {}
    consulted = r.get("consulted") is True
    miss = [k for k in ("user_requirement", "errors", "case_dir") if not bool(trio.get(k))]
    ok = consulted and not miss and na >= 1
    if ok:
        emit("REPAIRCONSULT", True, "foam_agent_review consulted with the FULL trio over %d attempt(s)" % na)
    else:
        why = []
        if not consulted: why.append("consulted!=true (foam_agent_review was not called)")
        if miss: why.append("trio incomplete — missing %s (feed the problem statement + complete case + exact error)" % miss)
        if na < 1: why.append("no attempts[] recorded")
        emit("REPAIRCONSULT", False, "FoamAgent-consult NOT proven: %s. This is the un-skippable step — consult review before escalating." % "; ".join(why))
# a BLOCKED hand-off must be the STRUCTURED escalation (trajectory + hypothesis + the ask)
if outcome == "blocked":
    hyp = r.get("best_hypothesis"); gd = r.get("guidance_needed")
    emit("REPAIRESCALATE", bool(hyp) and bool(gd),
         ("structured blocked report: trajectory(%d) + best_hypothesis + guidance_needed present" % na)
         if (hyp and gd) else
         "outcome=blocked but the escalation is not STRUCTURED — a blocked hand-off needs best_hypothesis AND guidance_needed (plus the attempts[] trajectory) so the professor can act on it")
elif outcome and outcome != "resolved":
    emit("REPAIROUTCOME", False, "outcome=%r — must be 'resolved' or 'blocked'" % outcome)
PY
)
  while IFS=$'\t' read -r n s dd; do [ -n "$n" ] && row "$n" "$s" "$dd"; done <<< "$out"
}

check_yplus() { # y+ appropriateness (the mesh-QUALITY half's missing gate): the achieved wall y+ must match the wall
  # treatment. wall-RESOLVED (low-Re / nut*LowRe*) needs y+ ~1 (viscous sublayer); wall-FUNCTION (nutkWallFunction)
  # needs y+ in the log layer [~30,300]. Reads the yPlus function-object output. args: <case_dir> <wall_treatment>
  local D="$1" wt; wt="$(echo "${2:-}" | tr '[:upper:]' '[:lower:]')"
  echo "### gate.sh yplus: $D (wall_treatment=${2:-unspecified})"
  [ -d "$D" ] || { row YPLUS FAIL "case dir not found: $D"; return 9; }
  local YP; YP=$(ls -t "$D"/postProcessing/yPlus*/*/yPlus.dat 2>/dev/null | head -1)
  [ -z "$YP" ] && YP=$(ls -t "$D"/postProcessing/*/*/yPlus*.dat 2>/dev/null | head -1)
  if [ -z "$YP" ]; then row YPLUS FAIL "MISSING yPlus FO output (postProcessing/yPlus*/*/yPlus.dat) — wall resolution CANNOT be verified (absent instrumentation is a FAIL, not a silent pass). Register a yPlus function object and re-run."; return 0; fi
  local lasttime; lasttime=$(grep -vE '^[[:space:]]*#' "$YP" 2>/dev/null | awk 'NF>=5{t=$1} END{print t}')
  local stats; stats=$(grep -vE '^[[:space:]]*#' "$YP" 2>/dev/null | awk -v T="$lasttime" 'NF>=5 && $1==T {mc=$(NF-1)+0; ac=$NF+0; if(mc>mx)mx=mc; s+=ac; n++} END{if(n>0)printf "%.4g %.4g %d",mx,s/n,n; else print "NA NA 0"}')
  local ymax yavg yn; read -r ymax yavg yn <<<"$stats"
  if [ "${yn:-0}" -lt 1 ]; then row YPLUS FAIL "could not parse y+ from $(basename "$YP") — wall resolution unverifiable; confirm the yPlus FO wrote a readable last-time block and re-run."; return 0; fi
  case "$wt" in
    *resolv*|*lowre*|*low-re*|*sublayer*)
      if awk "BEGIN{exit !($ymax>10)}"; then row YPLUS FAIL "wall-RESOLVED requested but max y+=$ymax > 10 — the viscous sublayer is NOT resolved; refine the near-wall layer toward y+~1 (a low-Re model on y+>>1 is invalid)."
      elif awk "BEGIN{exit !($ymax>5)}"; then row YPLUS WARN "wall-resolved: max y+=$ymax in (5,10] — marginal; aim for y+~1."
      else row YPLUS PASS "wall-resolved: max y+=$ymax (<=5), mean=$yavg — sublayer resolved."; fi ;;
    *function*|*wallfunc*|*highre*|*high-re*|*log*)
      if awk "BEGIN{exit !($yavg<11 || $yavg>500)}"; then row YPLUS FAIL "wall-FUNCTION requested but mean y+=$yavg is outside the valid range — a wall function needs y+ in the log layer [~30,300] (buffer/sublayer <11 or >500 is invalid). Adjust the first-cell height."
      elif awk "BEGIN{exit !($yavg<30 || $yavg>300)}"; then row YPLUS WARN "wall-function: mean y+=$yavg just outside [30,300] — acceptable but not ideal."
      else row YPLUS PASS "wall-function: mean y+=$yavg in [30,300], max=$ymax — log layer."; fi ;;
    *) row YPLUS WARN "wall_treatment unspecified — measured max y+=$ymax mean=$yavg; pass 'wall-resolved' | 'wall-function' so the band can be checked." ;;
  esac
}

check_meshdepth() { # PROVENANCE-CONDITIONAL mesh depth (the step-4 rule): a SELF-BUILT mesh must carry a PASSED
  # mesh-independence study (+ quality); a TRUSTED/PROVIDED mesh needs quality + y+ + a CITED source (the citation is
  # the PROOF the independence study was already done — so 'trusted' is not a free skip). Reads the manifest's `mesh`
  # block (provenance/source/gate_meshcheck/gate_meshindep/gate_yplus). Unknown provenance => treated as self-built
  # (require the study; fail-safe). The study itself is read from mesh.levels (cfd-mesh-independence): refinement
  # ratio >= 1.3 per direction (MESHRATIO), tolerance <= 2% (MESHTOL), the optimized quantity tracked on every level
  # (MESHQTY), and mesh.production = the coarser mesh of a passing pair (MESHPROD); a trusted mesh with an optimized
  # quantity needs one finer spot-check or a recorded waiver (MESHSPOT). args: <manifest.json> [case_dir]
  local M="$1"
  echo "### gate.sh meshdepth: $M"
  [ -f "$M" ] || { row MESHDEPTH FAIL "manifest not found: $M"; return 9; }
  command -v python3 >/dev/null 2>&1 || { row MESHDEPTH WARN "no python3 to parse the manifest mesh block"; return 0; }
  local out; out=$(py - "$M" <<'PY'
import sys, json, re, os
try: m = json.load(open(sys.argv[1]))
except Exception as e: print("MESHDEPTH\tFAIL\tmanifest not valid JSON: %s" % e); sys.exit(0)
if not isinstance(m, dict): print("MESHDEPTH\tFAIL\tmanifest is not a JSON object"); sys.exit(0)
def _d(x): return x if isinstance(x, dict) else {}
def norm(p):
    if re.search(r'built|self|generat|blockmesh', p): return 'built'
    if re.search(r'trust|acquir|download|benchmark|databas', p): return 'trusted'
    if re.search(r'provid|user|supplied', p): return 'provided'
    return 'unknown'
def num(x):
    if isinstance(x, bool): return None
    try: return float(x)
    except (TypeError, ValueError): return None
def is_placeholder(q):   # template text such as "<physical QoI>"; "<Cf>" (a time average) is a name
    q = q.strip() if isinstance(q, str) else ""
    return q.startswith("<") and q.endswith(">") and re.search(r"[\s,]", q[1:-1]) is not None
# --- what every level must track, by the name the levels use: the architect's mesh_plan.tracked_quantities (known at
#     plan time, before the study) and the contract's objective.quantity (the optimized scalar, after the consult).
#     plan.campaign.objective.quantities keys are reference COMPONENTS (e.g. Cf), not the optimized scalar.
_plan = _d(m.get("plan"))
_mp = _d(_d(_plan.get("numerics_strategy")).get("mesh_plan"))
_tq = _mp.get("tracked_quantities")
_tq = [_tq] if isinstance(_tq, str) else (_tq if isinstance(_tq, list) else [])
placeholders = [q for q in _tq if is_placeholder(q)]
plan_names = [str(q) for q in _tq if isinstance(q, str) and q.strip() and not is_placeholder(q)]
try: _ct = json.load(open(os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "contracts", "design.contract.json")))
except Exception: _ct = {}
_cq = _d(_d(_ct).get("objective")).get("quantity")
opt_q = str(_cq) if _cq else None
optimizing = bool(opt_q) or _plan.get("mode") == "E" or bool(_plan.get("campaign"))
_mesh_raw = m.get("mesh")
if _mesh_raw is not None and not isinstance(_mesh_raw, dict):
    print("MESHDEPTH\tFAIL\tmanifest mesh is %s, not an object" % type(_mesh_raw).__name__); sys.exit(0)
MESH = _d(_mesh_raw)

def check(mesh, sfx, required, opt_name):
    def out(n, s, msg): print("%s%s\t%s\t%s" % (n, sfx, s, msg))
    def emit(n, ok, msg): out(n, "PASS" if ok else "FAIL", msg)
    if not isinstance(mesh, dict):
        out("MESHDEPTH", "FAIL", "mesh block is %s, not an object" % type(mesh).__name__); return
    kind = norm(str(mesh.get("provenance", "")).strip().lower())
    mc = str(mesh.get("gate_meshcheck", "")).upper()
    mi = str(mesh.get("gate_meshindep", "")).upper()
    yp = str(mesh.get("gate_yplus", "")).upper()
    src = str(mesh.get("source", "")).strip()
    raw = mesh.get("levels") if isinstance(mesh.get("levels"), list) else []
    bad = [i for i, l in enumerate(raw) if not (isinstance(l, dict) and l.get("name") and (num(l.get("cells")) or 0) > 0 and isinstance(l.get("qoi"), dict))]
    lv = sorted([l for i, l in enumerate(raw) if i not in bad], key=lambda l: num(l["cells"]))
    names = [str(l["name"]) for l in lv]
    common = sorted(set.intersection(*[{q for q, v in l["qoi"].items() if num(v) is not None} for l in lv])) if lv else []
    tol = num(mesh.get("tolerance_pct"))
    tol_use = tol if (tol is not None and 0 < tol <= 2) else 2.0
    def change(a, b, q):
        va, vb = num(a["qoi"][q]), num(b["qoi"][q])
        return abs(vb - va) / abs(vb) * 100 if vb else (0.0 if va == vb else float("inf"))
    ch = [{q: change(lv[i], lv[i + 1], q) for q in common} for i in range(len(lv) - 1)]
    ok_pair = [bool(c) and all(v < tol_use for v in c.values()) for c in ch]
    valid = [i for i in range(len(lv) - 1) if all(ok_pair[i:])]
    prod = mesh.get("production")
    prod = str(prod) if prod not in (None, "") else None
    fmt = lambda c: ", ".join("%s %.2f%%" % (q, v) for q, v in c.items())
    if kind in ("built", "unknown"):
        tag = "" if kind == "built" else " (mesh.provenance unset -> treated as self-built, fail-safe: declare it)"
        ok = mc == "PASS" and (mi == "PASS" or bool(valid))
        emit("MESHDEPTH", ok,
             ("self-built mesh: mesh-independence study PASSED + quality PASSED%s" % tag) if ok else
             ("self-built mesh REQUIRES a PASSED independence study AND quality: meshindep=%s meshcheck=%s%s — run the study (mesh.levels) + gate.sh meshcheck and record mesh.gate_meshindep/gate_meshcheck" % (mi or ("PASS" if valid else "MISSING"), mc or "MISSING", tag)))
    else:
        miss = []
        if not src: miss.append("no mesh.source citation (the citation IS the proof the study was already done — 'trusted' is not a free skip)")
        if mc != "PASS": miss.append("gate_meshcheck=%s" % (mc or "MISSING"))
        if yp != "PASS": miss.append("gate_yplus=%s" % (yp or "MISSING"))
        emit("MESHDEPTH", not miss,
             ("%s mesh: cited source + quality + y+ all PASS (grid independence inherited from the cited study)" % kind) if not miss
             else ("%s mesh needs a CITED source + quality + y+ PASS: %s" % (kind, "; ".join(miss))))
        if len(lv) >= 2: out("MESHSPOT", "PASS", "finer spot-check recorded: %s" % names)
        elif optimizing:
            w = str(mesh.get("spot_check_waived") or "").strip()
            if w: out("MESHSPOT", "PASS", "finer spot-check waived: %s" % w[:200])
            else: out("MESHSPOT", "FAIL", "%s mesh in a study that optimizes %s: run ONE finer spot-check (record both meshes in mesh.levels) unless the source validated this same quantity — then give the reason in mesh.spot_check_waived" % (kind, opt_name or opt_q or "a quantity"))
        elif str(mesh.get("spot_check_waived") or "").strip(): out("MESHSPOT", "N/A", "%s mesh, no optimized quantity yet; spot-check waived: %s" % (kind, str(mesh.get("spot_check_waived"))[:120]))
        else: out("MESHSPOT", "WARN", "%s mesh, no optimized quantity yet: cited source + quality + y+ suffice for a simulation; if this study will CALIBRATE, record ONE finer spot-check (mesh.levels) or mesh.spot_check_waived now — the campaign's gate requires it" % kind)
    if bad: out("MESHSTUDY", "FAIL", "mesh.levels entr(ies) %s need name + cells (> 0) + qoi{quantity: value}" % bad)
    if len(lv) < 2:
        if kind in ("built", "unknown"):
            out("MESHPROD", "FAIL", "self-built mesh: record the refinement study in mesh.levels (>= 2 meshes, each {name, cells, qoi}) and name mesh.production, the mesh every later run uses")
        elif optimizing and not prod:
            out("MESHPROD", "FAIL", "name mesh.production: this %s mesh's name, the fidelity name the contract and results_db use (MESHFID and the final check read it)" % kind)
        else: out("MESHPROD", "N/A" if not prod else "PASS", ("single %s mesh %s is the production mesh" % (kind, prod)) if prod else ("single %s mesh: it is the production mesh" % kind))
        return
    dim = num(mesh.get("dim"))
    if dim not in (1.0, 2.0, 3.0):
        out("MESHRATIO", "FAIL", "declare mesh.dim (the number of refined directions: 2 for a 2-D case, 3 for 3-D) so the per-direction refinement ratio can be computed")
    else:
        r = [(num(lv[i + 1]["cells"]) / num(lv[i]["cells"])) ** (1.0 / dim) for i in range(len(lv) - 1)]
        low = [("%s->%s" % (names[i], names[i + 1]), round(x, 2)) for i, x in enumerate(r) if round(x, 2) < 1.3]
        emit("MESHRATIO", not low, ("per-direction refinement ratio(s) %s >= 1.3" % [round(x, 2) for x in r]) if not low else
             ("refinement ratio below 1.3 per direction: %s — a slightly finer mesh cannot show independence; refine by >= 1.3 per direction (~1.7x cells in 2-D, ~2.2x in 3-D)" % low))
    if tol is None: out("MESHTOL", "FAIL", "declare mesh.tolerance_pct = min(2, the improvement to be claimed / 10), set before the study")
    else: emit("MESHTOL", 0 < tol <= 2, ("tolerance %.3g%% (<= 2%%)" % tol) if 0 < tol <= 2 else
               ("tolerance %.3g%% — the rule caps it at 2%% and at a tenth of the improvement to be claimed; a looser tolerance lets the mesh decide the result" % tol))
    miss = [q for q in required if q not in common]
    if not common: out("MESHQTY", "FAIL", "no quantity has a numeric value on every level (mesh.levels[].qoi) — nothing to compare")
    elif optimizing and not opt_name and not required:
        out("MESHQTY", "FAIL", "this study optimizes a quantity but no tracked quantity is declared: fill plan.numerics_strategy.mesh_plan.tracked_quantities with the optimized quantity's name (and the physical QoI), the names the levels' qoi keys use%s" % (" (only placeholders: %s)" % placeholders if placeholders else ""))
    elif miss: out("MESHQTY", "FAIL", "%s not tracked on every level (tracked: %s) — independence must hold for the quantity being optimized (key the level qoi by the contract's objective.quantity) and for the plan's tracked quantities" % (miss, common))
    elif opt_name and set(common) <= {opt_name}: out("MESHQTY", "WARN", "only the optimized quantity is tracked (%s); track a physical QoI as well unless the objective is one" % common)
    elif placeholders: out("MESHQTY", "WARN", "tracked on every level: %s; template placeholders still in mesh_plan.tracked_quantities: %s" % (common, placeholders))
    else: out("MESHQTY", "PASS", "tracked on every level: %s" % common)
    pairs = "; ".join("%s->%s: %s" % (names[i], names[i + 1], fmt(c)) for i, c in enumerate(ch))
    if not common: return
    if not valid: out("MESHPROD", "FAIL", "no pair of meshes agrees within %.3g%% (%s) — the result is mesh-DEPENDENT: refine again" % (tol_use, pairs)); return
    if prod is None: out("MESHPROD", "FAIL", "name mesh.production: the coarser mesh of the passing pair (%s here); every later run uses it and the others are retired" % names[valid[0]]); return
    if prod not in names: out("MESHPROD", "FAIL", "mesh.production %r is not a recorded level %s" % (prod, names)); return
    if names.index(prod) not in valid:
        out("MESHPROD", "FAIL", "production %r is not the coarser mesh of a passing pair (valid: %s) — %s (%s)" % (prod, [names[i] for i in valid],
            "the finest mesh has nothing finer to confirm it" if names.index(prod) == len(lv) - 1 else "a finer pair still disagrees", pairs)); return
    i = names.index(prod); c = ch[i]
    msg = "production mesh %s (%d cells): %s->%s %s < %.3g%%" % (prod, num(lv[i]["cells"]), prod, names[i + 1], fmt(c), tol_use)
    grow = [(q, names[j + 1], names[j + 2]) for j in range(i, len(ch) - 1) for q in ch[j]
            if ch[j + 1][q] > ch[j][q] > 0 and ch[j + 1][q] >= 0.5 * tol_use]
    grow0 = [(q, names[j + 1], names[j + 2]) for j in range(i, len(ch) - 1) for q in ch[j]
             if ch[j][q] == 0 and ch[j + 1][q] >= 0.5 * tol_use]
    if grow:
        out("MESHPROD", "FAIL", msg + "; but the change GROWS with refinement %s — not converging: refine further or report the result as mesh-dependent" % grow[:3]); return
    if i != valid[0]: msg += "; %s would also pass and is cheaper" % names[valid[0]]
    bq = [q for q in c if c[q] >= 0.75 * tol_use]
    if bq and not (i + 1 < len(ch) and all(ch[i + 1][q] < c[q] for q in bq)):
        out("MESHPROD", "FAIL", msg + "; BORDERLINE (>= 3/4 of the tolerance): add a finer mesh and show the change shrinking before this mesh is used"); return
    if bq: msg += "; borderline %s, confirmed shrinking by %s" % (bq, names[i + 2])
    if grow0: out("MESHPROD", "WARN", msg + "; the change rises from exactly 0%% %s — a quantized quantity (e.g. a crossing that moves by whole cells)? say so, or refine further" % grow0[:3])
    else: out("MESHPROD", "PASS", msg)

CASES = MESH.get("cases") if isinstance(MESH.get("cases"), dict) and MESH.get("cases") else None
if CASES:   # a suite: one block per case; the suite's aggregate objective is not a per-case quantity
    if len(CASES) < 2 or any(MESH.get(k) not in (None, "", []) for k in ("levels", "production", "provenance")):
        print("MESHDEPTH\tFAIL\ta suite records its meshes ONLY under mesh.cases, with two or more cases (one case: use the top-level block) — mixing the two leaves the checks ambiguous")
    _sw = str(MESH.get("spot_check_waived") or "").strip()   # one reason for every case (e.g. the challenge scores on its own meshes)
    for cid, blk in CASES.items():
        if _sw and isinstance(blk, dict) and not str(blk.get("spot_check_waived") or "").strip():
            blk = dict(blk, spot_check_waived="suite: " + _sw)
        own = _d(blk).get("tracked_quantities")
        own = [own] if isinstance(own, str) else (own if isinstance(own, list) else [])
        own = [str(q) for q in own if isinstance(q, str) and q.strip() and not is_placeholder(q)]
        req_c = own or plan_names   # the case's own names when it gives any, else the plan's
        check(blk, "[%s]" % re.sub(r"\s+", "_", str(cid)), req_c, None)
else:
    req = list(plan_names) + ([opt_q] if opt_q and opt_q not in plan_names else [])
    check(MESH, "", req, opt_q)
PY
)
  while IFS=$'\t' read -r n s dd; do [ -n "$n" ] && row "$n" "$s" "$dd"; done <<< "$out"
}

check_reconcile() { # RECONCILE the FACTS (manifest) against the CONTRACT (plan + acceptance). GENERAL + CONDITIONAL:
  # every check is N/A when the task lacks that aspect (no reference / single config / no grounded anchor). Reads
  # ONLY existing manifest fields — no case-specific schema, no assumed quantity. Catches the three failures the
  # #50/#54 runs showed: (1) the sim normalized its QoI by a DIFFERENT scale than the reference (the u_b-vs-Ubar
  # trap; quantity-general — the "scale" is a velocity for Cf, a dynamic pressure for Cp, etc.); (2) a modification
  # that had NO effect (corrected == base); (3) results left un-reconciled against the plan's grounded anchors.
  local M="$1"
  echo "### gate.sh reconcile: $M"
  [ -f "$M" ] || { echo "  RECONCILE FAIL: manifest not found: $M"; fail=$((fail+1)); return 9; }
  command -v python3 >/dev/null 2>&1 || { row RECONCILE WARN "no python3 to parse manifest — reconcile by hand"; return 0; }
  local out
  out=$(py - "$M" <<'PY'
import json, sys, re, itertools
try: m=json.load(open(sys.argv[1]))
except Exception as e: print("RECONCILE\tFAIL\tmanifest not valid JSON: %s"%e); sys.exit(0)
rows=[]
acc=m.get("acceptance",[]) or []; models=m.get("models",{}) or {}
deliv=m.get("deliverable",{}) or {}; plan=m.get("plan",{}) or {}
present={k:v for k,v in models.items() if v and (v.get("cf_csv") or v.get("case_dir") or v.get("job_id"))}

# CHECK 1 — NORMALIZATION CONSISTENCY (fires only if a reference value-normalization is declared)
ref_norm=None
for a in acc:
    rd=a.get("value_normalization") or a.get("reference_definition")
    if rd and re.search(r'0\.5|U|rho|q_|tau|u_', str(rd)): ref_norm=str(rd); break
def _scale(s):  # reference-scale token(s): Ubar/u_b/Uinf/q/rho... — quantity-general, NOT velocity-specific
    return tuple(sorted(set(x.lower().replace('bar','') for x in re.findall(r'[Uu]_?[a-zA-Z∞]+|rho|q_?\w*', str(s)))))
def _csvnorm(p):
    try:
        for l in open(p):
            if l[:1] in '#%' and 'normal' in l.lower(): return l.lower().split('normalization',1)[1].split(';')[0].strip(' =:\n')
            if l[:1] not in '#%': break
    except Exception: pass
    return None
if not ref_norm:
    rows.append(("NORM","N/A","no reference value-normalization in acceptance -> nothing to match (dimensional / exploratory / no reference)"))
else:
    for k,v in present.items():
        cn=_csvnorm(v.get("cf_csv","")) if v.get("cf_csv") else None
        if not cn: rows.append(("NORM:%s"%k,"WARN","%s: normalization not declared in its QoI-CSV header -> can't verify it matches the reference (%s)"%(k,ref_norm))); continue
        a,b=_scale(cn),_scale(ref_norm)
        if a and b and a!=b: rows.append(("NORM:%s"%k,"FAIL","%s normalized its QoI by %s but the reference uses %s -> different ruler; comparison/RMSE INVALID until they match (u_b-vs-Ubar trap)"%(k,a,b)))
        else: rows.append(("NORM:%s"%k,"PASS","%s normalization consistent with reference (%s ~ %s)"%(k,cn,ref_norm)))

# CHECK 2 — DISTINCT CONFIGS (fires only with >=2 populated configs)
qk=[q for q,mp in deliv.items() if isinstance(mp,dict)]; mks=list(present)
if len(mks)<2: rows.append(("EFFECT","N/A","single configuration -> no distinct-config comparison"))
elif not qk: rows.append(("EFFECT","WARN","no deliverable QoI maps -> cannot check configs are distinct"))
else:
    flag=False
    for x,y in itertools.combinations(mks,2):
        vx=tuple(deliv[q].get(x) for q in qk); vy=tuple(deliv[q].get(y) for q in qk)
        if all(z is not None for z in vx+vy) and vx==vy:
            rows.append(("EFFECT","FAIL","configs '%s' and '%s' IDENTICAL across all QoIs %s -> if one modifies the other, the modification had NO EFFECT (loaded/compiled but did nothing); if distinct models, an extraction is duplicated"%(x,y,qk))); flag=True
    if not flag: rows.append(("EFFECT","PASS","configurations produce distinct results (each actually changed the QoI)"))

# CHECK 3 — ANCHOR RECONCILIATION (fires only if grounded expected anchors exist)
eb=plan.get("expected_behavior",{}) or {}; anchors=eb.get("anchors",[]) or []
if eb.get("exploratory") or not anchors:
    rows.append(("ANCHOR","N/A","no grounded expected anchor (exploratory or none) -> nothing to reconcile against"))
else:
    for a in anchors:
        q=str(a.get("quantity","?")); exp=a.get("expected","")
        act=None
        for dk,dm in deliv.items():
            if isinstance(dm,dict) and (dk.lower() in q.lower() or q.lower() in dk.lower()):
                act={mk:dm.get(mk) for mk in dm if dm.get(mk) is not None}; break
        if act is None: rows.append(("ANCHOR:%s"%q,"WARN","expected '%s' (%s) but NO matching actual in deliverable -> record the actual and reconcile it"%(exp,a.get("source",""))))
        else: rows.append(("ANCHOR:%s"%q,"WARN","expected '%s' vs actual %s -> analyst/judge MUST confirm consistency or EXPLAIN the deviation (either direction: worse OR suspiciously better); not auto-passed"%(exp,act)))
for n,s,d in rows: print("%s\t%s\t%s"%(n,s,d))
PY
)
  while IFS=$'\t' read -r n s dd; do [ -n "$n" ] && row "$n" "$s" "$dd"; done <<< "$out"
}

mode="${1:-}"; shift || true
case "$mode" in
  case)          check_case "$@";;
  plancheck)     check_plancheck "$@";;
  campaigncheck) check_campaigncheck "$@";;
  litcheck)      check_litcheck "$@";;
  contractcheck) check_contractcheck "$@";;
  meshcheck)     check_meshcheck "$@";;
  freshcheck)    check_freshcheck "$@";;
  ofcheck)       check_ofcheck "$@";;
  runcheck)      check_runcheck "$@";;
  complete)      check_complete "$@";;
  qoicheck)      check_qoicheck "$@";;
  converged)     check_converged "$@";;
  residualfloor) check_residualfloor "$@";;
  stationary)    check_stationary "$@";;
  conservation)  check_conservation "$@";;
  operatingpoint) check_operatingpoint "$@";;
  refcheck)      check_refcheck "$@";;
  magnitude)     check_magnitude "$@";;
  meshindep)     check_meshindep "$@";;
  judge)         check_judge "$@";;
  deliverable)   check_deliverable "$@";;
  reconcile)     check_reconcile "$@";;
  reportcheck)   check_reportcheck "$@";;
  repaircheck)   check_repaircheck "$@";;
  yplus)         check_yplus "$@";;
  meshdepth)     check_meshdepth "$@";;
  render)        check_render "$@"; exit $?;;
  *) echo "usage: gate.sh case <case_dir> <model> | gate.sh plancheck <manifest.json> (incl. MODE-E campaign rows + study-record TOOLS/CAMPCONTRACT/MESHFID/CAMPSTOPFID/HANDOFFSEQ from tools/ contracts/ handoffs/ phases/ next to the manifest) | gate.sh campaigncheck <manifest.json> (+ CAMPDBMIN/CAMPBOUNDS/CAMPPHASES/MESHFINAL from results_db.jsonl + phases/ next to the manifest) [--running: the HEALTH rows while the campaign runs] | gate.sh litcheck <literature.json> | gate.sh contractcheck <contract.json> [baseline_request.json] (method contract checked here; a design contract is routed to tuning_lib.py contract-check, a model contract to ml_lib.py contract-check) | gate.sh meshcheck <case_dir> [min_cells] [expected,patches] [max_aspect] [--domain-volume <m3>] [--domain-area <m2>] | gate.sh freshcheck <case_dir> [min_iters] [walltime_s] [--qoi <qoi_file>] | gate.sh ofcheck <case_dir> | gate.sh runcheck <case_dir> [expected_ranks] | gate.sh complete <n> <dir>... | gate.sh qoicheck <csv> [quantity] | gate.sh converged <case_dir> [tol%] [window] [qoi_table [col]] | gate.sh residualfloor <case_dir> [floor] [window] | gate.sh stationary <case_dir> [coeff=Cd] [flat_tol=0.02] | gate.sh conservation <case_dir> [imbalance_tol%=1.0] | gate.sh operatingpoint <case_dir> [Ubar] [--re <Re> --uref <U_ref> --lref <L_ref>] | gate.sh refcheck <ref_csv> <run_Re> [fresher_than_file] | gate.sh magnitude <model_csv>... [reference_csv] | gate.sh meshindep <tol%> <coarse> <medium> [fine] | gate.sh deliverable <manifest.json> [posted_text] (+ VERDICTS/JUDGECHECKS from verdicts/) | gate.sh reportcheck <deliverable_text> <manifest.json> (TABLE: the pasted render tables vs the record, + IDENTCLAIM vs identifiability_verdict.json, REPORTCAMP vs campaign_result) | gate.sh repaircheck <case_dir> [manifest.json] | gate.sh yplus <case_dir> <wall_treatment> | gate.sh meshdepth <manifest.json> (+ the study in mesh.levels: ratio, tolerance, quantities, production mesh) | gate.sh judge <manifest.json> <committed_model_csv>... | gate.sh reconcile <manifest.json> | gate.sh render <manifest.json>"; exit 2;;
esac

echo "----"
# A gate that crashed, emitted nothing, or verified nothing must never print PASS: that is indistinguishable from a
# check that ran and held. Exit codes: 0 PASS or N/A, 1 FAIL, 2 usage, 3 INCONCLUSIVE (nothing verified).
if [ -s "$GATE_CRASHES" ]; then
  while IFS= read -r c; do row GATECRASH FAIL "an embedded check crashed ($c): its rows are missing, so this run did not check what it names. The traceback is above."; done < "$GATE_CRASHES"
fi
# THE RECORD: a gate claimed with no record on disk is the #83 "claimed but never run" pattern, so each mode the worker
# must cite leaves one, with the status printed below. `case` writes <case>/verdict.json itself and deliverable/
# reportcheck write <mode>_verdict.json beside their manifest; here a per-case mode writes <case>/verdict_<mode>.json,
# qoicheck <csv>.verdict.json, meshdepth meshdepth_verdict.json beside its manifest. `complete` reads verdict_converged.json (the file it names),
# verdict_stationary.json and verdict_residualfloor.json.
_rec=""
case "$mode" in
  converged|residualfloor|operatingpoint|stationary|conservation|freshcheck|ofcheck|runcheck|meshcheck|yplus|repaircheck)
             # the case folder the check parsed (its flags may come first), else the first argument
             _c="${GATE_CASE:-${1:-}}"; [ -d "$_c" ] && _rec="${_c%/}/verdict_$mode.json";;
  qoicheck)  [ -f "${1:-}" ] && _rec="$1.verdict.json";;
  meshdepth) [ -f "${1:-}" ] && _rec="$(dirname "$1")/meshdepth_verdict.json";;
esac
if [ -n "$_rec" ]; then
  if [ "$fail" -gt 0 ] || [ "${#ROWS[@]}" -eq 0 ]; then _st=FAIL
  elif [ "$pass" -eq 0 ] && [ "$warn" -gt 0 ]; then _st=INCONCLUSIVE
  elif [ "$pass" -eq 0 ]; then _st=N/A
  else _st=PASS; fi
  if printf '%s\0' "${ROWS[@]}" | GATE_REC_EXTRA="$GATE_REC_EXTRA" python3 -c '
import datetime, json, os, sys
mode, st, npass, nfail, nwarn, rec, gate = sys.argv[1:8]
rows = [r.split("|", 2) + [""] * 2 for r in sys.stdin.read().split("\0") if r]
doc = {"mode": mode, "status": st, "pass": int(npass), "fail": int(nfail), "warn": int(nwarn), "args": sys.argv[8:],
       "rows": [{"check": r[0], "status": r[1], "detail": r[2]} for r in rows], "gate": gate,
       "written_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
doc.update(json.loads(os.environ.get("GATE_REC_EXTRA") or "{}"))
with open(rec + ".tmp", "w") as fh: json.dump(doc, fh, indent=2)
os.replace(rec + ".tmp", rec)' "$mode" "$_st" "$pass" "$fail" "$warn" "$_rec" "$(cd "$(dirname "$0")" && pwd)/$(basename "$0")" "$@" 2>/dev/null
  then echo "record: $_rec ($_st)"
  else echo "record: NOT written ($_rec is not writable) — this run leaves no record; cite this output"; fi
fi
if [ "$fail" -gt 0 ]; then echo ">>> GATE FAIL ($fail check(s) failed, $pass passed) — this check did NOT pass. Fix each FAIL before relying on it (worker: before submit / before reporting done; analyst/judge: treat as a blocker)."; exit 1
elif [ "${#ROWS[@]}" -eq 0 ]; then echo ">>> GATE FAIL (no row emitted) — nothing was checked, so this is NOT a pass. Read the error output above and the arguments given."; exit 1
elif [ "$pass" -eq 0 ] && [ "$warn" -gt 0 ]; then echo ">>> GATE INCONCLUSIVE (0 passed, $warn WARN) — nothing was verified, so this is NOT a pass. Resolve each WARN, or record in the study why it cannot be resolved."; exit 3
elif [ "$pass" -eq 0 ]; then echo ">>> GATE N/A (every row N/A or INFO) — this check does not apply to this study; nothing failed and nothing was verified."; exit 0
else echo ">>> GATE PASS ($pass checks; $( [ "$mode" = case ] && echo 'static per-case' ) ) — this check passed."; exit 0; fi
