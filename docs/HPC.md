## Live HPC MNIST skill test

[`tests/test_hpc_mnist_cosolver.py`](../tests/test_hpc_mnist_cosolver.py) exercises a
ScienceHands **cosolver** with the contributed `computational_scientist_agent`
identity, the current `launch-hpc-job` skill, and this checkout's HPC MCP server. It runs
in a **DockerWorkspace**, in a fresh bind-mounted workspace, with a standalone
test prompt instead of GitHub issue intake. The identity overlay is copied
byte-for-byte: all declared skills (including `pytorch-lightning`), tools
(including `delegate`), and MCP settings are preserved. In particular, the
agent uses the overlay's **`hpc_docker`** command without replacing it with a
host-side command. Current skill and HPC server sources are mounted into the
container; no team installation over your checkout is needed.

Use the existing ScienceHands Python environment, including its SDK, FastMCP,
and SFAPI dependencies. Docker must be running, and
`SCIENCEHANDS_AGENT_SERVER_IMAGE` must name a compatible ScienceHands agent-server
image (not a plain OpenHands image). Source your trusted secrets file in the shell;
credentials are mounted read-only, not copied into the test workspace. Set
`LLM_MODEL` and, as appropriate for your provider, `LLM_API_KEY` and `LLM_BASE_URL`.
Host-loopback proxy URLs are mapped to `host.docker.internal` for the container.
The SFAPI key must be valid and the allocation must allow GPU jobs. No local
GPU is required: Docker runs the agent; Perlmutter runs CUDA training.

```bash
cd /path/to/sciencehands-awesome-contrib
set -a
source ../sciencehands/secrets.env
set +a

# Offline validation only; the paid live test is skipped by default.
../sciencehands/.venv/bin/python -m unittest discover \
  -s tests -p test_hpc_mnist_cosolver.py -v

# Use a tag (colon), not a repository path ending in /1.8.0.
export SCIENCEHANDS_AGENT_SERVER_IMAGE=ghcr.io/nlr-theseus/agent-server-source-theseus:1.8.0
# Explicit opt-in: launches Docker and spends LLM tokens/NERSC GPU time.
RUN_HPC_MNIST=1 ../sciencehands/.venv/bin/python -m unittest discover \
  -s tests -p test_hpc_mnist_cosolver.py -v
```

`HPC_MNIST_SECRETS` can select a different secrets file (default:
`../sciencehands/secrets.env`); source that same file before running.
The unchanged `hpc_docker` command sources `/run/secrets/secrets.env`. This is a
test-only wrapper that sources the original read-only secrets mount, maps
`SFAPI_KEY_PATH` (and optional `CORPORATE_SSL_PATH`) to their read-only container
mounts, and sets `HPC_BACKEND=sfapi`, `SFAPI_SYSTEM=perlmutter`,
`NERSC_CONSTRAINT=gpu`, and `NERSC_QOS=debug`.
It maps `NERSC_PARTITION=debug` to an empty partition, because Perlmutter debug is
a **QoS**, not a partition. Other partition values and the account are preserved.
No original secrets file or identity MCP command is modified.

The supplied [PyTorch payload](../tests/fixtures/mnist_gpu.py) trains a small CNN
on all 60,000 MNIST training images for **60-120 seconds** of real GPU training,
then evaluates all 10,000 test images. Data downloading, module startup, queue
time, and agent turns are additional. The agent requests one node, one task,
one GPU, and five minutes of Slurm walltime. Dataset download runs before
submission; the compute node needs no internet connection.

Passing requires CUDA metrics, at least two epochs, test classification error
below 5%, downloaded stdout/stderr and the unchanged payload, an agent response
reporting the exact measured error and cross-entropy loss, and an independent
Slurm accounting check for `COMPLETED`, `0:0`, debug QoS (`debug` or the site's
resolved `gpu_debug`), and one GPU node. Perlmutter debug may allocate an exclusive
four-GPU node even though the script requests only one GPU; this is accepted.
Submission alone, CPU fallback, NaN metrics, and an invented final answer fail.
The harness permits 100 agent iterations and a 30-minute conversation deadline;
on ordinary failure or timeout it attempts to cancel only jobs observed in this
test's submission responses. Independent accounting and cancellation also run
inside Docker using the same `hpc_docker` MCP configuration, before the container
is torn down. Hard process termination cannot guarantee cleanup.

Artifacts (conversation event trace, manifest, downloaded script, metrics,
stdout/stderr, accounting, final response, and verification result) persist in a unique directory
under the system temporary directory's `sciencehands-hpc-tests/`, printed at
startup. Set `HPC_MNIST_OUTPUT_DIR` to retain them elsewhere. Inspect these files
for an actual job traceback if the test fails; “output error” on a successful run
means the **test-set misclassification fraction**, also printed as a percentage.
Remote inputs/results remain in the unique `$SCRATCH/sciencehands-mnist/` run
directory for diagnosis. Treat traces as private and do not commit them.

## Running the offline tests

The tests under `tests/` need no LLM, no cluster and no Docker (the live MNIST test above runs only with
`RUN_HPC_MNIST=1`). Besides the ScienceHands environment they use seven packages it does not install: numpy, scipy,
matplotlib, pandas, scikit-learn, SALib and cma. Run them from the copy of this repository inside ScienceHands
(`third_party/sciencehands-awesome-contrib`, not a checkout beside it as for the live test above), where they also
find the engine's files; `../..` is then the ScienceHands checkout:

```bash
cd /path/to/sciencehands/third_party/sciencehands-awesome-contrib
uv run --project ../.. --locked \
  --with numpy --with scipy --with matplotlib --with pandas --with scikit-learn --with SALib --with cma \
  python -m pytest tests -q
```

`uv run --with` adds the seven packages for this one command; the ScienceHands environment and its lock file stay
as they are. Without them, the tests that run the CFD libraries fail with `ModuleNotFoundError`.

---