# cfd-convergence reference: a bounded continuation (Step 8)

One bounded extension of a healthy run that has not plateaued.

When (b) is unmet but the run is otherwise healthy (log ends `End`, no FATAL), the fix is more
integration time, not a restart:

1. Edit **only** `<case_dir>/system/controlDict` via `hpc_hpc_write_file`:
   `startFrom latestTime;` and raise `endTime` by ~1.5–2× (a bounded extension, not open-ended).
   Keep physics, schemes, and the function objects unchanged so the QoI history is continuous.
2. Re-submit **parallel on the active cluster** with the **identity invariant**
   `numberOfSubdomains == --ntasks ==` the launcher's `-n`/`-np` N and the active site's recipe (the
   same environment lines `cfd-code-modify` uses, verbatim):

   > **⚠️ Site-specific glue** (the `#SBATCH` account/partition/constraint/qos, the environment lines and
   > the MPI launcher) comes from `hpc_hpc_user_info` and the **ACTIVE** site's row (skill `cfd-hpc-site`
   > → `HPC_SITES.md`); the script below leaves each as a placeholder.

   ```bash
   #SBATCH <the lines hpc_hpc_user_info returned>
   #SBATCH <the queue line and -c <cpus_per_task> the first run used (cfd-efficient-parallel)>
   <env_lines of the active site, verbatim and in order (cfd-hpc-site → HPC_SITES.md)>
   command -v <solver> >/dev/null || { echo "MISSING <solver>"; exit 3; }
   # continuation: mesh already decomposed; do NOT re-decompose over existing processor dirs
   <the active site's launcher, {n}=<N>, {solver}=<solver>> 2>&1 | tee -a log.<solver>
   reconstructPar -latestTime 2>&1 | tee log.reconstructPar
   ```
   Size `N` to the mesh at ~10k cells/rank (per cfd-efficient-parallel), with a **serial floor**: a mesh with fewer cells
   than ~one rank's worth (below ~20k cells) runs **serial** — `N = 1`, do NOT `decomposePar`. Do
   NOT over-allocate (T1 asked 256 cores / 8 ranks for a ~16k-cell mesh; at ~10k cells/rank (per cfd-efficient-parallel) a
   16k-cell mesh is below the serial floor ⇒ run it serial, not 8 ranks and certainly not 256
   cores).
3. Capture the new **`job_id`**; re-run Steps 4–7 when it finishes. Only submit the continuation
   yourself if the delegation asked you to "continue the run"; otherwise **recommend** it and return
   the job to the cosolver. Never open an unbounded resubmit loop — one bounded extension per call.
