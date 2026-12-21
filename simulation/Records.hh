#pragma once

#include "Tallies.hh"
#include <fstream>

namespace planetary {
class Records {
public:
    explicit Records(const Tallies& counts);
    void append(int eventID);
    void finish(int geant4Version);
    // Check the budget before constructing points or looking up process names.
    bool acceptSegment();
    void segment(int event, int track, int parent, Species species, int step,
                 const beam::Vec3& start, const beam::Vec3& end,
                 double t0, double t1, double e0, double e1,
                 const std::string& process, const std::string& material);
private:
    const Tallies& scores_;
    std::ofstream events_;
    int written_{};
    std::ofstream tracks_;
    int segments_{};
    bool truncated_{};
};

int transport(Tallies& scores, Records& records);
} // namespace planetary
