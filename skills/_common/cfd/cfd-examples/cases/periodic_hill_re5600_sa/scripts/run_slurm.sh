#!/bin/bash
#SBATCH --account=@@ACCOUNT@@
#SBATCH --partition=@@PARTITION@@
#SBATCH -N 1
#SBATCH --ntasks=@@NTASKS@@
#SBATCH -t 04:00:00
#SBATCH -J pehill_re5600_sa
#SBATCH -o @@CASE@@/slurm_%j.out
#SBATCH -e @@CASE@@/slurm_%j.err
#
# periodic_hill_re5600_sa -- Slurm run script, generalized from the validated
# Anvil scripts (sciencehands-cfd-demo cases/pehill_issue208_sa_calib/scripts/
# baseline_run.sh + coarse_run.sh; jobs 21023317 fine / 21023449 coarse,
# 4 ranks each, 142 s / 72 s wall). Placeholders are filled by instantiate.py,
# which also keeps @@NTASKS@@ equal to system/decomposeParDict numberOfSubdomains.
#
# OpenFOAM-10 environment: the validated jobs sourced
# /home/x-rpathak/OpenFOAM-10/etc/bashrc on Anvil. On another site either export
# FOAM_BASHRC at submission (sbatch --export=ALL,FOAM_BASHRC=/path/etc/bashrc)
# or edit the default below. Never assume a cluster: resolve account/partition
# from the ACTIVE site (hpc_hpc_user_info).
source "${FOAM_BASHRC:-$HOME/OpenFOAM-10/etc/bashrc}"

set -u
cd "@@CASE@@"

# The validated jobs were submitted with constant/polyMesh already built
# (blockMesh + checkMesh run beforehand; blockMeshDict uses #codeStream, which
# wmake-compiles the hill-contour snippet on first use). Build here only if the
# mesh is missing so a re-run does not silently rebuild it.
if [ ! -f constant/polyMesh/points ]; then
    blockMesh > log.blockMesh 2>&1 || { echo "blockMesh FAILED (see log.blockMesh)"; exit 1; }
    checkMesh > log.checkMesh 2>&1
fi

decomposePar -force > log.decomposePar 2>&1

mpirun -np @@NTASKS@@ simpleFoam -parallel > log.simpleFoam 2>&1

reconstructPar -latestTime > log.reconstructPar 2>&1

echo "RUN_DONE"
