#include "Records.hh"

#include <cmath>
#include <fstream>
#include <limits>
#include <sstream>
#include <stdexcept>

namespace {
namespace pt = planetary;

void check(bool condition, const std::string& problem) {
    if (!condition) throw std::logic_error(problem);
}

template<typename F> void reject(F run) {
    try { run(); }
    catch (const std::exception&) { return; }
    throw std::logic_error("Expected validation failure");
}

void parsing() {
    const auto defaults = pt::parse({"--out", "not-in-config"});
    std::ostringstream metadata;
    pt::writeConfig(metadata, defaults);
    check(metadata.str().find("not-in-config") == std::string::npos, "Private output path exposed");
    check(metadata.str().find("\"energy_bins\": 80") != std::string::npos, "Missing settings");
    check(defaults.site.body == "earth" && defaults.rings == 50, "Defaults changed");

    for (const auto& args : std::vector<std::vector<std::string>>{
        {}, {"--events", "10"}, {"--out", "a", "--seed", "1.5"},
        {"--out", "a", "--events", "0"}, {"--out", "a", "--depth-bins", "0"},
        {"--out", "a", "--time-max-ns", "NaN"}, {"--out", "a", "--energy-min-mev", "30"},
        {"--out", "a", "--energy-min-mev", "1e309"}, {"--out", "a", "--physics", "missing"},
        {"--out", "a", "--height-m", "1.2.0"}, {"--out", "--rings", "2"},
        {"--out", "a", "--radius-m", "-10"}, {"--out", "a", "--unknown", "1"},
        {"--out", "a", "--seed", "1", "--seed", "2"}, {"--out", "a", "--depth-m", "100"},
        {"--out", "a", "--direction", "cone", "--cone-deg", "0"},
        {"--out", "a", "--source", "mixed", "--lines", "1:1"},
        {"--out", "a", "--source", "mixed", "--mean-neutrons", "0", "--mean-gammas", "0"}
    }) reject([&]{ (void)pt::parse(args); });
}

void boundaryTests() {
    auto c = pt::parse({"--out","unused","--events","2","--rings","2","--radius-m","10",
                        "--energy-bins","2","--energy-min-mev","1","--energy-max-mev","4",
                        "--time-bins","2","--time-max-ns","10","--body","vacuum"});
    const auto profile = environment::build(c.site);
    pt::Tallies tally(c, profile);
    check(tally.ground.empty(), "Ground in a vacuum");
    reject([&]{ tally.end(); });
    tally.begin();
    reject([&]{ tally.begin(); });
    tally.emit(pt::neutron, true);
    // One track crosses three faces and changes ring. Only its first entry
    // per direction is new. A second track, born in matter, is a secondary.
    tally.enter(pt::neutron, 1, 0, 0., c.planeM(), -1., 1., 0.);
    tally.enter(pt::neutron, 1, 0, 0., c.bottomM, +1., 1.2, 2.);
    tally.enter(pt::neutron, 1, 0, 5., c.planeM(), -1., 2., 5.);
    tally.enter(pt::neutron, 2, 1, 6., c.planeM(), -1., .999, 10.);
    tally.enter(pt::neutron, 2, 1, 7., c.planeM(), -.3, 4., 9.);
    // Purely lateral or grazing entries cannot supply a face count.
    tally.enter(pt::neutron, 3, 1, 10., c.planeM(), -1., 1., 0.);
    tally.enter(pt::neutron, 4, 1, 9., c.bottomM + .0001, -1., 1., 0.);
    tally.enter(pt::neutron, 5, 1, 9., c.planeM(), 0., 1., 0.);
    check(tally.event.sides == 3 && tally.event.faces[pt::nDown] == 4, "Side misclassification");
    tally.end();
    reject([&]{ tally.verify(); });
    tally.begin();
    tally.emit(pt::neutron, true);
    tally.enter(pt::neutron, 1, 0, 0., c.planeM(), -1., 1., 0.);
    tally.end();
    tally.verify();
    const auto& inner = tally.radial[pt::nDown][0];
    const auto& outer = tally.radial[pt::nDown][1];
    check(inner.firstPrimary == 2 && inner.repeat == 0, "Track IDs must reset per event");
    check(tally.radial[pt::nUp][0].firstPrimary == 1, "Direction sets must be independent");
    check(outer.firstPrimary == 0 && outer.firstSecondary == 1 && outer.repeat == 2,
          "A radial boundary must not reset track identity");
    check(inner.energies[0] == 2 && outer.energies[1] == 1 && outer.below == 1 && outer.above == 1,
          "Energy boundary convention");
    check(outer.times[0] == 0 && outer.times[1] == 2 && outer.late == 1, "Time boundary convention");
    ++tally.radial[0][0].entries;
    reject([&]{ tally.verify(); });
}

void massTests() {
    const auto c = pt::parse({"--out","unused","--events","1","--rings","3","--radius-m","12",
                              "--depth-m","0.2","--depth-bins","2","--upper-depth-m","0.15",
                              "--ground","concrete","--lower-ground","ice"});
    const auto profile = environment::build(c.site);
    pt::Tallies t(c, profile);
    check(t.sections.size() == 3, "Material interface must split one depth bin");
    const double a = profile.subsurface[0].material.densityKgM3;
    const double b = profile.subsurface[1].material.densityKgM3;
    double total = 0.;
    for (int i = 0; i < c.rings; ++i) {
        check(std::abs(t.mass(i, 1) / t.area(i) - .05 * (a + b)) < 1e-9, "Mixed mass mismatch");
        for (int d = 0; d < c.depthBins; ++d) total += t.mass(i, d);
    }
    check(std::abs(total / (beam::pi * 144) - (.15 * a + .05 * b)) < 1e-9, "Integrated mass");
    t.begin();
    t.deposit(0, 0, 1.e-12);
    t.deposit(2, 1, 2.e-12);
    reject([&]{ t.deposit(0, 0, -1.); });
    reject([&]{ t.deposit(3, 1, 1.); });
    t.end();
    t.verify();
    check(std::abs(t.event.ground.value() - 3.e-12) < 1.e-26, "Deposited energy");
    t.ground[0][1].add(1.e-10);
    reject([&]{ t.verify(); });

    pt::EnergySum sum;
    sum.add(1.e16);
    sum.add(1.);
    sum.add(1.);
    check(sum.value() - 1.e16 == 2., "Compensation lost small deposits");
    reject([&]{ sum.add(std::numeric_limits<double>::quiet_NaN()); });
}
} // namespace

int main() {
    parsing();
    boundaryTests();
    massTests();
}
