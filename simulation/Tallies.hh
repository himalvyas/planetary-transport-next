#pragma once

#include "Settings.hh"
#include <array>
#include <cstdint>
#include <unordered_set>
#include <vector>

namespace planetary {

using Count = std::uint64_t;
enum Species : int { neutron = 0, gamma = 1 };
enum Channel : int { nDown = 0, nUp = 1, gDown = 2, gUp = 3 };

// Neumaier compensation keeps a tiny deposit from disappearing when added
// to a long sum. No detector count uses floating-point arithmetic.
class EnergySum {
public:
    void add(double amount);
    double value() const { return sum_ + correction_; }
private:
    double sum_{}, correction_{};
};

struct Ring {
    Count entries{}, firstPrimary{}, firstSecondary{}, repeat{}, below{}, above{}, late{};
    std::vector<Count> energies, times;
    void verify() const;
};

struct EventTotals {
    std::array<Count, 2> emitted{}, projected{};
    std::array<Count, 4> faces{};
    Count sides{};
    EnergySum ground;
};

// Depth cell edges may cut through a soil interface. Each intersection gets
// its own physical sensitive volume but contributes to the requested depth bin.
struct Section {
    int layer, depth;
    double topM, bottomM;
};

class Tallies {
public:
    Tallies(const Options& settings, const environment::Profile& profile);
    void begin();
    void emit(Species species, bool projected);
    void enter(Species species, int track, int parent, double radiusM, double zM,
               double directionZ, double mev, double ns);
    void deposit(int ring, int depth, double joules);
    void end();
    void verify() const;
    double area(int ring) const;
    double mass(int ring, int depth) const;

    const Options& options;
    const environment::Profile& environment;
    std::vector<double> radii, depths, energies, times;
    std::vector<Section> sections;
    std::array<std::vector<Ring>, 4> radial;
    std::vector<std::vector<EnergySum>> ground;
    EventTotals event;
    int completed{};

private:
    std::array<std::unordered_set<int>, 4> seen_;
    std::array<Count, 4> faces_{};
    EnergySum groundTotal_;
    std::vector<double> column_;
    bool open_{};
};
} // namespace planetary
