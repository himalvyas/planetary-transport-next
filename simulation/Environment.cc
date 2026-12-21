#include "Environment.hh"

#include <algorithm>
#include <cmath>
#include <map>
#include <stdexcept>

namespace environment {
namespace {

using Weights = std::map<std::string, double>;

void require(bool valid, const std::string& message) {
    if (!valid) throw std::invalid_argument(message);
}

void range(const char* field, double value, double low, double high) {
    if (!std::isfinite(value) || value < low || value > high) {
        throw std::invalid_argument(std::string(field) + " must be finite and in [" +
                                    std::to_string(low) + ", " + std::to_string(high) + "]");
    }
}

Fractions normalise(const Weights& weights) {
    double sum = 0;
    for (const auto& [element, mass] : weights) {
        require(!element.empty() && std::isfinite(mass) && mass > 0, "Invalid elemental mass");
        sum += mass;
    }
    require(std::isfinite(sum) && sum > 0, "Invalid composition total");
    Fractions out;
    for (const auto& [element, mass] : weights) out.emplace_back(element, mass / sum);
    return out;
}

std::string airName(const Settings& s) {
    require(s.body == "earth" || s.body == "mars" || s.body == "moon" || s.body == "vacuum",
            "Unknown body");
    if (s.atmosphere == "auto")
        return s.body == "earth" || s.body == "mars" ? s.body : "none";
    require(s.atmosphere == "earth" || s.atmosphere == "mars" || s.atmosphere == "none",
            "Unknown atmospheric profile");
    return s.atmosphere;
}

void validateAir(const Settings& s, const std::string& air) {
    range("layers", s.layers, 1, 250);
    range("topM", s.topM, 1000, 70000);
    range("densityScale", s.densityScale, 0.1, 3);
    range("scaleHeightScale", s.scaleHeightScale, 0.75, 2);
    if (air == "none") {
        require(s.surfacePressurePa == 0 && s.surfaceTemperatureK == 0 &&
                s.densityScale == 1 && s.scaleHeightScale == 1,
                "Cannot alter gas properties without an atmosphere");
        return;
    }
    const bool earth = air == "earth";
    if (s.surfacePressurePa != 0)
        range("surfacePressurePa", s.surfacePressurePa, earth ? 20000 : 100, earth ? 120000 : 2000);
    if (s.surfaceTemperatureK != 0)
        range("surfaceTemperatureK", s.surfaceTemperatureK, earth ? 250 : 150, earth ? 325 : 300);
}

// NASA TP-20220019141, table 3-2. Dry major-gas abundances are volume percentages.
// https://ntrs.nasa.gov/api/citations/20220019141/downloads/NASA-TP-20220019141.pdf#page=72
// Convert molecule counts to elemental masses, then normalise the retained constituents.
Weights marsMasses() {
    constexpr double co2 = 95.32, n2 = 2.70, argon = 1.60, o2 = 0.13, co = 0.08;
    return {{"C", (co2 + co) * 12.011}, {"N", 2 * n2 * 14.007},
            {"O", (2 * (co2 + o2) + co) * 15.999}, {"Ar", argon * 39.948}};
}

double marsGasConstant() {
    double total = 0;
    for (const auto& entry : marsMasses()) total += entry.second;
    return 8314.46261815324 * (95.32 + 2.70 + 1.60 + 0.13 + 0.08) / total;
}

struct Zone {
    double bottomH, topH;  // geopotential height in metres
    double temperature, pressure, gradient;
};

class Atmosphere {
public:
    // Earth constants https://ntrs.nasa.gov/citations/19770009539
    // Mars radius and gravity https://ssd.jpl.nasa.gov/planets/phys_par.html
    explicit Atmosphere(const Settings& s, bool earth)
        : radius_(earth ? 6356766.0 : 3389500.0),
          gas_(earth ? 8314.32 / 28.9644 : marsGasConstant()),
          gravity_((earth ? 9.80665 : 3.71) / s.scaleHeightScale) {
        const double baseT = s.surfaceTemperatureK > 0 ? s.surfaceTemperatureK : (earth ? 288.15 : 210);
        const double baseP = s.surfacePressurePa > 0 ? s.surfacePressurePa : (earth ? 101325 : 636);
        double h = 0, t = baseT, p = baseP * s.densityScale;
        auto add = [&](double top, double gradient) {
            if (top <= h) return;
            zones_.push_back({h, top, t, p, gradient});
            const auto end = state(zones_.back(), top);
            h = top;
            t = end.temperatureK;
            p = end.pressurePa;
        };
        if (earth) {
            // USSA 1976 geopotential layers https://www.pdas.com/atmosdef.html
            add(11000, -0.0065);
            add(20000, 0);
            add(32000, 0.0010);
            add(47000, 0.0028);
            add(51000, 0);
            add(71000, -0.0028);
            add(84852, -0.0020);
        } else {
            // NASA Glenn two-zone Mars lapse rates, joined continuously in H.
            // https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/mars-atmosphere-equation-metric/
            // Model choices include a 140 K floor and integration from the surface pressure.
            add(7000, -0.000998);
            add(std::min(71000.0, h + (t - 140.0) / 0.00222), -0.00222);
            add(71000, 0);
        }
    }

