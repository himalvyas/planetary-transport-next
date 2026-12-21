#include "Tallies.hh"
#include <algorithm>
#include <cmath>
#include <numeric>
#include <stdexcept>

namespace planetary {
namespace {
void check(bool ok, const char* error) {
    if (!ok) throw std::logic_error(error);
}

std::vector<double> axis(int cells, double low, double high, bool logarithmic = false) {
    std::vector<double> edges(cells + 1);
    for (int i = 0; i <= cells; ++i) {
        const double u = static_cast<double>(i) / cells;
        edges[i] = logarithmic ? low * std::pow(high / low, u) : low + (high - low) * u;
    }
    edges.front() = low;
    edges.back() = high;
    return edges;
}

int bin(const std::vector<double>& edges, double x) {
    // Intervals are [low, high). Underflow maps to -1, overflow to cells.
    return static_cast<int>(std::upper_bound(edges.begin(), edges.end(), x) - edges.begin()) - 1;
}
} // namespace

void EnergySum::add(double amount) {
    check(std::isfinite(amount) && amount >= 0, "Invalid deposited energy");
    const double next = sum_ + amount;
    correction_ += (sum_ >= amount) ? (sum_ - next) + amount : (amount - next) + sum_;
    sum_ = next;
    check(std::isfinite(value()), "Energy overflow");
}

void Ring::verify() const {
    check(entries == firstPrimary + firstSecondary + repeat, "Track partition failed");
    check(entries == below + above + std::accumulate(energies.begin(), energies.end(), Count{}),
          "Energy partition failed");
    check(entries == late + std::accumulate(times.begin(), times.end(), Count{}),
          "Time partition failed");
}

Tallies::Tallies(const Options& c, const environment::Profile& p)
    : options(c), environment(p), radii(axis(c.rings, 0., c.radiusM)),
      depths(axis(c.depthBins, 0., c.depthM)),
      energies(axis(c.energyBins, c.energyMinMeV, c.energyMaxMeV, true)),
      times(axis(c.timeBins, 0., c.timeMaxNs)), column_(c.depthBins) {
    for (auto& rows : radial) {
        rows.resize(c.rings);
        for (auto& ring : rows) {
            ring.energies.resize(c.energyBins);
            ring.times.resize(c.timeBins);
        }
    }
    if (p.subsurface.empty()) return;
    ground.assign(c.rings, std::vector<EnergySum>(c.depthBins));
    for (int d = 0; d < c.depthBins; ++d) {
        double covered = 0.;
        for (std::size_t i = 0; i < p.subsurface.size(); ++i) {
            const auto& layer = p.subsurface[i];
            const double top = std::max(depths[d], layer.topDepthM);
            const double bottom = std::min(depths[d + 1], layer.bottomDepthM);
            if (bottom <= top) continue;
            const double thickness = bottom - top;
            covered += thickness;
            column_[d] += thickness * layer.material.densityKgM3;
            // A contact that differs only through floating-point round-off
            // must not create a zero-width Geant4 solid.
            if (thickness > 1e-10)
                sections.push_back({static_cast<int>(i), d, top, bottom});
        }
        check(column_[d] > 0 && std::abs(covered - (depths[d + 1] - depths[d])) < 1.e-9,
              "Scoring depth extends beyond the soil profile");
    }
}

double Tallies::area(int ring) const {
    const double a = radii.at(ring), b = radii.at(ring + 1);
    return beam::pi * (b - a) * (b + a);
}

double Tallies::mass(int ring, int depth) const {
    return area(ring) * column_.at(depth);
}

void Tallies::begin() {
    check(!open_ && completed < options.events, "Unexpected event start");
    open_ = true;
    event = {};
    for (auto& group : seen_) group.clear();
}

void Tallies::emit(Species species, bool projected) {
    check(open_, "Emission outside an event");
    ++event.emitted[species];
    if (projected) ++event.projected[species];
}

void Tallies::enter(Species species, int track, int parent, double radiusM, double zM,
                    double directionZ, double mev, double ns) {
    check(open_ && track > 0 && parent >= 0, "Invalid track state");
    check(std::isfinite(radiusM) && radiusM >= 0 && std::isfinite(zM) &&
          std::isfinite(directionZ) && std::isfinite(mev) && mev >= 0 &&
          std::isfinite(ns) && ns >= 0, "Invalid boundary measurement");

    // Compare in world coordinates. The tolerance is below 0.1% of the
    // thinnest accepted slab and allows round-off in nested transforms.
    constexpr double faceToleranceM = 1.e-8;
    const bool down = directionZ < 0 && std::abs(zM - options.planeM()) < faceToleranceM;
    const bool up = directionZ > 0 && std::abs(zM - Options::bottomM) < faceToleranceM;
    if ((!down && !up) || radiusM >= options.radiusM) {
        ++event.sides;
        return;
    }
    const int channel = 2 * species + (up ? 1 : 0);
    auto& ring = radial[channel].at(bin(radii, radiusM));
    ++event.faces[channel];
    ++ring.entries;
    if (!seen_[channel].insert(track).second) ++ring.repeat;
    else if (parent == 0) ++ring.firstPrimary;
    else ++ring.firstSecondary;
    const auto e = bin(energies, mev), t = bin(times, ns);
    if (e < 0) ++ring.below;
    else if (e >= options.energyBins) ++ring.above;
    else ++ring.energies[e];
    if (t >= options.timeBins) ++ring.late;
    else ++ring.times.at(t);
}

void Tallies::deposit(int ring, int depth, double joules) {
    check(open_, "Deposit outside an event");
    ground.at(ring).at(depth).add(joules);
    event.ground.add(joules);
}

void Tallies::end() {
    check(open_, "Unexpected event end");
    for (int ch = 0; ch < 4; ++ch) {
        check(seen_[ch].size() <= event.faces[ch], "First track exceeds entries");
        check(event.projected[ch / 2] <= event.emitted[ch / 2], "Too many projected rays");
        faces_[ch] += event.faces[ch];
    }
    groundTotal_.add(event.ground.value());
    ++completed;
    open_ = false;
}

void Tallies::verify() const {
    check(!open_ && completed == options.events, "Incomplete event series");
    for (int ch = 0; ch < 4; ++ch) {
        Count counted{};
        for (const auto& ring : radial[ch]) {
            ring.verify();
            counted += ring.entries;
        }
        check(counted == faces_[ch], "Event and radial entry totals disagree");
    }
    EnergySum sum;
    for (const auto& row : ground)
        for (const auto& cell : row) sum.add(cell.value());
    check(std::abs(sum.value() - groundTotal_.value()) <= 1.e-12 * groundTotal_.value(),
          "Event and voxel energy totals disagree");
}
} // namespace planetary
