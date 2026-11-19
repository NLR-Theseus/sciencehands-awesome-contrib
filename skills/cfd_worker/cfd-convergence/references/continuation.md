# cfd-convergence reference: a bounded continuation (Step 8)

One bounded extension of a healthy run that has not plateaued.

When (b) is unmet but the run is otherwise healthy (the log's latest run ends `End` with no FATAL: `runcheck`
RUNLATEST; a log appended to keeps an earlier crashed run's FATAL), the fix is more integration time, not a restart:

1. Edit **only** `<case_dir>/system/controlDict` via `hpc_hpc_write_file`:
   `startFrom latestTime;` and raise `endTime` by ~1.5–2× (a bounded extension, not open-ended).
   Keep physics, schemes, and the function objects unchanged so the QoI history is continuous.
   `latestTime` is the newest time folder (of `processor0` in parallel), and it must hold every field. A field
   function object without `objects ();` (the `cfd-case-setup` A6.1 block has it) writes folders holding only its
   own field; when the first run's `endTime` was not on a write step, the continuation FATALs: `cannot find file
   ".../p"`. Check with `ls` that the newest folder holds `U` and `p` before you submit. Put the new `endTime` on a
   write step (a multiple of `writeInterval`), so its last iterations are written.
2. Re-submit **on the active cluster at the first run's rank count** with the **identity invariant**
   `numberOfSubdomains == --ntasks ==` the launcher's `-n`/`-np` N and the active site's recipe (the
   same environment lines `cfd-code-modify` uses, verbatim):

   > **⚠️ Site-specific glue** (the `#SBATCH` account/partition/constraint/qos, the environment lines and
   > the MPI launcher) comes from `hpc_hpc_user_info` and the **ACTIVE** site's row (skill `cfd-hpc-site`
   > → `HPC_SITES.md`); the script below leaves each as a placeholder.

   ```bash
   #!/bin/bash
   #SBATCH <the lines hpc_hpc_user_info returned>
   #SBATCH <the queue line and -c <cpus_per_task> the first run used (cfd-efficient-parallel)>
   #SBATCH --ntasks=<N>
   <env_lines of the active site, verbatim and in order (cfd-hpc-site → HPC_SITES.md)>
   set -o pipefail                     # the solver's exit status survives the tee, so a FATAL fails the job
   cd <absolute path of the case dir> || exit 1   # sbatch starts in the submit dir, not the case
   N=<N>                               # the first run's rank count, as in --ntasks; 1 below the serial floor
   command -v <solver> >/dev/null || { echo "MISSING <solver>"; exit 3; }
   if [ "$N" -gt 1 ]; then
     # continuation: mesh already decomposed; do NOT re-decompose over existing processor dirs
     <the active site's launcher, {n}=$N, {solver}=<solver>> 2>&1 | tee -a log.<solver> || exit 1
     reconstructPar -newTimes > log.reconstructPar 2>&1   # the times this run added
   else
     <solver> 2>&1 | tee -a log.<solver> || exit 1           # serial: no -parallel, nothing to reconstruct
   fi
   ```
   `tee -a` appends to the first run's log, which `residualfloor` reads whole: a fresh log starts at a low residual
   and never shows the 100× fall. So `runcheck` RUNFINAL finds the first run's `End`; its RUNLATEST row checks that
   the run appended last ended too.

   Size `N` to the mesh at ~10k cells/rank (per cfd-efficient-parallel), with a **serial floor**: a mesh with fewer cells
   than ~one rank's worth (below ~20k cells) runs **serial** — `N = 1`, the script's serial line, no `decomposePar`. Do
   NOT over-allocate (T1 asked 256 cores / 8 ranks for a ~16k-cell mesh; at ~10k cells/rank (per cfd-efficient-parallel) a
   16k-cell mesh is below the serial floor ⇒ run it serial, not 8 ranks and certainly not 256
   cores).
3. Capture the new **`job_id`**; re-run Steps 4–7 when it finishes. Only submit the continuation
   yourself if the delegation asked you to "continue the run"; otherwise **recommend** it and return
   the job to the cosolver. Never open an unbounded resubmit loop — one bounded extension per call.
