# cfd-initial-mesh reference: the geometry-gate probes (step 6)

The commands that prove the mesh is the intended shape. SKILL.md step 6 states what each must show; the
lower-wall probe reads the lower-wall PATCH's own points, never a global maximum (that reads the roof).

```bash
# a module line among them: append 2>/dev/null (its benign notice is not an error)
<env_lines of the active site, verbatim and in order (cfd-hpc-site → HPC_SITES.md)>
# (i) quality + bounding box (topology + extents)
command -v checkMesh 2>/dev/null && checkMesh 2>&1 | tee log.checkMesh | tail -120
grep -iE "Overall number of cells|bounding box|Mesh OK|Failed|non-orthogonality|skewness" log.checkMesh
```
Assert against the step-1 criteria:
- **Bounding box** matches the intended domain (periodic hill: x-extent ≈ 9h, y-extent ≈ 3.035h,
  z = the chosen span). A box that is exactly `9.0 × 3.035 × 0.1` with a **flat** floor is the T1
  flat-box — reject it.
- **Lower wall is demonstrably NON-FLAT.** This is the load-bearing anti-T1 check, so it must probe
  the **lower-wall patch itself**, NOT a global max. The global maximum y over ALL points is the TOP
  wall (~3.035h) whether or not the hill exists, so a global max would PASS the very flat box it must
  catch. Prove the hill by measuring the y-range of the **lower-wall patch's own face points** — it
  must span ~`[0, h]` with a **non-zero crest**, not min==max==0:
```bash
# Read the actual lower-wall patch NAME + its startFace/nFaces (do NOT assume the name):
cat constant/polyMesh/boundary   # find the bottom wall patch (e.g. "bottomWall"/"hills"/"lowerWall")

# PROVEN, dependency-free probe (python3 is on the login node; no OpenFOAM tool required). It reads the
# lower-wall PATCH's own face points and reports their y-extent. VERIFIED on the para-database hill:
# domain x=[0,9], bottomWall y=[0,1.0] extent=1.0 -> "REAL geometry". A flat box gives extent ~0 -> FAIL.
python3 - constant/polyMesh bottomWall <<'PYEOF'
import sys,re
d,LW=sys.argv[1],sys.argv[2]           # LW = the bottom-wall patch name read from the boundary file
def read_list(fn):
    out=[];started=False;count=None
    for ln in open(fn):
        s=ln.strip()
        if not started:
            if s.isdigit():count=int(s)
            elif s.startswith('(') and count is not None:started=True
        elif s.startswith(')'):break
        elif s:out.append(s)
    return out
pts=[tuple(map(float,e.strip('()').split())) for e in read_list(d+'/points')]
faces=[[int(x) for x in re.search(r'\((.*)\)',e).group(1).split()] for e in read_list(d+'/faces')]
bt=open(d+'/boundary').read()
m=re.search(LW+r'\s*\{.*?nFaces\s+(\d+);.*?startFace\s+(\d+);',bt,re.S)
nf,sf=int(m.group(1)),int(m.group(2))
ys=[pts[j][1] for i in range(sf,sf+nf) for j in faces[i]]
ext=max(ys)-min(ys)
print("  %s y=[%.4f,%.4f] extent=%.4f -> %s"%(LW,min(ys),max(ys),ext,"REAL geometry" if ext>1e-3 else "FLAT -> FAIL"))
PYEOF
# (OpenFOAM-native alternative if you prefer: surfaceMeshExtract -patches "(<LW>)" -o LW.obj ; then
#  awk '$1=="v"{print $3}' LW.obj | sort -g | sed -n '1p;$p'  -> min/max y of the LOWER WALL patch.)
```
If the lower-wall patch's crest y is ~0 (flat), or its y-range does not reach ~`h`, the hill is
missing → **FAIL** (this is exactly the silent flat-box). Do not accept it. Do **not** substitute a
global max-y — that reads the roof and would wrongly pass the flat box.
