# cfd-reference-data reference: deriving a wall quantity, and sampling a direct one

Open this only when the trusted source ships mean fields but not the wall quantity (SKILL.md B2), or to sample
a profile, stress or TKE from a DNS mean field (B2b).

### B2 — derive a wall quantity from a raw DNS/LES MEAN FIELD (general method + one tested example)

**FIRST: derivation is the EXCEPTION, not the rule.** Most canonical cases ship the wall quantity
**directly** — NASA-TMR (flat plate, 2D bump, NASA hump, NACA 0012/4412, backward-facing step) tabulates
`Cf`/`Cp` alongside the grids; closure-challenge ships ready wall-shear files (CBFS, duct, hump);
experiments report `Cf`/`Cp` tables. If a direct table exists (SKILL.md B1), USE IT — do NOT derive. You derive
ONLY when the trusted source ships raw fields but not the wall quantity (the **para-database's periodic-hill
mean fields**, used for the parameterized hills or when the KKW wall file cannot be fetched, are the notable case).

**The general method (geometry-agnostic — works for ANY wall: BFS floor/step, airfoil surface, hump,
hill, channel):** `Cf = 2·ν·(dU_t/dn)|wall / Ubar²`, i.e. the **wall-NORMAL** velocity gradient projected
on the **local wall tangent** — never a global-axis `dU/dy` (that collapses to ~0 wherever the wall is
inclined: the 26%-zeros bug). Three case-specific pieces you MUST adapt per geometry/dataset,
always by INSPECTING the file first (columns, grid type, where the wall is) — never assume a layout:
1. **Parse** the field (structured/unstructured, Cartesian/body-fitted, .dat/.vtr/plot3d).
2. **Locate the wall** (periodic hill: masked→fluid transition; BFS: the step face + floor; airfoil: the
   body surface; hump: the bump) and its near-wall fluid points.
3. **Local tangent/normal** from the wall geometry, then project `U_t` and fit `dU_t/dn`.

