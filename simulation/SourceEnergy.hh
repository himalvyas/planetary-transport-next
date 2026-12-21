#pragma once

#include <cmath>

namespace planetary {
// At high T a larger share of an unbounded gamma law lies beyond the
// source cutoff. The historical bounded envelope then costs fewer uniforms.
// Equating expected uniform calls per accepted energy gives
// T = (2/3) * Emax * sqrt(2 / (pi * e)). The truncation CDF cancels.
inline constexpr double envelopeThresholdMeV = 6.452552653843823;

template<typename Uniform>
double envelopeMeV(double temperature, Uniform&& uniform) {
    const double peak = std::sqrt(0.5 * temperature) * std::exp(-0.5);
    for (;;) {
        const double energy = 20. * uniform();
        if (uniform() * peak < std::sqrt(energy) * std::exp(-energy / temperature)) return energy;
    }
}

// p(E) ∝ sqrt(E) exp(-E/T), truncated to the historical 0–20 MeV range.
// Sum independent Gamma(1) and Gamma(1/2) variates. One Box-Muller component
// supplies half a squared normal. Reject only out-of-window tails. The number
// of uniforms no longer scales as 20/T for low source temperatures.
template<typename Uniform>
double maxwellMeV(double temperature, Uniform&& uniform) {
    if (temperature >= envelopeThresholdMeV) return envelopeMeV(temperature, uniform);
    constexpr double twoPi = 6.283185307179586476925286766559;
    for (;;) {
        const double u = uniform(), v = uniform(), azimuth = uniform();
        if (u <= 0. || v <= 0.) continue;
        const double x = std::cos(twoPi * azimuth);
        const double energy = -temperature * (std::log(u) + x * x * std::log(v));
        if (energy > 0. && energy < 20.) return energy;
    }
}
} // namespace planetary