    GasState at(double z) const {
        const double h = radius_ * z / (radius_ + z);
        for (const auto& zone : zones_) {
            if (h <= zone.topH) return state(zone, h);
        }
        throw std::out_of_range("Altitude beyond the profile");
    }

    Layer slab(double low, double high) const {
        // Integrate in geometric height, splitting at lapse-rate changes.
        // This preserves column mass even for a single thick transport layer.
        constexpr double nodes[] = {0.1834346424956498, 0.5255324099163290,
                                    0.7966664774136267, 0.9602898564975363};
        constexpr double weights[] = {0.3626837833783620, 0.3137066458778873,
                                      0.2223810344533745, 0.1012285362903763};
        double column = 0, pressureIntegral = 0;
        double left = low;
        for (const auto& zone : zones_) {
            const double end = std::min(high, radius_ * zone.topH / (radius_ - zone.topH));
            while (left < end) {
                const double right = std::min(end, left + 2000.0);
                const double centre = 0.5 * (left + right);
                const double half = 0.5 * (right - left);
                for (int k = 0; k < 4; ++k) {
                    for (double sign : {-1., 1.}) {
                        const auto point = at(centre + sign * half * nodes[k]);
                        column += half * weights[k] * point.densityKgM3;
                        pressureIntegral += half * weights[k] * point.pressurePa;
                    }
                }
                left = right;
            }
            if (left >= high) break;
        }
        const double density = column / (high - low);
        const double pressure = pressureIntegral / (high - low);
        return {low, high, density, pressure / (gas_ * density), pressure};
    }

private:
    GasState state(const Zone& zone, double h) const {
        const double dh = h - zone.bottomH;
        const double t = zone.temperature + zone.gradient * dh;
        // Analytic integral of d(log p)/dH = -g/(R T), stable at short distances.
        const double integral = zone.gradient == 0
            ? dh / zone.temperature
            : std::log1p(zone.gradient * dh / zone.temperature) / zone.gradient;
        const double p = zone.pressure * std::exp(-gravity_ * integral / gas_);
        return {t, p, p / (gas_ * t)};
    }

