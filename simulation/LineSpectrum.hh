#pragma once

#include <algorithm>
#include <cmath>
#include <locale>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace beam {

// One independent discrete energy draw per emitted particle. Weights may be
// intensities or probabilities. This is a distribution, not a decay cascade.
class LineSpectrum {
public:
    explicit LineSpectrum(const std::string& specification) {
        if (specification.empty() || specification.size() > 65536 ||
            specification.find_first_not_of("0123456789+-eE.,:") != std::string::npos)
            throw std::invalid_argument("Expected comma-separated MeV:weight pairs");
        std::vector<double> weights;
        double largest = 0;
        std::size_t pos = 0;
        do {
            const auto comma = specification.find(',', pos);
            const auto token = specification.substr(pos, comma - pos);
            const auto colon = token.find(':');
            if (colon == std::string::npos || energies_.size() == 1024)
                throw std::invalid_argument("Expected between 1 and 1024 MeV:weight pairs");
            const double e = number(token.substr(0, colon));
            const double w = number(token.substr(colon + 1));
            if (e < 0.001 || e > 100 || w <= 0)
                throw std::invalid_argument("Energy must be in [0.001,100] MeV and weight must be positive");
            energies_.push_back(e);
            weights.push_back(w);
            largest = std::max(largest, w);
            if (comma == std::string::npos) break;
            pos = comma + 1;
        } while (true);

        // Scale before summing so large relative intensities cannot overflow.
        long double sum = 0;
        for (const auto w : weights) sum += static_cast<long double>(w) / largest;
        long double prefix = 0;
        for (std::size_t i = 0; i < weights.size(); ++i) {
            prefix += static_cast<long double>(weights[i]) / largest;
            const double bound = static_cast<double>(prefix / sum);
            if (bound <= (i ? cdf_.back() : 0.) || (i + 1 < weights.size() && bound >= 1.0))
                throw std::invalid_argument("Line weights cannot be resolved at double precision");
            cdf_.push_back(bound);
        }
        cdf_.back() = 1.0;
    }

    double sample(double u) const {
        if (!(u >= 0 && u < 1))
            throw std::invalid_argument("Line sampler expects a uniform variate in [0,1)");
        const auto it = std::upper_bound(cdf_.begin(), cdf_.end(), u);
        return energies_[static_cast<std::size_t>(it - cdf_.begin())];
    }

private:
    static double number(const std::string& token) {
        std::istringstream input(token);
        input.imbue(std::locale::classic());
        double x = 0;
        if (!(input >> x) || !input.eof() || !std::isfinite(x))
            throw std::invalid_argument("Invalid number in line spectrum");
        return x;
    }
    std::vector<double> energies_, cdf_;
};
} // namespace beam
