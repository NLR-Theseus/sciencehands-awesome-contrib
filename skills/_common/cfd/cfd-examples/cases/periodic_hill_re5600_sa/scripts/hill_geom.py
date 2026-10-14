import numpy as np

def hill_mm(x):
    # x in mm, 0<=x<=252 (one period), mirrored for x>198 via x->252-x in caller
    xm = x
    if xm > 198:
        xm = 252 - xm
    x = xm
    if 0 <= x < 9:
        return 28 + 6.775070969851E-03*x**2 - 2.124527775800E-03*x**3
    elif 9 <= x < 14:
        return 25.07355893131 + 0.9754803562315*x - 1.016116352781E-01*x**2 + 1.889794677828E-03*x**3
    elif 14 <= x < 20:
        return 2.579601052357E+01 + 8.206693007457E-01*x - 9.055370274339E-02*x**2 + 1.626510569859E-03*x**3
    elif 20 <= x < 30:
        return 4.046435022819E+01 - 1.379581654948E+00*x + 1.945884504128E-02*x**2 - 2.070318932190E-04*x**3
    elif 30 <= x < 40:
        return 1.792461334664E+01 + 8.743920332081E-01*x - 5.567361123058E-02*x**2 + 6.277731764683E-04*x**3
    elif 40 <= x <= 54:
        return max(0.0, 5.639011190988E+01 - 2.010520359035E+00*x + 1.644919857549E-02*x**2 + 2.674976141766E-05*x**3)
    else:
        return 0.0

H = 28.0  # mm
Lx = 252.0  # mm = 9H
Ly = 85.0  # mm = 3.0357H

xs = np.linspace(0, Lx, 200001)
ys = np.array([hill_mm(x) for x in xs])
_trap = getattr(np, "trapezoid", None) or np.trapz  # numpy>=2 / <2
hill_avg = _trap(ys, xs) / Lx
print("hill_avg (mm) =", hill_avg, " = ", hill_avg/H, "H")
print("crest height H =", H, "mm; min height at x=54..198 ~", ys[(xs>54)&(xs<198)].min())
Abar = Ly - hill_avg   # average cross-sectional height (mm)
crest_height = Ly - H  # height at crest plane (mm)
ratio = Abar / crest_height   # u_b / Ubar_volume
print("Abar (mm) =", Abar, "crest_height (mm)=", crest_height)
print("ratio u_b/Ubar_volume =", ratio)
print("=> Ubar_volume_forcing needed for u_b=1 is", 1.0/ratio)
# sanity vs the cfd-examples note: "u_b ~= 1.39*Ubar_forcing" for alpha=1 hill (OLD/different mesh, just a sanity order-of-magnitude check)
print("1/ratio should be ~1.3-1.4 range per lab note:", 1.0/ratio)
