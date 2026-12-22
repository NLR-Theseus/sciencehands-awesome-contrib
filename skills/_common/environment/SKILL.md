---
name: environment
description: >
  Use this when code cannot run for an environment reason — an import fails, a package is missing, a version
  conflicts, or you are about to run on a cluster for the first time and do not know what it provides. Covers
  the probe order (which interpreter am I on, what does the site already provide, is it already importable),
  how to provision what is genuinely absent (pinned, into the study's own venv, once at stage time, never
  inside a job-array task), what to record so the run is reproducible, and when to stop and ask instead of
  improvising a substitute. The architect declares the environment contract at plan time; whoever executes
  realises it and records what actually happened, so the two can be compared. Scope is narrow on purpose:
  can the code RUN. It says nothing about whether the physics is right.
triggers: ["/environment", "ImportError", "ModuleNotFoundError", "no module named", "pip install", "module avail", "package missing", "environment conflict", "version conflict", "which python", "provision environment"]
version: 1.0.0
---
# environment — make the code able to run, and record how

**Scope: can the code RUN.** Interpreter, packages, paths, permissions. Nothing about whether a result is
correct — that is the worker's and judge's business. Success here is binary and testable: an import either
works or it does not.

## The one rule

> **Find out what is already provided before you install anything.**

On a **cluster** that means `module avail` first: clusters ship curated scientific builds, so installing
first wastes the attempt, can conflict with what the site already has, and on a restricted site is not an
option at all. Checking costs one command.

In an **agent container** there is usually no module system, so the answer is shorter — import it, and if it
is absent, install it pinned. The rule is the same; only step 2 of the probe differs.

## The two environments you will meet

| | where | provision how | lives how long |
|---|---|---|---|
| **agent container** | planning, analysis, model fitting, search | `pip`, pinned; no module system | ephemeral — it goes away, so a pin in the manifest is the only record |
| **cluster** | the solves | `module` first, then a per-study venv | shared — what you install can affect other people |

Both need the same contract (§DECLARE / §RESOLVE). They differ in the mechanism and in the blast radius: a
mistake in a container costs you a re-install; a mistake on a cluster can change someone else's run.

## On a cluster: three rules for every role

1. **Never `pip install --user`.** Use the site's modules; else, if your role may install on the cluster, a venv
   inside your own study's directory on scratch (PROVISION rule 2). A reviewer of another agent's work installs
   nothing there: modules, or its own sandbox.
2. **No compute on a login node.** A login node is for light work: an import or version probe, a listing, a gate, a
   library command that records or submits, a wait that only polls the scheduler, file transfers, and a step your
   role's skill tells you to run there (such as a probe capped at a minute). A solve, training or evaluating a
   model, a test that computes on data, and anything else long go through the scheduler as a batch job.
3. **Every job request within the cap.** Wall time, nodes and GPUs stay within the task's cap, or the plan's where it
   is tighter; a request above it breaks the cap even when the job ends early.

Before the first job on a cluster, and for a job there that failed, ended early or waits too long: skill `hpc-health`,
where installed. When the task names no queue, say in the plan you show the person which queue you will use and one
alternative, so they can correct it in the same reply.

---

## PROBE — the order is the content

Run these in order and record each answer. Skipping step 1 makes every later diagnosis unreliable.

1. **Which interpreter am I on?** `python3 -V` and its path. A site's *default* python is often years older
   than its newest module, and most current wheels will not build for it. A "version conflict" that is
   really a stale interpreter is the most common wasted repair.
2. **Is there a module system, and what does it provide?** `module -t avail python` (or `module av`). If it
   answers, prefer the site's build — zero install, no risk to other users, works even where installing is
   forbidden. If there is no module system (an agent container), skip to 3.
3. **Is it already importable?** `python3 -c "import X; print(X.__version__)"`. Record the **version**, not
   just success — too old is a different fault from absent.
4. **Only now consider installing.**

---

## PROVISION — five rules

1. **`module` before `pip`, wherever a module system exists.** In a container there is none, so pip it is —
   pinned, and recorded.
2. **On a cluster, install into a venv inside the STUDY's own directory. Never `pip install --user`.**
   `--user` writes to `$HOME`, shared by every job that account runs — one study silently changes another's
   environment and neither is reproducible. A per-study venv affects nobody and is disposable. In a container
   the environment is already private and ephemeral, so install directly — but still pin, because the record
   outlives the container. Install with the container's default `python3` (or into a venv in your workspace), never
   into the agent server's own environment, `/agent-server/.venv`: the server that runs you imports from it, and a
   package changed there can end your session. `python3 -c "import sys; print(sys.prefix)"` says which one you are
   on: `/agent-server/.venv` is the server's; the default prints another prefix (`/usr/local` in the current image).
   With the default, `pip` installs under your home folder, because your user cannot write to the system one: fine in
   a container (the `--user` rule is about clusters).
3. **(Cluster) Resolve ONCE, at stage time. Never inside a job-array task.** Even where compute nodes reach the
   network, N tasks means N downloads, a race on shared `site-packages`, and a release landing mid-campaign
   gives task 1 and task N different versions — a confound inside your own data.
4. **(Cluster) Build the venv once per study, not per generation, and use `--no-cache-dir`.** A venv is thousands of
   small files on a parallel filesystem; the file-count quota is a real campaign killer.
