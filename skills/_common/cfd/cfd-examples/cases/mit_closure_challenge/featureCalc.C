// Provenance: /anvil/scratch/x-rpathak/closure_challenge/feature_sanity/featureCalc.C, September 2026 (issue
// sciencehands_cfd_runs#120). Prints per-feature statistics of the eight bounded features x0..x7 for the latest time of a case.
// Build: wmake in this directory with the Make/ files (EXE -> $FOAM_USER_APPBIN/featureCalc).
#include "fvCFD.H"
#include "symmTensor.H"
#include "wallDist.H"

int main(int argc, char *argv[])
{
    #include "setRootCase.H"
    #include "createTime.H"
    #include "createMesh.H"

    // Read latest time or specified time
    instantList timeDirs = timeSelector::select0(runTime, args);
    runTime.setTime(timeDirs.last(), timeDirs.size() - 1);
    Info<< "Analyzing time = " << runTime.timeName() << endl;

    volVectorField U
    (
        IOobject("U", runTime.timeName(), mesh, IOobject::MUST_READ, IOobject::NO_WRITE),
        mesh
    );

    volScalarField k
    (
        IOobject("k", runTime.timeName(), mesh, IOobject::MUST_READ, IOobject::NO_WRITE),
        mesh
    );

    volScalarField omega
    (
        IOobject("omega", runTime.timeName(), mesh, IOobject::MUST_READ, IOobject::NO_WRITE),
        mesh
    );

    volScalarField nut
    (
        IOobject("nut", runTime.timeName(), mesh, IOobject::MUST_READ, IOobject::NO_WRITE),
        mesh
    );

    // Look for viscosity nu
    dimensionedScalar nu("nu", dimViscosity, 1e-5);
    if (mesh.foundObject<IOdictionary>("physicalProperties"))
    {
        const dictionary& dict = mesh.lookupObject<IOdictionary>("physicalProperties");
        nu.read(dict);
    }
    else if (mesh.foundObject<IOdictionary>("transportProperties"))
    {
        const dictionary& dict = mesh.lookupObject<IOdictionary>("transportProperties");
        nu.read(dict);
    }
    else
    {
        // Try reading constant/transportProperties directly
        IOdictionary tp
        (
            IOobject("transportProperties", runTime.constant(), mesh, IOobject::MUST_READ_IF_MODIFIED, IOobject::NO_WRITE)
        );
        nu.read(tp);
    }
    Info<< "Using nu = " << nu.value() << endl;

    const wallDist& wd = wallDist::New(mesh);
    const volScalarField& d = wd.y();
    volVectorField gradD(fvc::grad(d));
    volScalarField magGradD(mag(gradD));

    const scalar betaStar = 0.09;
    volScalarField denom_bo(max(betaStar * omega, dimensionedScalar("small_bo", dimless/dimTime, 1e-12)));

    volTensorField gradU(fvc::grad(U));
    volSymmTensorField S(symm(gradU));
    volTensorField Omega(0.5*(gradU - gradU.T()));

    volSymmTensorField s(S / denom_bo);
    volTensorField w(Omega / denom_bo);

    volScalarField lam1(max(tr(s & s), dimensionedScalar("lam1_min", dimless, 0.0)));
    volScalarField lam2(max(-tr(w & w), dimensionedScalar("lam2_min", dimless, 0.0)));

    volScalarField x0(1.0 + 0.0*lam1);
    volScalarField x1(lam1 / (1.0 + lam1));
    volScalarField x2(lam2 / (1.0 + lam2));

    volScalarField sqrtK(sqrt(max(k, dimensionedScalar("k_min", k.dimensions(), 1e-12))));
    volScalarField x3(min(sqrtK * d / (50.0 * nu), dimensionedScalar("two", dimless, 2.0)) / 2.0);

    volScalarField x4(nut / (nut + nu));

    volScalarField magS(mag(S));
    volScalarField x5(magS / (magS + denom_bo));

    volScalarField x6(min(magGradD, dimensionedScalar("one", dimless, 1.0)));

    // Corrected x7:
    volScalarField x7(0.5 * (1.0 + (lam1 - lam2) / (lam1 + lam2 + dimensionedScalar("eps_x7", dimless, 1e-12))));

    // Compute stats for each feature
    List<volScalarField*> features(8);
    features[0] = &x0;
    features[1] = &x1;
    features[2] = &x2;
    features[3] = &x3;
    features[4] = &x4;
    features[5] = &x5;
    features[6] = &x6;
    features[7] = &x7;

    Info<< "\n================ FEATURE STATISTICS ================" << endl;
    Info<< "Feature | Min | Mean | Max | Std" << endl;
    Info<< "----------------------------------------------------" << endl;
    forAll(features, i)
    {
        const volScalarField& feat = *(features[i]);
        scalar fMin = gMin(feat);
        scalar fMax = gMax(feat);
        scalar fMean = feat.weightedAverage(mesh.V()).value();

        volScalarField diffSq(sqr(feat - dimensionedScalar("m", dimless, fMean)));
        scalar fStd = Foam::sqrt(diffSq.weightedAverage(mesh.V()).value());

        Info<< "x_" << i << " | "
            << fMin << " | "
            << fMean << " | "
            << fMax << " | "
            << fStd << endl;
    }
    Info<< "====================================================\n" << endl;

    return 0;
}
