#include "Beam.hh"
#include "LineSpectrum.hh"

#include <cmath>
#include <limits>
#include <stdexcept>
#include <string>

namespace {
void check(bool ok, const char* message) {
    if (!ok) throw std::logic_error(message);
}

template<class F> void rejects(const F& f) {
    try { f(); } catch (const std::invalid_argument&) { return; }
    throw std::logic_error("Accepted invalid beam configuration");
}

double dot(beam::Vec3 a, beam::Vec3 b) {
    return a.x * b.x + a.y * b.y + a.z * b.z;
}

void angularMoments() {
    using namespace beam;
    Settings s{150., -100., 30., 37., 109.};
    validate(s, "cone", 51.);
    Vec3 axis = direction(s, "vertical", 0., 0., 0.);
    check(std::abs(axis.z + 0.7986355100472928) < 1e-14, "Tilt");
    check(axis.x < 0 && axis.y > 0, "Azimuth");
    const double minCos = std::cos(51. * radians);
    const int n = 64;
    Vec3 mean{};
    double meanCos = 0., radialSecond = 0., meanIso = 0., meanDown = 0.;
    for (int i = 0; i < n; ++i) {
        for (int j = 0; j < n; ++j) {
            const double u = (i + 0.5) / n, v = (j + 0.5) / n;
            Vec3 pos = position(s, 505., u, v);
            const double r = std::hypot(pos.x - s.offsetXM, pos.y - s.offsetYM);
            check(r < s.discRadiusM && pos.z == 505., "Source escaped disc");
            radialSecond += r * r;
            Vec3 d = direction(s, "cone", 51., u, v);
            check(std::abs(dot(d,d) - 1) < 1.e-14 && d.z < 0, "Direction norm or sign");
            check(dot(axis, d) >= minCos, "Direction escaped cone");
            meanCos += dot(axis, d);
            mean.x += d.x;
            mean.y += d.y;
            mean.z += d.z;
            meanIso += direction({}, "isotropic", 0., u, v).z;
            meanDown += direction({}, "downward", 0., u, v).z;
        }
    }
    const double size = n * n;
    check(std::abs(radialSecond / size - 450.) < 1.e-9, "Disc must be uniform in area");
    const double expected = (1. + minCos) / 2;
    check(std::abs(meanCos / size - expected) < 1.e-12, "Cone must be uniform in solid angle");
    check(std::abs(mean.x / size - axis.x * expected) < 1.e-12 &&
          std::abs(mean.y / size - axis.y * expected) < 1.e-12 &&
          std::abs(mean.z / size - axis.z * expected) < 1.e-12, "Biased transverse direction");
    check(meanIso == 0 && meanDown / size == -0.5, "Hemisphere moments");
    check(direction({}, "cone", 1e-9, .5, 0).x > 0., "Lost narrow cone precision");
}

void geometry() {
    using namespace beam;
    check(intersects({12,0,5}, {-.8,0,-.6}, 0., 6.), "Missed oblique ray");
    check(!intersects({12,0,5}, {-.8,0,-.6}, 3., 6.), "Ignored detector height");
    check(!intersects({0,0,1}, {1,0,0}, 0, 9), "Horizontal ray");
    check(!intersects({0,0,1}, {0,0,1}, 0, 9), "Upward ray");
    check(!intersects({0,0,1}, {1.,0,-1.e-300}, 0, 9), "Grazing ray");
    check(!intersects({3,4,1}, {0,0,-1}, 0, 5), "Outer boundary is open");
    check(intersects({3,4,1}, {0,0,-1}, 0, 5.01), "Inside aperture");
    Settings s{0,0,0,45,0};
    check(intersects({-20,0,20},direction(s,"vertical",0,0,0),0,0.001), "Tilted pencil");
    int hits = 0, downHits = 0;
    constexpr int n = 10000;
    for (int i=0; i<n; ++i) {
        auto ray = direction({},"isotropic",0,(i+.5)/n,0.235);
        hits += intersects({0,0,4},ray,0,3);
        auto downRay = direction({},"downward",0,(i+.5)/n,0.235);
        downHits += intersects({0,0,4},downRay,0,3);
    }
    // Solid angle 2*pi*(1 - 4/5) divided by 4*pi or 2*pi respectively.
    check(hits == 1000 && downHits == 2000, "Full sphere versus downward hemisphere");
}

void lines() {
    using beam::LineSpectrum;
    const LineSpectrum s("5.11e-1:1,1.275:3");
    check(s.sample(0.) == .511 && s.sample(.25) == 1.275, "Half-open CDF intervals");
    check(s.sample(std::nextafter(1.,0.)) == 1.275, "CDF endpoint");
    const LineSpectrum huge("0.001:1e308,1e2:1e308");
    check(huge.sample(.49) == .001 && huge.sample(.51) == 100, "Unscaled weight overflow");
    rejects([&]{s.sample(1.);});
    rejects([&]{s.sample(-0.1);});
    for (const auto* bad : {"", ":", "0.001:0", "0:1", "100.1:1", "1:1,", "1 2:1",
                           "2e:1", "1:2:3", "1:-0.1", "1:nan", "1:1e310", "1:1,2:1e-300"})
        rejects([&]{ LineSpectrum invalid{bad}; });
}

} // namespace

int main() {
    using namespace beam;
    angularMoments();
    geometry();
    lines();
    validate({}, "cone", 90);
    validate({0,0,0,80,45}, "cone", 10);
    rejects([]{validate({30000.,40000.}, "isotropic", 0);});
    rejects([]{validate({0,0,-1}, "cone", 30);});
    rejects([]{validate({0,0,0,55}, "cone", 36);});
    rejects([]{validate({0,0,0,1}, "downward", 0);});
    rejects([]{validate({0,0,0,0,360}, "vertical", 0);});
    rejects([]{validate({0,0,0,std::numeric_limits<double>::quiet_NaN()}, "vertical", 0);});
    rejects([]{validate({}, "cone", 0);});
    rejects([]{validate({}, "sideways", 0);});
}
