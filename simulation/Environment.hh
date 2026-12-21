#pragma once

#include <string>
#include <utility>
#include <vector>

namespace environment {

// All distances, pressures, temperatures and densities are in SI units.
// "auto" resolves the atmospheric and surface templates independently.
struct Settings {
    std::string body = "earth";
    std::string atmosphere = "auto";
    std::string ground = "auto";
    double densityScale = 1.0;
    double scaleHeightScale = 1.0;
    double groundDensityScale = 1.0;
    double waterFraction = 0.0;
    int layers = 50;
    double topM = 50000.0;
    double surfacePressurePa = 0.0;  // zero selects the reference pressure
    double surfaceTemperatureK = 0.0;
    double groundDepthM = 10.0;
    double upperDepthM = 0.0;  // zero disables the second material
    std::string lowerGround = "auto";
    double lowerDensityScale = 1.0;
    double lowerWaterFraction = 0.0;
};

using Fractions = std::vector<std::pair<std::string, double>>;  // elemental mass fractions

// Mean pressure and density over the slab. Temperature is density weighted.
struct Layer {
    double lowM, highM, densityKgM3;
    double temperatureK, pressurePa;
};

struct Material {
    std::string name;
    double densityKgM3 = 0.0;
    Fractions fractions;
};

struct SoilLayer {
    double topDepthM, bottomDepthM;  // positive downwards from the surface
    Material material;
};

struct Profile {
    std::string atmosphere, ground;
    std::vector<Layer> layers;
    Fractions gasFractions;
    Material soil;
    double columnKgM2 = 0.0;
    std::vector<SoilLayer> subsurface;
};

struct GasState {
    double temperatureK, pressurePa, densityKgM3;
};

// Point values for checking the continuous profile. No point exists in a vacuum.
GasState gasAt(const Settings& settings, double altitudeM);
Profile build(const Settings& settings);

}  // namespace environment
