#include "Environment.hh"

#include <algorithm>
#include <cmath>
#include <iostream>
#include <limits>
#include <set>
#include <stdexcept>

namespace {
using environment::build;
using environment::gasAt;
using environment::Settings;

void check(bool condition, const char* message) {
    if (!condition) throw std::runtime_error(message);
}

void near(double value, double expected, double tolerance, const char* field) {
    if (!std::isfinite(value) || std::abs(value - expected) > tolerance) {
        std::cerr << field << " expected " << expected << " +/- " << tolerance
                  << ", got " << value << '\n';
        throw std::runtime_error("Numerical check failed");
    }
}

template<class Function>
void reject(Function f) {
    try {
        f();
    } catch (const std::invalid_argument&) {
        return;
    }
    throw std::runtime_error("Accepted invalid configuration");
}

double fraction(const environment::Fractions& fractions, const char* name) {
    for (const auto& [symbol, amount] : fractions)
        if (symbol == name) return amount;
    return 0;
}

void composition(const environment::Fractions& fractions) {
    std::set<std::string> seen;
    double total = 0;
    for (const auto& [element, amount] : fractions) {
        check(seen.insert(element).second, "Duplicate element");
        check(std::isfinite(amount) && amount > 0, "Nonpositive fraction");
        total += amount;
    }
    near(total, 1.0, 2e-14, "elemental mass sum");
}

void earthReference() {
    Settings s;
    s.topM = 70000;
    // U.S. Standard Atmosphere 1976, table 1 in https://www.pdas.com/bigtables.html
    // Independent geometric-altitude values rounded as tabulated.
    struct Point { double z, t, p, rho; };
    const Point points[] = {
        {0, 288.15, 101325, 1.2250},
        {5000, 255.676, 54048, 0.73643},
        {10000, 223.252, 26500, 0.41351},
        {15000, 216.650, 12112, 0.19476},
        {25000, 221.552, 2549.2, 0.040084},
        {40000, 250.350, 287.14, 0.0039957},
        {50000, 270.650, 79.779, 0.0010269},
        {70000, 219.585, 5.2209, 0.000082829},
    };
    for (const auto& row : points) {
        const auto state = gasAt(s, row.z);
        near(state.temperatureK, row.t, 0.0006, "Earth K");
        near(state.pressurePa, row.p, row.p * 5.1e-5, "Earth Pa");
        near(state.densityKgM3, row.rho, row.rho * 5.1e-5, "Earth kg/m3");
    }
    const auto earth = build(s);
    check(earth.atmosphere == "earth" && earth.ground == "concrete", "Earth presets");
    composition(earth.gasFractions);
    near(fraction(earth.gasFractions, "N"), 0.755267, 1e-6, "dry nitrogen mass fraction");
    near(earth.soil.densityKgM3, 2300, 1e-12, "concrete density");
}

void marsReference() {
    Settings s;
    s.body = "mars";
    const auto point = gasAt(s, 0);
    near(point.temperatureK, 210, 1e-12, "Mars surface K");
    near(point.pressurePa, 636, 1e-12, "Mars surface Pa");
    near(point.densityKgM3, 0.0158, 0.0001, "Mars density from ideal gas law");
    const auto p = build(s);
    check(p.atmosphere == "mars" && p.ground == "silica", "Mars presets");
    composition(p.gasFractions);
    const double n = fraction(p.gasFractions, "N") / (2 * 14.007);
    const double ar = fraction(p.gasFractions, "Ar") / 39.948;
    near(n / ar, 2.7 / 1.6, 1e-12, "N2/Ar molecular ratio");
    near(fraction(p.gasFractions, "C") / fraction(p.gasFractions, "O"),
         95.40 * 12.011 / (190.98 * 15.999), 1e-12, "Mars C/O mass ratio");
    near(p.soil.densityKgM3, 2320, 1e-12, "silica density");
    s.surfaceTemperatureK = 150;
    s.surfacePressurePa = 400;
    s.topM = 70000;
    near(gasAt(s, 0).pressurePa, 400, 1e-10, "custom pressure");
    near(gasAt(s, 0).temperatureK, 150, 1e-10, "custom temperature");
    near(gasAt(s, s.topM).temperatureK, 140, 1e-10, "isothermal high atmosphere");
}

void profileChecks(bool earth) {
    Settings s;
    s.body = earth ? "earth" : "mars";
    s.layers = 1;
    s.topM = 70000;
    const auto coarse = build(s);
    s.layers = 247;
    const auto fine = build(s);
    near(fine.columnKgM2, coarse.columnKgM2, 1e-8, "column under rebinning");
    check(fine.layers.size() == 247, "layer count");
    double z = 0, pressure = gasAt(s, 0).pressurePa, column = 0;
    const double gasConstant = pressure / (gasAt(s, 0).densityKgM3 * gasAt(s, 0).temperatureK);
    for (const auto& l : fine.layers) {
        check(l.lowM == z && l.highM > z, "vertical gaps");
        check(l.densityKgM3 > 0 && l.pressurePa < pressure, "layer ordering");
        near(l.pressurePa, l.temperatureK * l.densityKgM3 * gasConstant, 1e-9, "layer gas law");
        pressure = l.pressurePa;
        z = l.highM;
        column += (l.highM - l.lowM) * l.densityKgM3;
    }
    near(z, s.topM, 1e-9, "atmosphere top");
    near(column, fine.columnKgM2, 1e-9, "integrated layer mass");

    // Check hydrostatic closure by finite differencing pressure in geometric height.
    const double radius = earth ? 6356766.0 : 3389500.0;
    const double g0 = earth ? 9.80665 : 3.71;
    for (double h : {800., 5000., 14500., 24900., 38700., 52000., 68000.}) {
        const double dp = gasAt(s, h + 0.5).pressurePa - gasAt(s, h - 0.5).pressurePa;
        const double expected = -g0 * gasAt(s, h).densityKgM3 / std::pow(1 + h/radius, 2);
        near(dp / expected, 1.0, 5e-8, "hydrostatic derivative");
    }
    s.densityScale = 1.5;
    near(build(s).columnKgM2, column * 1.5, 1e-8, "gas density scaling");
    s.scaleHeightScale = 2;
    check(build(s).columnKgM2 > 1.5 * column, "increasing scale height");
    s.topM = 1000;
    s.layers = 250;
    near(build(s).layers.front().highM, 4, 1e-12, "minimum layer thickness");
}

void materials() {
    Settings s;
    s.body = "moon";
    auto moon = build(s);
    check(moon.atmosphere == "none" && moon.layers.empty() && moon.gasFractions.empty() &&
          moon.columnKgM2 == 0 && moon.ground == "regolith", "Moon defaults");
    check(moon.subsurface.size() == 5, "regolith resolution");
    double depth = 0, density = 0, mass = 0;
    for (const auto& slab : moon.subsurface) {
        check(slab.topDepthM == depth && slab.bottomDepthM > depth, "soil gaps");
        check(slab.material.densityKgM3 > density, "regolith compaction");
        density = slab.material.densityKgM3;
        mass += (slab.bottomDepthM - depth) * density;
        depth = slab.bottomDepthM;
    }
    near(depth, 10, 1e-12, "regolith thickness");
    // Independent midpoint integral of the empirical law with depth in cm.
    double reference = 0;
    for (int i = 0; i < 100000; ++i) {
        const double cm = (i + 0.5) * 0.01;
        reference += 1920 * (cm + 12.2) / (cm + 18) * 0.0001;
    }
    near(mass, reference, 2e-6, "regolith kg/m2");
    s.body = "vacuum";
    const auto empty = build(s);
    check(empty.ground == "none" && empty.soil.name == "none" &&
          empty.soil.densityKgM3 == 0 && empty.subsurface.empty() && empty.layers.empty(),
          "empty vacuum");
    s.atmosphere = "earth";
    for (const auto* material : {"basalt", "concrete", "silica", "sand", "regolith", "ice"}) {
        s.ground = material;
        const auto p = build(s);
        check(p.soil.name == material && !p.layers.empty(), "independent ground choice");
        composition(p.soil.fractions);
    }
    s.ground = "sand";
    s.waterFraction = 0.2;
    s.groundDensityScale = 1.1;
    s.upperDepthM = 0.12;
    s.lowerDensityScale = 0.8;
    s.lowerWaterFraction = 0.1;
    auto p = build(s);
    check(p.subsurface.size() == 2 && p.subsurface.back().material.name == "basalt", "substrate");
    near(p.soil.densityKgM3, 1.1 / (0.8 / 1600 + 0.2 / 1000), 1e-10, "mixed density");
    near(fraction(p.soil.fractions, "H"), 0.2 * 2.016 / 18.015, 1e-12, "water mass fraction");
    near(p.subsurface.back().material.densityKgM3, 0.8 / (0.9 / 2900 + 0.1 / 1000),
         1e-10, "substrate density");
    composition(p.soil.fractions);
    composition(p.subsurface.back().material.fractions);
    s.lowerGround = "regolith";
    s.upperDepthM = 0.0999999;
    p = build(s);
    for (const auto& layer : p.subsurface)
        check(layer.bottomDepthM - layer.topDepthM >= 0.000999, "near-coincident interface");
}

void invalidSettings() {
    for (double bad : {std::numeric_limits<double>::quiet_NaN(),
                       std::numeric_limits<double>::infinity(), -1.0}) {
        for (auto field : {&Settings::densityScale, &Settings::scaleHeightScale,
                           &Settings::groundDensityScale, &Settings::waterFraction, &Settings::topM,
                           &Settings::surfacePressurePa, &Settings::surfaceTemperatureK,
                           &Settings::groundDepthM, &Settings::upperDepthM,
                           &Settings::lowerDensityScale, &Settings::lowerWaterFraction}) {
            Settings s;
            s.*field = bad;
            reject([&] { build(s); });
        }
    }
    for (const auto field : {&Settings::body, &Settings::atmosphere, &Settings::ground,
                             &Settings::lowerGround}) {
        Settings s;
        s.upperDepthM = 0.1;
        s.*field = "missing";
        reject([&] { build(s); });
    }
    reject([] { Settings s; s.layers = 251; build(s); });
    reject([] { Settings s; s.layers = 0; build(s); });
    reject([] { Settings s; s.ground = "ice"; s.waterFraction = 0.1; build(s); });
    reject([] { Settings s; s.atmosphere = "none"; s.densityScale = 2; build(s); });
    reject([] { Settings s; s.ground = "none"; s.upperDepthM = 0.5; build(s); });
    reject([] { Settings s; s.lowerGround = "basalt"; build(s); });
    reject([] { Settings s; s.upperDepthM = 9.99; build(s); });
    reject([] { Settings s; s.upperDepthM = 0.001; build(s); });
    reject([] { Settings s; s.surfacePressurePa = 600; build(s); });
    reject([] { Settings s; s.body = "mars"; s.surfacePressurePa = 101325; build(s); });
    reject([] { Settings s; s.atmosphere = "none"; gasAt(s, 0); });
    reject([] { gasAt(Settings{}, -0.1); });
}
}  // namespace

int main() {
    try {
        earthReference();
        marsReference();
        profileChecks(true);
        profileChecks(false);
        materials();
        invalidSettings();
        std::cout << "Atmosphere, composition, column, compaction and parameter checks passed.\n";
    } catch (const std::exception& problem) {
        std::cerr << problem.what() << '\n';
        return 1;
    }
}
