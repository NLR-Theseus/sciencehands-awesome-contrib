import sys

HILL_CODE = r"""
        const scalar xMin = 0;
        const scalar xMax = 9.0;
        const label nPoints = 2000;
        const scalar dx = (xMax - xMin)/scalar(nPoints - 1);

        os  << "(" << nl << "spline 0 1" << nl;
        pointField profile(nPoints, Zero);

        for (label i = 0; i < nPoints; ++i)
        {
            scalar xh = xMin + i*dx;           // x in H units, 0..9
            profile[i].x() = xh;
            scalar x = 28.0*xh;                // convert to mm (original published param, H=28mm)
            if (x > 198) x = 252 - x;

            scalar ymm = 0;
            if (x >= 0 && x < 9)
            {
                ymm =
                    28
                  + 6.775070969851E-03*x*x
                  - 2.124527775800E-03*x*x*x;
            }
            else if (x >= 9 && x < 14)
            {
                ymm =
                    25.07355893131
                  + 0.9754803562315*x
                  - 1.016116352781E-01*x*x
                  + 1.889794677828E-03*x*x*x;
            }
            else if (x >= 14 && x < 20)
            {
                ymm =
                    2.579601052357E+01
                  + 8.206693007457E-01*x
                  - 9.055370274339E-02*x*x
                  + 1.626510569859E-03*x*x*x;
            }
            else if (x >= 20 && x < 30)
            {
                ymm =
                    4.046435022819E+01
                  - 1.379581654948E+00*x
                  + 1.945884504128E-02*x*x
                  - 2.070318932190E-04*x*x*x;
            }
            else if (x >= 30 && x < 40)
            {
                ymm =
                    1.792461334664E+01
                  + 8.743920332081E-01*x
                  - 5.567361123058E-02*x*x
                  + 6.277731764683E-04*x*x*x;
            }
            else if (x >= 40 && x <= 54)
            {
                ymm = max
                (
                    0,
                    5.639011190988E+01
                  - 2.010520359035E+00*x
                  + 1.644919857549E-02*x*x
                  + 2.674976141766E-05*x*x*x
                );
            }
            // crest-height offset HOFFSETH added so y runs from (Ly-H)=HOFFSETH..Ly? no:
            // ymm is already in [0,28] (0 at trough, 28 at crest); convert back to H units:
            profile[i].y() = ymm/28.0;         // H units, 0 (trough) .. 1 (crest)
            profile[i].z() = 0;
        }
        os << profile << nl;

        os << "spline 4 5" << nl;
        profile.replace(2, DEPTH);
        os << profile << nl;

        os  << ");" << nl;
"""

def gen(resolution_name, nx1, nx2, ny_half, yratio, Lx=9.0, Ly=85.0/28.0, depth=1.0):
    nx = nx1 + nx2
    ny = 2*ny_half
    xfrac1 = nx1/float(nx)
    xfrac2 = nx2/float(nx)
    lfrac1 = 6.0/Lx
    lfrac2 = (Lx-6.0)/Lx
    yfrac = 0.5
    yratio_inv = 1.0/yratio
    code = HILL_CODE.replace("DEPTH", f"{depth}")
    txt = f"""/*--------------------------------*- C++ -*----------------------------------*\\
| =========                 |                                                 |
| \\\\      /  F ield         | OpenFOAM-10 : periodic hill, {resolution_name} mesh         |
|  \\\\    /   O peration     | periodic_hill_re5600_sa validated template     |
|   \\\\  /    A nd           | Hill contour: Mellen/Froehlich/Rodi(2000) /    |
|    \\\\/     M anipulation  | Breuer et al.(2009) piecewise polynomial       |
\\*---------------------------------------------------------------------------*/
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      blockMeshDict;
}}
// Nondimensional: length unit = H (hill height) = 1.
// Lx = 9H, Ly(channel top) = 3.035714H (=85/28), hill crest at y=1H, trough at y=0.
// Geometry source (fetched+cross-checked, NOT invented from memory):
//   https://github.com/Chethankumardk/periodic-hill-cfd-openfoam case/system/blockMeshDict
//   (implements the standard ERCOFTAC/Mellen-Froehlich-Rodi(2000)/Breuer-et-al(2009)
//    periodic-hill piecewise-polynomial hill contour, H=28mm, Lx=252mm=9H, Ly=85mm=3.0357H)

scale   1;

vertices
(
    (0   1               0)      // 0
    (9   1               0)      // 1
    (9   {Ly:.10f}  0)      // 2
    (0   {Ly:.10f}  0)      // 3

    (0   1               {depth})  // 4
    (9   1               {depth})  // 5
    (9   {Ly:.10f}  {depth})  // 6
    (0   {Ly:.10f}  {depth})  // 7
);

blocks
(
    hex (0 1 2 3 4 5 6 7) ({nx} {ny} 1)
    simpleGrading
    (
        (({xfrac1:.6f} {lfrac1:.6f} 1)({xfrac2:.6f} {lfrac2:.6f} 1))
        (({yfrac} {yfrac} {yratio:.4f})({yfrac} {yfrac} {yratio_inv:.8f}))
        1
    )
);

edges #codeStream
{{
    codeInclude
    #{{
        #include "pointField.H"
        #include "mathematicalConstants.H"
    #}};

    code
    #{{
{code}
    #}};
}};

boundary
(
    inlet
    {{
        type            cyclic;
        neighbourPatch  outlet;
        faces
        (
            (0 4 7 3)
        );
    }}
    outlet
    {{
        type            cyclic;
        neighbourPatch  inlet;
        faces
        (
            (1 2 6 5)
        );
    }}
    upperWall
    {{
        type            wall;
        faces
        (
            (3 7 6 2)
        );
    }}
    lowerWall
    {{
        type            wall;
        faces
        (
            (1 5 4 0)
        );
    }}
    front
    {{
        type            empty;
        faces
        (
            (0 3 2 1)
        );
    }}
    back
    {{
        type            empty;
        faces
        (
            (4 5 6 7)
        );
    }}
);

// ************************************************************************* //
"""
    return txt

if __name__ == "__main__":
    # Regenerates the two validated resolutions. Output dir defaults to ../system
    # (next to this script) so the files land where instantiate.py expects them.
    # Resolutions are the validated ones (job 21023317 fine, 21023449 coarse):
    #   fine   : nx=200 (140+60), ny=100 (50+50), y-ratio 108.484 -> 20000 cells
    #   coarse : nx=140 (98+42),  ny=70  (35+35), y-ratio 165.385 ->  9800 cells
    # y-ratios were solved for a first-cell height of 1.287e-3 H (y+ ~ 1) over
    # each half-height (source case scripts/grading_solve.py, scipy brentq).
    import os
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "system")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "blockMeshDict.fine"), "w") as f:
        f.write(gen("fine(200x100)", 140, 60, 50, 108.484))
    with open(os.path.join(out, "blockMeshDict.coarse"), "w") as f:
        f.write(gen("coarse(140x70)", 98, 42, 35, 165.385))
    print("wrote blockMeshDict.fine + blockMeshDict.coarse to", os.path.abspath(out))
