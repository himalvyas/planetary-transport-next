#pragma once

#include <cmath>
#include <stdexcept>
#include <string>

// The source plane is parallel to the surface. All distances here are metres.
// Coordinates are deliberately independent of Geant4 for analytic checks.
namespace beam {

struct Settings {
    double offsetXM{}, offsetYM{}, discRadiusM{}, tiltDeg{}, azimuthDeg{};
};

struct Vec3 { double x, y, z; };

inline constexpr double pi = 3.141592653589793238462643383279502884;
inline constexpr double radians = pi / 180.0;

inline void validate(const Settings& s, const std::string& mode, double coneDeg) {
    if (!std::isfinite(s.offsetXM) || !std::isfinite(s.offsetYM) ||
        !std::isfinite(s.discRadiusM) || s.discRadiusM < 0 ||
        std::hypot(s.offsetXM, s.offsetYM) + s.discRadiusM >= 49000.0)
        throw std::invalid_argument("Source disc must lie within 49 km of the axis");
    if (!(s.tiltDeg >= 0 && s.tiltDeg < 90) ||
        !(s.azimuthDeg >= 0 && s.azimuthDeg < 360))
        throw std::invalid_argument("Require tilt in [0,90) and azimuth in [0,360) degrees");
    if (mode == "cone") {
        if (!(coneDeg > 0 && coneDeg <= 90 - s.tiltDeg))
            throw std::invalid_argument("Cone half angle must be positive and tilt + half angle <= 90 degrees");
    } else if (mode == "isotropic" || mode == "downward") {
        if (s.tiltDeg != 0 || s.azimuthDeg != 0)
            throw std::invalid_argument("Tilt and azimuth require a pencil (vertical) or cone beam");
    } else if (mode != "vertical") {
        throw std::invalid_argument("Expected isotropic, downward, vertical or cone");
    }
}

// The driver validates settings once per run. u and v are independent U[0,1).
inline Vec3 position(const Settings& s, double heightM, double u, double v) {
    if (s.discRadiusM == 0) return {s.offsetXM, s.offsetYM, heightM};
    const double r = s.discRadiusM * std::sqrt(u);
    const double angle = (2 * pi) * v;
    return {s.offsetXM + r * std::cos(angle), s.offsetYM + r * std::sin(angle), heightM};
}

inline Vec3 direction(const Settings& s, const std::string& mode, double coneDeg,
                      double u, double v) {
    const double phi = (2 * pi) * v;
    if (mode == "isotropic" || mode == "downward") {
        const double z = mode == "isotropic" ? (2 * u - 1) : (u - 1);
        const double r = std::sqrt((1 - z) * (1 + z));
        return {r * std::cos(phi), r * std::sin(phi), z};
    }
    const double st = std::sin(s.tiltDeg * radians);
    const double ct = std::cos(s.tiltDeg * radians);
    const double ca = std::cos(s.azimuthDeg * radians);
    const double sa = std::sin(s.azimuthDeg * radians);
    // Axis tilted away from -Z. Azimuth runs from +X to +Y.
    const Vec3 axis{st * ca, st * sa, -ct};
    if (mode == "vertical") return axis;
    // Uniform solid angle requires uniform cos(theta). Using the half-angle
    // identity avoids cancellation for narrow collimation.
    const double half = std::sin(0.5 * coneDeg * radians);
    const double delta = 2 * u * half * half;
    const double mu = 1 - delta;
    const double radial = std::sqrt(delta * (2 - delta));
    const double a = radial * std::cos(phi), b = radial * std::sin(phi);
    return {mu * axis.x + a * ct * ca - b * sa,
            mu * axis.y + a * ct * sa + b * ca,
            mu * axis.z + a * st};
}

inline bool intersects(const Vec3& origin, const Vec3& unit,
                       double planeHeightM, double radiusM) {
    // Work in coordinates scaled by -vz so even grazing rays need no division.
    const double depth = origin.z - planeHeightM, down = -unit.z;
    if (!(depth > 0 && down > 0 && radiusM > 0)) return false;
    const double x = std::fma(depth, unit.x, down * origin.x);
    const double y = std::fma(depth, unit.y, down * origin.y);
    return std::hypot(x, y) < down * radiusM;
}
} // namespace beam