5. **Pin every version**, and write what was actually resolved into the manifest. "Installed the latest" is
   not a record.

**No run manifest?** A task outside a study (a question, a short script) has nowhere to declare or resolve: PROBE
and PROVISION still apply, with your own work folder in place of the study's directory and your report in place of
the manifest; DECLARE and RESOLVE do not. Write the interpreter and the version of each package you relied on in
your report.

---

## DECLARE — architect, at plan time

Write `plan.environment` in the run manifest before anything runs:

```json
{"interpreter": {"module": "<module or none>", "version": "<x.y.z>"},
 "packages": [{"package": "<name>", "version": "<pin>", "reason": "<what needs it>"}],
 "fallback_policy": "ask | self_coded_with_known_answer_test"}
```

`package` is the name you **import** (`sklearn`, not `scikit-learn`): the probe imports it, so a pip name
reads as unavailable even when installed. This is an **intent**, not a discovery. If you do not know what the site provides, say so in
`inventory.must_ask` rather than guess — a plan naming a module the site lacks sends the worker into a
repair loop it cannot win.

**An ML or tuning study** declares and resolves the block itself, under `plan.environment` in its own
`ml_manifest.json` or `opt_manifest.json`, and runs `resolve_env` on that manifest. The same block holds the
resolved site profile and the cluster jobs, as the ML and tuning agents' `hpc-site-profile` (step 4) and `hpc-run`
say (`jobs` lists `{"id", "script", "retrieved"}`). `mlcheck` and `optcheck` check none of it, nor
`environment_resolved.json`, so keep the record true yourself.

## RESOLVE — whoever executes, at run time

Probe and record in one call — do not hand-author this JSON:

```
python3 <tools>/campaign_lib.py resolve_env <the manifest's folder> <manifest.json>
```

`<tools>` is `<STUDY_ROOT>/tools` in a CFD study (`plan.environment.tools`). An ML or tuning study has no staged
`tools/`: on a cluster, upload your pack's `campaign_lib.py` (its `cfd-campaign-lib` skill directory) once to your
own scratch folder (`hpc_upload_file`) and run that copy; elsewhere, run your pack's copy.

Run it with the interpreter the work will use, where the work runs: on a cluster, through `slurm_command`
after the job script's own `module load` (`slurm_command "module load <module>; python3 <tools>/campaign_lib.py
resolve_env ..."`); in a container, there. The record measures the Python that ran it, its version and its
packages: a probe from another Python records the wrong environment, and the CFD gate's version check FAILs it.

`resolve_environment(study_root, plan.environment)` probes each package under `packages`, buckets it as
`provided_by_site` or `unavailable`, records the interpreter **actually running** (not the one asked for), and
writes `environment_resolved.json` beside the manifest, where the CFD gate (row `ENVRESOLVED`) reads it. It
deliberately **does not install**: installing is a state change with a blast radius — a cluster venv is shared,
and `--user` is shared by every job that account runs — so it stays an explicit act by whoever is accountable
for the machine, who then appends to that file's `installed`.

The record's shape:

```json
{"interpreter": {"module": "...", "version": "...", "path": "..."},
 "provided_by_site": [{"package": "scipy", "version": "...", "via": "module <name>"}],
 "installed":        [{"package": "...", "version": "...", "via": "pip", "venv": "<study>/.venv"}],
 "unavailable":      [{"package": "...", "reason": "...", "action": "asked | self_coded"}],
 "delta_reason":     "<only when what you got differs from what was planned>"}
```

**A difference between declared and resolved is not a problem — hiding it is.** Record the delta and why, in
`delta_reason`.
The CFD gate compares the two and FAILs an unexplained divergence; the ML and tuning gates do not (DECLARE).

### Choosing an implementation, declared structurally

```json
"implementation": {"method": "module",     "module": "<name>", "provides": ["<pkg> <ver>"]}
"implementation": {"method": "library",    "library": "<pkg>==<ver>", "source": "pip"}
"implementation": {"method": "self_coded", "reason": "<no library implements this method>",
                   "known_answer_test": {"path": "...", "result": "PASS, N cases"}}
```

`self_coded` needs **both** a reason and a passing known-answer test — a hand-written routine without one
is an untested result, whatever the prose says. And "no library covers this case" means *no library
implements this method*, **not** *it is not installed here*: an `ImportError` is a provisioning problem, not
a licence to write your own.

---

## When to stop and ask

> **Would a different answer change the number I report, or only how long it takes me to get it?**

* **Stop and ask:** the site cannot provide a package and no library substitute exists; the available version
  cannot produce the declared method; provisioning needs a privilege this account does not have.
* **Declare and continue:** a newer minor version than planned; an optional convenience package absent.
  Record the delta and carry on.

**Never improvise a substitute mid-campaign.** On a restricted site the right outcome is a clear *"this
site does not provide X and I cannot install it"*. That is what makes this portable: the **contract** is the
same on every site; only the resolution mechanism differs.

## Related

`cfd-hpc-site` (partitions, accounts, the OpenFOAM source — this skill owns the *interpreter and packages*,
not the queue) · the ML and tuning agents' `hpc-run` (wall limits from measured cost) · `casebook/CASEBOOK.md` (grep a
symptom you have seen before) · the tuning agent's `opt-method-select` and the ML agent's `ml-method-select` (the
use-a-tested-library rule this provisions for)
