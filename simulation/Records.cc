#include "Records.hh"
#include <iomanip>
#include <limits>
#include <locale>
#include <stdexcept>

namespace planetary {
namespace {
std::ofstream file(const std::filesystem::path& path) {
    std::ofstream out;
    out.exceptions(std::ios::failbit | std::ios::badbit);
    out.imbue(std::locale::classic());
    out.open(path, std::ios::binary);
    out << std::setprecision(std::numeric_limits<double>::max_digits10);
    return out;
}

void histogram(std::ostream& out, const std::string& key, const std::vector<double>& edges,
               const std::vector<Count>& values) {
    for (std::size_t i = 0; i < values.size(); ++i)
        out << key << ',' << i << ',' << edges[i] << ',' << edges[i + 1] << ',' << values[i] << '\n';
}

void metadata(const Tallies& scores, int version, int segments, bool truncated) {
    const auto& c = scores.options;
    const auto& p = scores.environment;
    auto out = file(c.out / "run.partial");
    out << "{\n  \"schema_version\": 1,\n  \"status\": \"complete\",\n  \"geant4\": " << version
        << ",\n  \"trace\": {\"segments\": " << segments
        << ", \"truncated\": " << (truncated ? "true" : "false") << "}"
        << ",\n  \"events_completed\": " << scores.completed << ",\n  \"config\": ";
    writeConfig(out, c);
    out << ",\n  \"resolved\": {\n    \"atmosphere\": " << std::quoted(p.atmosphere)
        << ",\n    \"ground\": " << std::quoted(p.ground)
        << ",\n    \"column_kg_m2\": " << p.columnKgM2
        << ",\n    \"ground_density_kg_m3\": " << p.soil.densityKgM3
        << ",\n    \"subsurface\": [";
    for (std::size_t i = 0; i < p.subsurface.size(); ++i) {
        const auto& layer = p.subsurface[i];
        if (i) out << ',';
        out << "\n      {\"top_m\": " << layer.topDepthM
            << ", \"bottom_m\": " << layer.bottomDepthM
            << ", \"density_kg_m3\": " << layer.material.densityKgM3
            << ", \"material\": " << std::quoted(layer.material.name) << '}';
    }
    out << "\n    ]\n  }\n}\n";
    out.close();
    // A consumer can distinguish a complete run from an interrupted one by
    // checking the final marker. It never observes partially written JSON.
    std::filesystem::rename(c.out / "run.partial", c.out / "run.json");
}
} // namespace

Records::Records(const Tallies& counts)
    : scores_(counts), events_(file(counts.options.out / "events.csv")) {
    if (counts.options.traceEvents > 0) {
        tracks_ = file(counts.options.out / "tracks.csv");
        tracks_ << "event,track,parent,particle,step,x0_m,y0_m,z0_m,x1_m,y1_m,z1_m,"
                   "t0_ns,t1_ns,e0_MeV,e1_MeV,process,material\n";
    }
    events_ << "event,emitted_neutrons,emitted_gammas,projected_neutrons,projected_gammas,"
               "neutron_down,neutron_up,gamma_down,gamma_up,side_entries,ground_J\n";
}

void Records::append(int eventID) {
    if (eventID != written_ || scores_.completed != eventID + 1)
        throw std::runtime_error("Event enumeration changed");
    const auto& e = scores_.event;
    events_ << eventID;
    for (const auto n : e.emitted) events_ << ',' << n;
    for (const auto n : e.projected) events_ << ',' << n;
    for (const auto n : e.faces) events_ << ',' << n;
    events_ << ',' << e.sides << ',' << e.ground.value() << '\n';
    ++written_;
}

bool Records::acceptSegment() {
    if (scores_.completed >= scores_.options.traceEvents) return false;
    if (segments_ < scores_.options.traceLimit) return true;
    truncated_ = true;
    return false;
}

void Records::segment(int event, int track, int parent, Species species, int step,
                      const beam::Vec3& start, const beam::Vec3& end,
                      double t0, double t1, double e0, double e1,
                      const std::string& process, const std::string& material) {
    auto token = [](std::string text) {
        for (auto& ch : text)
            if (ch == ' ' || ch == ',' || ch == '"' || ch == '\n' || ch == '\r' || ch == '\t')
                ch = '_';
        return text.empty() ? std::string("unknown") : text;
    };
    if (event != scores_.completed || !acceptSegment())
        throw std::logic_error("Trace write outside the requested interval");
    tracks_ << event << ',' << track << ',' << parent << ','
            << (species == Species::neutron ? "neutron" : "gamma") << ',' << step
            << ',' << start.x << ',' << start.y << ',' << start.z
            << ',' << end.x << ',' << end.y << ',' << end.z
            << ',' << t0 << ',' << t1 << ',' << e0 << ',' << e1
            << ',' << token(process) << ',' << token(material) << '\n';
    ++segments_;
}

void Records::finish(int geant4Version) {
    scores_.verify();
    if (written_ != scores_.completed) throw std::runtime_error("Incomplete event output");
    events_.close();
    if (tracks_.is_open()) tracks_.close();
    const auto& c = scores_.options;
    auto layers = file(c.out / "layers.csv");
    layers << "layer,low_m,high_m,density_kg_m3,temperature_K,pressure_Pa\n";
    int index = 0;
    for (const auto& layer : scores_.environment.layers)
        layers << index++ << ',' << layer.lowM << ',' << layer.highM << ',' << layer.densityKgM3
               << ',' << layer.temperatureK << ',' << layer.pressurePa << '\n';
    layers.close();

    auto radial = file(c.out / "radial.csv");
    auto energy = file(c.out / "energy.csv");
    auto time = file(c.out / "time.csv");
    radial << "particle,direction,ring,inner_m,outer_m,area_m2,entries,first_primary,"
              "first_secondary,repeat,below,above,late\n";
    energy << "particle,direction,ring,bin,low_MeV,high_MeV,entries\n";
    time << "particle,direction,ring,bin,low_ns,high_ns,entries\n";
    for (int ch = 0; ch < 4; ++ch) {
        const std::string particle = ch < 2 ? "neutron" : "gamma";
        const std::string prefix = particle + (ch % 2 ? ",up," : ",down,");
        for (int i = 0; i < c.rings; ++i) {
            const auto& r = scores_.radial[ch][i];
            const std::string key = prefix + std::to_string(i);
            radial << key << ',' << scores_.radii[i] << ',' << scores_.radii[i+1] << ','
                   << scores_.area(i) << ',' << r.entries << ',' << r.firstPrimary << ','
                   << r.firstSecondary << ',' << r.repeat << ',' << r.below << ','
                   << r.above << ',' << r.late << '\n';
            histogram(energy, key, scores_.energies, r.energies);
            histogram(time, key, scores_.times, r.times);
        }
    }
    radial.close();
    energy.close();
    time.close();

    auto ground = file(c.out / "ground.csv");
    ground << "ring,depth_bin,inner_m,outer_m,top_m,bottom_m,mass_kg,deposited_J,dose_Gy\n";
    for (int i = 0; i < static_cast<int>(scores_.ground.size()); ++i) {
        for (int d = 0; d < c.depthBins; ++d) {
            const double mass = scores_.mass(i, d), amount = scores_.ground[i][d].value();
            ground << i << ',' << d << ',' << scores_.radii[i] << ',' << scores_.radii[i+1]
                   << ',' << scores_.depths[d] << ',' << scores_.depths[d+1] << ',' << mass
                   << ',' << amount << ',' << amount / mass << '\n';
        }
    }
    ground.close();
    metadata(scores_, geant4Version, segments_, truncated_);
}
} // namespace planetary
