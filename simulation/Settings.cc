#include "Settings.hh"
#include "LineSpectrum.hh"
#include <algorithm>
#include <charconv>
#include <cmath>
#include <iomanip>
#include <limits>
#include <locale>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>
#include <type_traits>
#include <variant>

namespace planetary {
namespace {
using Field = std::variant<int*, double*, std::string*>;

// A single registry drives argument parsing, help defaults and machine-readable
// provenance. --out is deliberately absent from the recorded configuration.
std::map<std::string, Field> fields(Options& c) {
    auto& s = c.site;
    auto& b = c.beam;
    return {
        {"trace-events", &c.traceEvents}, {"trace-limit", &c.traceLimit},
        {"body", &s.body}, {"events", &c.events}, {"seed", &c.seed},
        {"source", &c.source}, {"energy-mev", &c.energyMeV}, {"lines", &c.lines},
        {"direction", &c.direction}, {"cone-deg", &c.coneDeg}, {"height-m", &c.heightM},
        {"offset-x-m", &b.offsetXM}, {"offset-y-m", &b.offsetYM},
        {"disc-radius-m", &b.discRadiusM}, {"tilt-deg", &b.tiltDeg}, {"azimuth-deg", &b.azimuthDeg},
        {"mean-neutrons", &c.meanNeutrons}, {"mean-gammas", &c.meanGammas},
        {"temperature-mev", &c.temperatureMeV}, {"physics", &c.physics},
        {"atmosphere", &s.atmosphere}, {"ground", &s.ground}, {"density-scale", &s.densityScale},
        {"scale-height-scale", &s.scaleHeightScale}, {"ground-density-scale", &s.groundDensityScale},
        {"water-fraction", &s.waterFraction}, {"layers", &s.layers}, {"top-m", &s.topM},
        {"surface-pressure-pa", &s.surfacePressurePa}, {"surface-temperature-k", &s.surfaceTemperatureK},
        {"ground-depth-m", &s.groundDepthM}, {"upper-depth-m", &s.upperDepthM},
        {"lower-ground", &s.lowerGround}, {"lower-density-scale", &s.lowerDensityScale},
        {"lower-water-fraction", &s.lowerWaterFraction}, {"radius-m", &c.radiusM},
        {"rings", &c.rings}, {"depth-m", &c.depthM}, {"depth-bins", &c.depthBins},
        {"energy-min-mev", &c.energyMinMeV}, {"energy-max-mev", &c.energyMaxMeV},
        {"energy-bins", &c.energyBins}, {"time-max-ns", &c.timeMaxNs},
        {"time-bins", &c.timeBins}, {"detector-mm", &c.detectorMM}
    };
}

void assign(const Field& field, const std::string& key, const std::string& raw) {
    std::visit([&](auto* ptr) {
        using Value = std::remove_pointer_t<decltype(ptr)>;
        if constexpr (std::is_same_v<Value, std::string>) {
            *ptr = raw;
        } else if constexpr (std::is_same_v<Value, int>) {
            const auto end = raw.data() + raw.size();
            const auto result = std::from_chars(raw.data(), end, *ptr);
            if (result.ec != std::errc{} || result.ptr != end)
                throw std::invalid_argument("Expected integer for " + key);
        } else {
            std::istringstream input(raw);
            input.imbue(std::locale::classic());
            if (!(input >> std::noskipws >> *ptr) || !input.eof() || !std::isfinite(*ptr))
                throw std::invalid_argument("Expected finite number for " + key);
        }
    }, field);
}

void range(double number, double low, double high, const std::string& flag) {
    if (number >= low && number <= high) return;
    std::ostringstream error;
    error << "--" << flag << " must be in [" << low << ", " << high << ']';
    throw std::invalid_argument(error.str());
}

void validate(const Options& c) {
    if (c.out.empty()) throw std::invalid_argument("Specify --out with a new directory");
    if (c.source != "gamma" && c.source != "neutron" && c.source != "mixed")
        throw std::invalid_argument("Expected --source gamma, neutron or mixed");
    if (c.physics != "FTFP_BERT_HP" && c.physics != "QGSP_BERT_HP" && c.physics != "FTFP_BERT")
        throw std::invalid_argument("Unsupported --physics list");
    range(c.events, 1, 10000000, "events");
    range(c.traceEvents, 0, std::min(c.events, 1000), "trace-events");
    range(c.traceLimit, 1, 200000, "trace-limit");
    range(c.seed, 1, 900000000, "seed");
    range(c.energyMeV, 0.001, 100., "energy-mev");
    range(c.heightM, 1., 70000., "height-m");
    range(c.coneDeg, 0., 90., "cone-deg");
    beam::validate(c.beam, c.direction, c.coneDeg);
    range(c.meanNeutrons, 0., 1000., "mean-neutrons");
    range(c.meanGammas, 0., 1000., "mean-gammas");
    range(c.temperatureMeV, 0.05, 10., "temperature-mev");
    if (c.source == "mixed" && c.meanNeutrons + c.meanGammas == 0.)
        throw std::invalid_argument("Mixed source needs a non-zero mean");
    if (!c.lines.empty()) {
        if (c.source == "mixed") throw std::invalid_argument("--lines requires gamma or neutron");
        (void)beam::LineSpectrum(c.lines);
    }
    range(c.radiusM, 1., 49000., "radius-m");
    range(c.rings, 1, 500, "rings");
    range(c.depthM, 0.0001, c.site.groundDepthM, "depth-m");
    range(c.depthBins, 1, 200, "depth-bins");
    range(c.energyMinMeV, 1e-9, 1e4, "energy-min-mev");
    range(c.energyMaxMeV, 1e-9, 1e4, "energy-max-mev");
    if (c.energyMaxMeV / c.energyMinMeV < 1.000001)
        throw std::invalid_argument("Require energy-max-mev / energy-min-mev >= 1.000001");
    range(c.energyBins, 1, 500, "energy-bins");
    range(c.timeMaxNs, 0.001, 1e12, "time-max-ns");
    range(c.timeBins, 1, 500, "time-bins");
    range(c.detectorMM, .01, 100., "detector-mm");
}
} // namespace

Options parse(const std::vector<std::string>& args) {
    Options c;
    auto keys = fields(c);
    std::set<std::string> used;
    for (std::size_t i = 0; i < args.size(); i += 2) {
        const auto& flag = args[i];
        if (flag.size() < 3 || flag.substr(0, 2) != "--" || i + 1 == args.size() ||
            args[i + 1].rfind("--", 0) == 0)
            throw std::invalid_argument("Expected --key value at " + flag);
        if (!used.insert(flag).second) throw std::invalid_argument("Repeated option " + flag);
        if (flag == "--out") {
            c.out = args[i + 1];
            continue;
        }
        auto pos = keys.find(flag.substr(2));
        if (pos == keys.end()) throw std::invalid_argument("Unknown option " + flag);
        assign(pos->second, flag, args[i + 1]);
    }
    validate(c);
    return c;
}

void writeConfig(std::ostream& out, const Options& options) {
    Options copy = options;
    out << std::setprecision(std::numeric_limits<double>::max_digits10) << "{";
    bool first = true;
    for (const auto& item : fields(copy)) {
        auto key = item.first;
        std::replace(key.begin(), key.end(), '-', '_');
        if (!first) out << ',';
        first = false;
        out << "\n    " << std::quoted(key) << ": ";
        std::visit([&](auto* value) {
            if constexpr (std::is_same_v<std::remove_pointer_t<decltype(value)>, std::string>)
                out << std::quoted(*value);
            else out << *value;
        }, item.second);
    }
    out << "\n  }";
}

void startDirectory(const std::filesystem::path& path) {
    namespace fs = std::filesystem;
    // On macOS create_directories("new/") may first create "new" as
    // its own parent and then return false. Reserve the leaf exclusively.
    auto leaf = path;
    while (!leaf.has_filename() && leaf != leaf.parent_path()) leaf = leaf.parent_path();
    if (leaf.empty() || leaf.filename() == "." || leaf.filename() == "..")
        throw std::invalid_argument("Expected a new output directory name");
    if (!leaf.parent_path().empty()) fs::create_directories(leaf.parent_path());
    if (!fs::create_directory(leaf))
        throw std::invalid_argument("Output directory exists. Choose a new --out");
}

void usage(std::ostream& out) {
    out << "planetary-run --out NEW_DIRECTORY [--key value ...]\n"
           "  Serial Geant4. All outputs are new. A completed run contains run.json.\n"
           "  Body: earth | mars | moon | vacuum. Atmosphere: auto | earth | mars | none.\n"
           "  Ground: auto | concrete | silica | regolith | basalt | sand | ice | none.\n"
           "  Lower soil: choose a positive --upper-depth-m, then --lower-ground.\n"
           "  --depth-m is the scored thickness. --ground-depth-m is the physical slab.\n"
           "  --source gamma or neutron emits one particle per event. --lines 0.5:1,1.2:3\n"
           "  supplies MeV:weight pairs and supersedes --energy-mev. The mixed mode emits\n"
           "  Poisson counts with the historical Maxwell-like neutrons and two gamma lines.\n"
           "  --direction isotropic | downward | vertical | cone. Tilt the last two away\n"
           "  from -Z, azimuth from +X towards +Y. Cone half angle is in degrees.\n"
           "  --physics FTFP_BERT_HP | QGSP_BERT_HP | FTFP_BERT. HP needs neutron data.\n"
           "  Long flight paths require disabling neutron tracking time cuts on all lists.\n"
           "  --time-max-ns bounds the histogram only. Later entries remain counted.\n"
           "  --trace-events K saves neutron/gamma steps for the first K events (0 disables,\n"
           "  maximum 1000 events). --trace-limit L caps total segments at 1 to 200000.\n"
           "  Energies are MeV, times ns, lengths m except --detector-mm. Fractions by mass.\n"
           "  Positive --events and --seed. Zero surface pressure or temperature uses defaults.\n"
           "Defaults\n";
    Options defaults;
    for (const auto& item : fields(defaults)) {
        out << "  --" << item.first << ' ';
        std::visit([&](auto* value){ out << *value; }, item.second);
        out << '\n';
    }
}
} // namespace planetary
