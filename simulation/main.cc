#include "Geometry.hh"
#include "FTFP_BERT_HP.hh"
#include "G4Event.hh"
#include "G4Gamma.hh"
#include "G4Neutron.hh"
#include "G4ParticleGun.hh"
#include "G4PhysicalConstants.hh"
#include "G4Poisson.hh"
#include "G4RunManager.hh"
#include "G4UserEventAction.hh"
#include "G4VUserPrimaryGeneratorAction.hh"
#include "G4Version.hh"
#include "Randomize.hh"

#include <charconv>
#include <algorithm>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <memory>
#include <string_view>

namespace {
int positive(const std::string_view text) {
    int value = 0;
    const auto last = text.data() + text.size();
    auto result = std::from_chars(text.data(), last, value);
    if (result.ec != std::errc{} || result.ptr != last || value <= 0)
        throw std::invalid_argument("Events and seed must be positive integers");
    return value;
}

double neutronEnergy() {
    constexpr double temperature = 1.3;
    const double peak = std::sqrt(temperature / 2) * std::exp(-0.5);
    for (;;) {
        const double energy = 20. * G4UniformRand();
        if (G4UniformRand() * peak < std::sqrt(energy) * std::exp(-energy / temperature))
            return energy * MeV;
    }
}

class Source final : public G4VUserPrimaryGeneratorAction {
public:
    explicit Source(Event& event) : event_(event) {
        gun_.SetParticlePosition({0, 0, model::height});
    }

    void GeneratePrimaries(G4Event* event) override {
        event_ = {};
        event_.neutrons.emitted = G4Poisson(24.);
        event_.gammas.emitted = G4Poisson(36.);
        fire(event, event_.neutrons, true);
        fire(event, event_.gammas, false);
    }

private:
    void fire(G4Event* event, Entries& scores, bool neutron) {
        if (neutron) gun_.SetParticleDefinition(G4Neutron::Definition());
        else gun_.SetParticleDefinition(G4Gamma::Definition());
        for (int i = 0; i < scores.emitted; ++i) {
            const double energy = neutron ? neutronEnergy() :
                ((G4UniformRand() < 0.95 ? 1.001 : 0.662) * MeV);
            const double mu = 2. * G4UniformRand() - 1.;
            const double sine = std::sqrt(std::max(0., 1. - mu * mu));
            const double phi = twopi * G4UniformRand();
            // Project the sampled ray onto the top of the air layer before transport.
            const double dz = model::height - model::clearance - model::airThickness;
            if (mu < 0 && dz * sine < -mu * model::radius) ++scores.projected;
            gun_.SetParticleEnergy(energy);
            gun_.SetParticleMomentumDirection({sine * std::cos(phi), sine * std::sin(phi), mu});
            gun_.GeneratePrimaryVertex(event);
        }
    }

    Event& event_;
    G4ParticleGun gun_{1};
};

class Writer final : public G4UserEventAction {
public:
    Writer(Event& event, std::ostream& output, std::string body, int requested, int seed)
        : event_(event), output_(output), body_(std::move(body)), requested_(requested), seed_(seed) {
        output_ << "body,geant4,seed,requested,event";
        for (auto species : {"N", "G"})
            for (auto field : {"emitted", "projected", "down", "up", "primary", "secondary",
                               "repeat", "below", "above", "changed_sign"})
                output_ << ',' << species << '_' << field;
        output_ << ",ground_J\n";
    }

    void EndOfEventAction(const G4Event* event) override {
        if (event->IsAborted()) throw std::runtime_error("Aborted event");
        output_ << body_ << ',' << G4VERSION_NUMBER << ',' << seed_ << ',' << requested_ << ','
                << event->GetEventID();
        for (auto* e : {&event_.neutrons, &event_.gammas}) {
            e->verify(body_ == "vacuum");
            output_ << ',' << e->emitted << ',' << e->projected << ',' << e->down << ',' << e->up
                    << ',' << e->firstPrimary << ',' << e->firstSecondary << ',' << e->repeated
                    << ',' << e->below << ',' << e->above << ',' << e->changedSign;
        }
        output_ << ',' << std::setprecision(17) << event_.joules << '\n';
        ++written;
    }
    int written{};

private:
    Event& event_;
    std::ostream& output_;
    std::string body_;
    int requested_, seed_;
};
}  // namespace

int main(int argc, char** argv) {
    try {
        if (argc != 5)
            throw std::invalid_argument("Usage: planetary-probe earth|mars|moon|vacuum EVENTS SEED OUTPUT.csv");
        const std::string body = argv[1];
        if (body != "earth" && body != "mars" && body != "moon" && body != "vacuum")
            throw std::invalid_argument("Unknown environment");
        const int count = positive(argv[2]), seed = positive(argv[3]);
        const std::filesystem::path path(argv[4]);
        if (std::filesystem::exists(path) || std::filesystem::is_symlink(path))
            throw std::runtime_error("Choose a new output file");
        std::ofstream output;
        output.exceptions(std::ios::failbit | std::ios::badbit);
        output.open(path);

        G4Random::setTheSeed(seed);
        Event event;
        auto run = std::make_unique<G4RunManager>();
        run->SetUserInitialization(new Geometry(body, event));
        run->SetUserInitialization(new FTFP_BERT_HP(0));
        run->SetUserAction(new Source(event));
        auto* writer = new Writer(event, output, body, count, seed);
        run->SetUserAction(writer);
        run->Initialize();
        run->BeamOn(count);
        if (writer->written != count) throw std::runtime_error("Incomplete run");
        output.close();
        std::cout << "Wrote " << count << " events to " << path << '\n';
        return 0;
    } catch (const std::exception& problem) {
        std::cerr << "Probe failed: " << problem.what() << '\n';
        return 1;
    }
}