**The tested WORKED EXAMPLE below is for the para-database periodic-hill format** (structured Cartesian
`x y U V <uv> <uu>`, hill masked = 0), validated against the real Re=5600 mean field (full near-wall
coverage, 0 exact-zeros, a robust `Cf=0` reattachment crossing, passes `gate.sh qoicheck`). The concrete
validated fixture numbers (points, reattachment, |Cf|max) live in ONE place —
`cfd-examples/references/periodic_hill.md` — re-verify them at run time; never grade a run against them.
⚠️ The derived **Cf MAGNITUDE is stencil-sensitive and may be UNDER-RESOLVED** — a coarse near-wall
gradient under-estimates it (in one case the derived DNS Cf came out ~4× too weak): TRUST the
crossing/reattachment, but treat the derived MAGNITUDE as provisional and test its sensitivity to the
near-wall point count. For a DIFFERENT case,
keep the wall-normal PRINCIPLE and the `gate.sh qoicheck` finish, but rewrite steps 1–3 for that
dataset. Fetch the field first (`curl` the source's raw file), run on the login node; adapt `Re`/`Ubar`
(`Ubar` here is the dataset's own normalizing bulk velocity, never the run's `meanVelocityForce` `Ubar`; SKILL.md B1
rescales the result to the run's `U_ref`):

```python
#!/usr/bin/env python3   # derive_cf_dns.py  <mean_field.dat> <out.csv> <Re> <Ubar>
import sys, numpy as np
src=sys.argv[1]; out=sys.argv[2]; Re=float(sys.argv[3]); Ubar=float(sys.argv[4]); h=1.0; nu=Ubar*h/Re
d=np.loadtxt(src)
y0=d[0,1]; nx=int(np.argmax(d[:,1]!=y0)) or int(np.sqrt(len(d))); ny=len(d)//nx   # x is the fast index
D=d[:nx*ny].reshape(ny,nx,d.shape[1]); x=D[0,:,0]; y=D[:,0,1]; U=D[:,:,2]; V=D[:,:,3]
fluid=(np.abs(U)>1e-9)|(np.abs(V)>1e-9)             # masked hill + no-slip wall are exactly 0
iw=np.argmax(fluid,axis=0)
ywall=np.array([y[iw[j]-1] if iw[j]>0 else y[0] for j in range(nx)])
dydx=np.gradient(ywall,x); cos=1/np.sqrt(1+dydx**2); sin=dydx*cos      # downstream(+x) tangent (cos,sin)
NP=4; cf=np.full(nx,np.nan)
for j in range(nx):
    i0=iw[j]
    if i0<1 or i0+NP>=ny: continue
    n =(y[i0:i0+NP]-ywall[j])*cos[j]                # wall-NORMAL distance (NOT vertical dy)
    Ut=U[i0:i0+NP,j]*cos[j]+V[i0:i0+NP,j]*sin[j]    # wall-TANGENTIAL velocity
    g =np.sum(n*Ut)/np.sum(n*n)                     # dU_t/dn via fit through origin
    cf[j]=2*nu*g/Ubar**2                            # Cf = 2*nu*(dU_t/dn)/Ubar^2  (kinematic)
m=~np.isnan(cf); xs,cs=x[m],cf[m]; o=np.argsort(xs)
np.savetxt(out,np.c_[xs[o],cs[o]],delimiter=",",comments="# ",
  header="Cf lower wall - DNS Re=%g derived from mean field (para-database)\n"
         "Convention: Cf=2*nu*(dU_t/dn)/Ubar^2, WALL-NORMAL gradient on local tangent, kinematic, Ubar=%g nu=%.4e\n"
         "x_over_h,Cf"%(Re,Ubar,nu))
print("wrote %s: %d pts, |Cf|max=%.3e, %d exact-zeros"%(out,m.sum(),np.max(np.abs(cs)),int((cs==0).sum())))
```
**Why it works (and the naive version doesn't):** it finds the wall per x from the masked→fluid
transition, builds the **local wall tangent** from `dy_wall/dx`, projects velocity onto it (`U_t`), and
takes the gradient along the **wall-normal** distance — so it stays correct on the ~58° hill faces where
a vertical FD collapses. **After running it, `gate.sh qoicheck <out.csv> cf`** — a degenerate result
(the old bug) FAILs and you must fix the derivation, never ship it. Adapt the grid detection / column
order for a different dataset by inspecting the file first (list columns/shape) — do NOT assume this
exact layout for a non-para-database source. This is a derivation from real fetched data (cite the file
+ formula); eyeballing a plotted curve is still forbidden.

### B2b — sample a DIRECT field quantity from the DNS mean field (mean-U, Reynolds stresses, TKE — the ROBUST path)
For everything the DNS **ships directly** (registry rows: mean-velocity profile, Reynolds stresses, TKE)
there is **no wall-normal-gradient fragility** — you just read the field at the requested locations. This
is why these validations are more trustworthy than a derived Cf; **prefer them when the task allows.**
- **Mean-velocity profile ⟨U⟩:** at each requested x-station, sample the DNS mean-U field along a
  wall-normal (or vertical) line → `(y/h, U/Ubar)`. Normalize by the same `U_ref` as the run (SKILL.md B1); state `y/h` vs `y+`.
- **Reynolds stresses ⟨u'u'⟩,⟨u'v'⟩,⟨v'v'⟩,⟨w'w'⟩:** read the shipped stress components at the stations →
  `(y/h, <u'v'>/Ubar²)` etc. **Do NOT flip the sign** — `⟨u'v'⟩<0` in a boundary layer is correct physics
  (it is the archetype the qoicheck's exact-zero rule must NOT over-flag). Normalize by the SAME `Ubar²`
  (or `u_τ²`, state which) as the model side.
- **TKE k:** if not shipped, compute `k = ½(⟨u'u'⟩+⟨v'v'⟩+⟨w'w'⟩)` from the shipped stresses; normalize as
  above. A **negative** k is unphysical → the field or the derivation is wrong (report, never clamp).
- **Provenance:** record the source field file + the exact stations + the normalization. This is a *direct
  read of real fetched data* — the most defensible reference kind.
