#include "Scoring.hh"

int main() {
    Entries e;
    e.emitted = 2;
    e.projected = 2;
    e.enter(1, 0, 0.00099, -1., 1.);
    e.enter(1, 0, 0.001, 0.1, 0.1);
    e.enter(1, 0, 19.999, -0.1, -0.1);
    e.enter(2, 0, 20., -1., -1.);
    e.enter(3, 2, 0.5, -0.1, -0.1);
    e.enter(3, 2, 0.5, -0.1, -0.1);
    e.enter(4, 2, 0.1, 0., -0.2);
    e.verify(false);
    if (e.down != 5 || e.up != 2 || e.firstPrimary != 2 || e.firstSecondary != 1 ||
        e.repeated != 2 || e.below != 1 || e.above != 1 || e.changedSign != 2) return 1;
    try {
        e.verify(true);
        return 2;
    } catch (const std::logic_error&) {}
    e = {};
    e.emitted = 1;
    e.projected = 1;
    e.enter(1, 0, 1., -0.4, -0.4);
    e.verify(true);
    if (e.repeated || e.firstPrimary != 1) return 3;
    e.enter(1, 0, 1., -0.4, -0.4);
    e.verify(true);  // The same ray can cross adjacent volumes.
    ++e.down;
    try {
        e.verify(false);
        return 4;
    } catch (const std::logic_error&) {}
    e = {};
    e.repeated = e.down = 8;
    try {
        e.verify(true);
        return 5;
    } catch (const std::logic_error&) {}
    return 0;
}
