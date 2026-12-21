#include "SourceEnergy.hh"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <ctime>
#include <iomanip>
#include <iostream>
#include <random>
#include <stdexcept>
#include <string>

namespace {
// Seeded test generator isolates sampler work from transport overhead.
// Its bit-to-double conversion is fixed across standard library vendors.
struct Uniform {
    std::mt19937_64 rng;
    std::uint64_t calls{};
    double operator()() {
        ++calls;
        return (static_cast<double>(rng() >> 12) + 0.5) * 0x1p-52;
    }
};

// Regularised lower incomplete gamma for half-integer shape, by recurrence.
// The incomplete integral at 20 MeV matters most for high temperatures.
double halfGamma(double x, int order) {
    double p = std::erf(std::sqrt(x));
    for (int i = 0; i < order; ++i) {
        const double shape = i + .5;
        p -= std::exp(shape * std::log(x) - x - std::lgamma(shape + 1));
    }
    return p;
}

struct Trial {
    double mean, expected, proposals, draws, cpuMs;
};

Trial exercise(double t, bool historical, int samples, std::uint64_t seed) {
    Uniform uniform{std::mt19937_64(seed)};
    double total = 0.;
    int central = 0;
    const auto start = std::clock();
    for (int i = 0; i < samples; ++i) {
        const double e = historical ? planetary::envelopeMeV(t, uniform) : planetary::maxwellMeV(t, uniform);
        if (!(e > 0 && e < 20.)) throw std::runtime_error("Energy outside source interval");
        total += e;
        if (e < t) ++central;
    }
    const double ms = 1000. * (std::clock() - start) / CLOCKS_PER_SEC;
    const double x = 20. / t, norm = halfGamma(x, 1);
    const double mean = 1.5 * t * halfGamma(x, 2) / norm;
    const double variance = 3.75 * t * t * halfGamma(x, 3) / norm - mean * mean;
    const double p = halfGamma(1., 1) / norm;
    if (std::abs(total / samples - mean) > 6 * std::sqrt(variance / samples) ||
        std::abs(central - samples * p) > 6 * std::sqrt(samples * p * (1 - p)))
        throw std::runtime_error("Sample mean or CDF differs from the truncated analytic law");
    const double draws = static_cast<double>(uniform.calls) / samples;
    const bool bounded = historical || t >= planetary::envelopeThresholdMeV;
    return {total / samples, mean, draws / (bounded ? 2 : 3), draws, ms};
}

void benchmark(double t, bool historical) {
    constexpr int samples = 50000;
    std::array<Trial, 3> runs{};
    for (std::size_t i = 0; i < runs.size(); ++i)
        runs[i] = exercise(t, historical, samples, 10000 + i);
    std::sort(runs.begin(), runs.end(), [](Trial a, Trial b){ return a.cpuMs < b.cpuMs; });
    const auto& r = runs[1];
    const auto method = historical ? "uniform_rejection" :
        (t >= planetary::envelopeThresholdMeV ? "adaptive_envelope" : "adaptive_gamma");
    std::cout << method << ',' << t << ',' << samples
              << ',' << r.expected << ',' << r.mean << ',' << r.proposals << ',' << r.draws
              << ',' << r.cpuMs << '\n';
}
} // namespace

int main(int argc, char** argv) {
    if (argc == 2 && std::string(argv[1]) == "--benchmark") {
        std::cout << std::setprecision(9)
                  << "sampler,T_MeV,samples_per_trial,expected_MeV,observed_MeV,"
                     "proposals_per_sample,uniforms_per_sample,median_cpu_ms_of_3\n";
        for (double t : {0.05, 1.3, 10.}) {
            benchmark(t, true);
            benchmark(t, false);
        }
        return 0;
    }
    if (argc != 1) return 2;
    for (double t : {0.05, 1.3, 6.45, 6.46, 10.}) {
        const auto trial = exercise(t, false, 60000, 2026);
        if (trial.proposals > (t < 2. ? 1.01 : 2.)) return 1;
    }
    return 0;
}
