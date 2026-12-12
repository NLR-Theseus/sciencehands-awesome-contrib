# Common cluster problems — the full table

The core of skill `hpc-health` keeps the ten most frequent rows; this is the full list. Each row gives the usual
causes, one cheap check and the usual action. The causes are common on Slurm clusters, not certain on yours: check the
site's own details in its row of the site table, and record what you find. Site names below are examples only.

## Before and at submission

| Stage | Symptom | Common causes | Cheap check | Action |
|---|---|---|---|---|
| Access | an authentication error (401), "not reachable" | an expired key or token (the site's row says how long one lasts), MFA | the tool's error text | stop; a person renews it |
| Submit | "invalid account / qos / partition", a per-user limit, "time limit" | a wrong account or queue, the job limit reached, wall time above the queue's maximum | the `sbatch` message; `sacctmgr show qos <queue>` | fix it from the site row or the task; wait for a slot; never guess an account |
| Submit | the submit call timed out or failed unclearly | the job may exist anyway | `squeue -u $USER` before submitting again | avoid duplicate jobs |
| Pending | a long wait (Priority, Resources, QOSMaxJobsPerUserLimit, ReqNodeNotAvail, a reservation, the allocation used up) | a full queue, limits, maintenance, budget | the `squeue` reason; `sinfo`; `scontrol show res` | estimate the wait; ask once if it threatens the deadline; a costlier queue is the person's choice |
| Budget | charges higher than expected | whole-node billing, a premium factor, the wrong default project | the charge of the first job (`sacct` billing fields, the site's portal) | correct the request; ask if the budget is at risk |

## A job that dies

| Stage | Symptom | Common causes | Cheap check | Action |
|---|---|---|---|---|
| Within seconds | exit 1 before any output of the program | a vendor setup script under strict shell mode, environment or modules not loaded, a wrong path or permission, Windows line endings, a missing input, a check of your own rejecting a valid run | the last lines of `.out` and `.err`; run the setup part on the login node | fix the one element; build on the proven recipe |
| Within seconds | "cannot find file", `cd` fails, or no `.out` where expected | the job started in another folder than the script assumes: where a job starts differs by site and by how it is submitted (some routes start it in home) | `scontrol show job <id>` (WorkDir, StdOut) | `cd` to an absolute path in the script; note the start folder for the site's row |
| Any | an exit code or signal with no message | 127 command not found, 126 not executable, 137 killed (often memory), 139 segmentation fault, 143 terminated (time limit or cancel); Slurm shows `code:signal` | `sacct -j <id> -o State,ExitCode` | read it as a hint to the cause, then read the logs |
| Build and link | "cannot open shared object", an undefined symbol | a module version mismatch, a stripped environment, GPU libraries in a CPU job, a system upgrade | `ldd <binary>`; a link-only build on the login node | build against the current modules |
| Build | "illegal instruction" | built for a different CPU (for example `-march=native` on a login node whose CPU differs from the compute nodes') | the CPU type of the login and the compute nodes | build for the compute nodes |
| Later | `TIMEOUT` | the wall time too short, slow I/O, a hung MPI job | elapsed time against the limit; the time of the last log line | checkpoint and restart; raise the limit within the cap |
| Later | `OUT_OF_MEMORY` | too few nodes or ranks, the memory share of a shared queue | `MaxRSS` (sampled; steps under about 30 s may show 0); the OOM line in `.err` | more nodes or memory, within the cap |
| Later | `NODE_FAIL`, `PREEMPTED`, requeued | hardware, a preemptible queue | the `sacct` state and reason | requeue once; report it if it repeats |
| Launch | MPI initialisation errors, the wrong rank count | the wrong launcher, ranks not matching the decomposition, binding | the first lines of `.err` | use the site row's launcher |
| GPU | CUDA errors, no device found | a driver and toolkit mismatch, GPUs not requested, the wrong constraint | `nvidia-smi` inside the job | follow the site row |

## A job that runs but does not do what it should

| Stage | Symptom | Common causes | Cheap check | Action |
|---|---|---|---|---|
| Running | no progress | hung MPI, waiting for input, a lock, a deadlock | the time of the last log line against now | cancel your own job; report the cause |
| Running | much slower than planned | wrong binding or hyperthreads, I/O on the home file system, too many ranks for the problem, oversubscription | compare with the measured cost of one unit | fix the layout before scaling up |
| Outputs | `COMPLETED` but results missing or partial | written elsewhere, the wrong working directory, unflushed output, a partial run | count the expected outputs | check completeness, never the job state alone (one job ended `COMPLETED` after 5 of its 384 runs) |
| Arrays and chains | one task failed inside an array; dependent jobs pending forever | per-task failures, the array size limit, `DependencyNeverSatisfied` | per-task `sacct`; the `squeue` reason | rerun only the failed tasks; cancel the dead chain |
| Environment | works on the login node, fails in the job | login shell vs batch shell, the `--export` setting, a conda base environment activated automatically, modules not purged | print `env` and `module list` inside the job | load the environment explicitly in the script |

## Around the job

| Stage | Symptom | Common causes | Cheap check | Action |
|---|---|---|---|---|
| Accounting | your own parsers fail on `sacct` or `scontrol` output | units (`mem=4G`), spaces or empty fields, local time instead of UTC, array IDs, records that lag | run the parser on a real finished job first | fix the parser, not the job |
| Files | disk quota exceeded, too many files, files gone | quota or file-count limits (many small files), a scratch purge | the site's quota command | clean up or collate; ask for more quota |
| Files | a results database locked or corrupted | SQLite or other file locks on a parallel file system, several writers | where the database lives; how many writers it has | one writer, or a supported location |
| Network | downloads or `pip` fail inside a job | compute nodes without internet | try on the login node | fetch on the login node first |
| Login node | a process killed | heavy work on a login node | none | use a batch job; probes of a minute at most |
| Scheduler | "socket timed out", an API rate limit, the controller down | an outage or overload | the site's status page; one retry later | back off; tell the person if it lasts |
| Restarts | duplicate or orphaned jobs after an agent restart | the agent lost track of the jobs it submitted | `squeue -u $USER` and the job records | reconcile before submitting again |
| Secrets | a key or a token in a script or a log | an echoed environment, debug prints | search your own scripts and logs | never print credentials; tell the person if one leaked |