    double radius_, gas_, gravity_;
    std::vector<Zone> zones_;
};

Fractions water() { return normalise({{"H", 2 * 1.008}, {"O", 15.999}}); }

Fractions basalt() {
    // USGS OF 02-17, table 2, analysis V-001102. Dominant oxides, total Fe as Fe2O3.
    // https://pubs.usgs.gov/of/2002/0017/pdf/of02-017.pdf#page=5
    Weights composition;
    auto oxide = [&](const char* symbol, double atomicMass, int atoms, int oxygens, double wt) {
        const double cation = atoms * atomicMass;
        const double fraction = cation / (cation + oxygens * 15.999);
        composition[symbol] += wt * fraction;
        composition["O"] += wt * (1 - fraction);
    };
    oxide("Si", 28.085, 1, 2, 49.8);
    oxide("Al", 26.982, 2, 3, 13.62);
    oxide("Fe", 55.845, 2, 3, 12.20);
    oxide("Mg", 24.305, 1, 1, 7.22);
    oxide("Ca", 40.078, 1, 1, 11.36);
    oxide("Na", 22.990, 2, 1, 2.21);
    oxide("K", 39.098, 2, 1, 0.527);
    oxide("Ti", 47.867, 1, 2, 2.759);
    oxide("P", 30.974, 2, 5, 0.285);
    oxide("Mn", 54.938, 1, 1, 0.168);
    return normalise(composition);
}

Fractions lunarSoil() {
    // Table 6.1, atoms per gram times tabulated mass number.
    // https://ntrs.nasa.gov/api/citations/20140001396/downloads/20140001396.pdf#page=20
    return normalise({{"Si", 4.02e21 * 28}, {"O", 1.56e22 * 16}, {"Ti", 7.25e20 * 48},
                      {"Al", 1.29e21 * 27}, {"Cr", 3.66e19 * 52}, {"Fe", 1.49e21 * 56},
                      {"Mn", 2.04e19 * 55}, {"Mg", 1.44e21 * 24}, {"Ca", 1.15e21 * 40},
                      {"Na", 7.41e19 * 23}, {"K", 9.82e18 * 40}, {"P", 5.96e18 * 31},
                      {"S", 2.27e19 * 32}});
}

double compaction(double top, double bottom) {
    // https://ntrs.nasa.gov/citations/20220014634 Eq. 1. Exact depth average of
    // rho(z) = 1920 (z + 0.122) / (z + 0.180) in SI units.
    const double width = bottom - top;
    return 1920 * (1 - 0.058 * std::log1p(width / (top + 0.180)) / width);
}

Material dryMaterial(const std::string& name, double top, double bottom) {
    // Concrete https://physics.nist.gov/cgi-bin/Star/compos.pl?matno=144&mode=text
    // Silica https://physics.nist.gov/cgi-bin/Star/compos.pl?matno=245&mode=text
    // Sand is an illustrative porous SiO2 proxy with nominal bulk density 1600 kg/m3.
    // Ice and water https://gmao.gsfc.nasa.gov/gmaoftp/gkwalker/CLM4_Tech_Note.pdf#page=33
    // Basalt density proxy https://pubs.usgs.gov/of/1973/0238/report.pdf#page=195
    if (name == "concrete")
        return {name, 2300, normalise({{"H", 0.010}, {"C", 0.001}, {"O", 0.529107},
                                     {"Na", 0.016}, {"Mg", 0.002}, {"Al", 0.033872},
                                     {"Si", 0.337021}, {"K", 0.013}, {"Ca", 0.044}, {"Fe", 0.014}})};
    if (name == "silica" || name == "sand")
        return {name, name == "silica" ? 2320.0 : 1600.0,
                normalise({{"Si", 28.085}, {"O", 2 * 15.999}})};
    if (name == "ice") return {name, 917, water()};
    if (name == "basalt") return {name, 2900, basalt()};
    if (name == "regolith") return {name, compaction(top, bottom), lunarSoil()};
    throw std::invalid_argument("Unknown ground material");
}

Material mixedMaterial(const std::string& name, double top, double bottom,
                       double densityScale, double wet) {
    Material result = dryMaterial(name, top, bottom);
    if (wet > 0) {
        require(name != "ice", "Ice already consists of water");
        Weights mass;
        for (const auto& [el, fraction] : result.fractions) mass[el] += (1 - wet) * fraction;
        for (const auto& [el, fraction] : water()) mass[el] += wet * fraction;
        result.fractions = normalise(mass);
        // Add specific volumes at fixed component density, then scale bulk density.
        result.densityKgM3 = 1 / ((1 - wet) / result.densityKgM3 + wet / 1000.);
    }
    result.densityKgM3 *= densityScale;
    return result;
}

void addGround(Profile& out, const std::string& name, double top, double bottom,
               double densityScale, double waterFraction) {
    auto append = [&](double end) {
        out.subsurface.push_back({top, end, mixedMaterial(name, top, end, densityScale, waterFraction)});
        top = end;
    };
    if (name == "regolith") {
        for (double depth : {0.1, 0.3, 1.0, 3.0, 10.0}) {
            if (depth - top >= 0.001 && bottom - depth >= 0.001) append(depth);
        }
    }
    append(bottom);
}

void ground(const Settings& s, Profile& out) {
    range("groundDensityScale", s.groundDensityScale, 0.25, 2);
    range("lowerDensityScale", s.lowerDensityScale, 0.25, 2);
    range("waterFraction", s.waterFraction, 0, 0.5);
    range("lowerWaterFraction", s.lowerWaterFraction, 0, 0.5);
    range("groundDepthM", s.groundDepthM, 0.1, 1000);
    if (s.upperDepthM == 0) {
        require(s.lowerGround == "auto" && s.lowerDensityScale == 1 && s.lowerWaterFraction == 0,
                "Substrate settings require a positive upperDepthM");
    } else {
        range("upperDepthM", s.upperDepthM, 0.025, s.groundDepthM - 0.025);
    }
    out.ground = s.ground;
    if (s.ground == "auto") {
        if (s.body == "earth") out.ground = "concrete";
        else if (s.body == "mars") out.ground = "silica";
        else if (s.body == "moon") out.ground = "regolith";
        else out.ground = "none";
    }
    if (out.ground == "none") {
        require(s.upperDepthM == 0 && s.groundDensityScale == 1 && s.waterFraction == 0,
                "Cannot alter soil properties without a ground slab");
        out.soil.name = "none";
        return;
    }
    const double boundary = s.upperDepthM > 0 ? s.upperDepthM : s.groundDepthM;
    addGround(out, out.ground, 0, boundary, s.groundDensityScale, s.waterFraction);
    if (s.upperDepthM > 0) {
        addGround(out, s.lowerGround == "auto" ? "basalt" : s.lowerGround,
                  boundary, s.groundDepthM, s.lowerDensityScale, s.lowerWaterFraction);
    }
    out.soil = out.subsurface.front().material;
}

}  // namespace

GasState gasAt(const Settings& s, double altitudeM) {
    const auto air = airName(s);
    validateAir(s, air);
    range("altitudeM", altitudeM, 0, s.topM);
    require(air != "none", "No gas state for an airless profile");
    return Atmosphere(s, air == "earth").at(altitudeM);
}

Profile build(const Settings& s) {
    Profile profile;
    profile.atmosphere = airName(s);
    validateAir(s, profile.atmosphere);
    ground(s, profile);
    if (profile.atmosphere == "none") return profile;
    const bool earth = profile.atmosphere == "earth";
    // Dry air by mass https://physics.nist.gov/cgi-bin/Star/compos.pl?matno=104&mode=text
    profile.gasFractions = earth
        ? normalise({{"C", 0.000124}, {"N", 0.755267}, {"O", 0.231781}, {"Ar", 0.012827}})
        : normalise(marsMasses());
    const Atmosphere atmosphere(s, earth);
    profile.layers.reserve(s.layers);
    for (int i = 0; i < s.layers; ++i) {
        const double low = s.topM * i / s.layers;
        const double high = s.topM * (i + 1) / s.layers;
        const auto slab = atmosphere.slab(low, high);
        profile.columnKgM2 += (high - low) * slab.densityKgM3;
        profile.layers.push_back(slab);
    }
    return profile;
}

}  // namespace environment
