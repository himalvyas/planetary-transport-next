#pragma once

#include <cstdint>
#include <stdexcept>
#include <unordered_set>

// A track ID is unique only within a single event. Keep one instance per
// species and reset both at the beginning of every new event.
struct Entries {
    std::int64_t emitted{}, projected{}, down{}, up{}, firstPrimary{},
        firstSecondary{}, repeated{}, below{}, above{}, changedSign{};
    std::unordered_set<int> seenDown;

    void enter(int track, int parent, double energyMeV, double entryZ, double trackZ) {
        const bool incoming = entryZ < 0;
        if (incoming != (trackZ < 0)) ++changedSign;
        if (energyMeV < 0.001) ++below;
        if (energyMeV >= 20.0) ++above;
        if (!incoming) {
            ++up;
            return;
        }
        ++down;
        if (!seenDown.insert(track).second) ++repeated;
        else if (parent == 0) ++firstPrimary;
        else ++firstSecondary;
    }

    void verify(bool vacuum) const {
        if (firstPrimary + firstSecondary + repeated != down || firstPrimary > emitted ||
            (repeated > 0 && firstPrimary + firstSecondary == 0) ||
            below + above > down + up || changedSign > down + up || projected > emitted)
            throw std::logic_error("Inconsistent entry accounting");
        if (vacuum && (firstPrimary != projected || firstSecondary || up || changedSign))
            throw std::logic_error("Vacuum geometry did not close against straight rays");
    }
};

struct Event {
    Entries neutrons, gammas;
    double joules{};
};
