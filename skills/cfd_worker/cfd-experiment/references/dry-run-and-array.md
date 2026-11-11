# cfd-experiment reference: the dry-run script and the array script (Steps 3-4)

Site glue (the `#SBATCH` account, partition, constraint and queue, the environment lines and the MPI launcher)
comes from `hpc_hpc_user_info` and the ACTIVE site's row (skill `cfd-hpc-site` → `HPC_SITES.md`); each is a
placeholder here.

## The 1-step dry-run at the real rank count (Step 3)

A tiny sbatch at the SAME N as the real run: the array script's `#!/bin/bash` and `#SBATCH` header below, without
`--array` and on the active row's dry-run queue, then the lines below. At N = 1 (a mesh below the serial floor,
`cfd-efficient-parallel`) it runs the solver alone: no `decomposePar`, no `-parallel`.

```bash
<env_lines of the active site, verbatim and in order (cfd-hpc-site → HPC_SITES.md)>
cd <absolute path of the representative case dir> || exit 1   # sbatch starts in the submit dir, not the case
N=<N>                                    # the real rank count; 1 below the serial floor
# with system/controlDict endTime = startTime + deltaT and, at N > 1, system/decomposeParDict
# numberOfSubdomains = N (method scotch), N == --ntasks == the launcher's N:
[ -f system/controlDict ] || { echo "NO system/controlDict in $PWD"; exit 2; }   # else the libs check reads nothing
command -v <solver> >/dev/null      || { echo "MISSING <solver>"; exit 3; }
[ "$N" -eq 1 ] || command -v decomposePar >/dev/null || { echo "MISSING decomposePar"; exit 3; }
# the libs check first (cfd-case-setup A6.3): a quoted "lib*.so"; a path prefix for a custom wmake lib is OK
grep -nE 'libs[[:space:]]*\(' system/controlDict | grep -vE 'libs[[:space:]]*\(\s*("([A-Za-z0-9_./-]+/)?lib[A-Za-z0-9_]+\.so"\s*)+\)\s*;' \
  && { echo "LIBS CHECK FAIL — fix per cfd-case-setup A6.2 before submitting"; exit 4; } || echo "LIBS CHECK OK"
[ -f system/blockMeshDict ] && [ ! -f constant/polyMesh/points ] && blockMesh > log.blockMesh 2>&1
checkMesh 2>&1 | grep -iE "Mesh OK|FATAL"
if [ "$N" -gt 1 ]; then
  decomposePar -force > log.decomposePar 2>&1 || { echo "decomposePar FATAL"; tail -20 log.decomposePar; exit 5; }
  <the active site's launcher, {n}=$N, {solver}=<solver>> 2>&1 | tee log.dryrun | grep -iE "FOAM FATAL|MPI_Abort|nan|inf|End"
  #  ^ the active site's launcher (-n/-np N), per cfd-hpc-site; want End, no FATAL
else
  <solver> 2>&1 | tee log.dryrun | grep -iE "FOAM FATAL|nan|inf|End"    # serial: no decomposePar, no -parallel
fi
```

Want `End` and no `FOAM FATAL ERROR`, `FOAM FATAL IO ERROR`, `MPI_Abort`, `nan` or `inf`. Then restore `endTime` in
`system/controlDict` before Step 4.

## The array script (Step 4)

One array task per case, each inside its own case dir. A parallel run is reconstructed at every time it wrote:
`gate.sh operatingpoint` reads the newest reconstructed `U`, never the initial condition in `0/`.

```bash
#!/bin/bash
#SBATCH --array=0-<N-1>
#SBATCH --ntasks=<numberOfSubdomains>
#SBATCH --time=<max_time_limit>
#SBATCH <the lines hpc_hpc_user_info returned>
#SBATCH <the queue line cfd-efficient-parallel picked, where the row gives one>
#SBATCH -c <cpus_per_task of the active row>
<env_lines of the active site, verbatim and in order (cfd-hpc-site → HPC_SITES.md)>
CASE_DIRS=( <path0> <path1> ... )        # absolute paths, one per spec, index == array task id
NP=<numberOfSubdomains>                  # 1 below the serial floor (cfd-efficient-parallel)
cd "${CASE_DIRS[$SLURM_ARRAY_TASK_ID]}" || exit 1
app=$(sed -n 's/^ *application *\([A-Za-z]*\);.*/\1/p' system/controlDict)
[ -f system/blockMeshDict ] && [ ! -f constant/polyMesh/points ] && blockMesh > log.blockMesh 2>&1   # never over an acquired mesh
if [ "$NP" -gt 1 ]; then
  command -v decomposePar >/dev/null || { echo "MISSING decomposePar"; exit 3; }
  decomposePar -force > log.decomposePar 2>&1 || exit 5   # -force: a dry-run case already holds processor* dirs
  <the active site's launcher, {n}=$NP, {solver}="$app"> > log.$app 2>&1 || exit 1
  reconstructPar > log.reconstructPar 2>&1               # every time, so a rerun's stale folders are overwritten
else
  "$app" > log.$app 2>&1 || exit 1                       # serial: no decomposePar, no -parallel, no reconstructPar
fi
```
