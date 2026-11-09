# Perlmutter — NERSC Supercomputer

Perlmutter is NERSC's GPU-accelerated Cray EX system at Lawrence Berkeley National Laboratory. It uses **Slurm** as its workload manager.

## System Overview

| Component | Specification |
|-----------|--------------|
| CPU nodes | 3,072 × 2× AMD EPYC 7763 "Milan" (128 cores/node, 512 GB RAM) |
| GPU nodes | 1,792 × 1× AMD Milan + 4× NVIDIA A100 40 GB (256 GB RAM) |
| Network | HPE Slingshot-11, 3-hop dragonfly |
| Scratch | 44 PB Lustre (all-flash, >6 TB/s) |

## Critical Requirements

> **Every Perlmutter job MUST include `-A <account>` and `-C cpu` or `-C gpu`.**
> Jobs without these will fail or target the wrong node type.

```bash
#SBATCH -A myproject       # your NERSC project name (required)
#SBATCH -C gpu             # or -C cpu (required)
```

## Partitions and QOS

| QOS | Max walltime | Max nodes | SU cost | Notes |
|-----|-------------|-----------|---------|-------|
| `debug` | 30 min | 8 (GPU), 8 (CPU) | 1× | Fast start; use for testing |
| `regular` | 12 hr | 256 (GPU), 512 (CPU) | 1× | Standard production |
| `premium` | 24 hr | same as regular | 2× | Higher priority |
| `preempt` | 48 hr | larger | 0.25× (GPU) / 0.5× (CPU) | Discounted; may be preempted |
| `shared` | 12 hr | — | fractional | Partial node, billed per resource |

**Big job discount:** jobs using ≥128 GPU nodes or ≥256 CPU nodes are charged at 50% SU rate.

Specify with `--qos=<name>`, e.g. `#SBATCH --qos=debug`.

## Common Gotchas

- Forget `-C cpu`/`-C gpu` → job may queue indefinitely or hit wrong partition
- Write to `$HOME` instead of `$SCRATCH` → quota exceeded, job fails
- `$SCRATCH` files older than 8 weeks → silently deleted
- Not setting `SLURM_CPU_BIND=cores` on GPU nodes → suboptimal CPU affinity
- Using wrong account name → charges wrong allocation or job rejected

## Additional Resources

- Annotated job script examples: [references/job-scripts.md](references/job-scripts.md)
- Storage details, Lustre striping, HPSS archiving: [references/storage.md](references/storage.md)
- Allocation system, iris, ERCAP, sacct: [references/allocations.md](references/allocations.md)
- NERSC docs: https://docs.nersc.gov/