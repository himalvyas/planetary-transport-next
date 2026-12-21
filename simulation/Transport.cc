#include "Records.hh"
#include "LineSpectrum.hh"
#include "SourceEnergy.hh"

#include "G4Box.hh"
#include "G4Event.hh"
#include "G4Gamma.hh"
#include "G4LogicalVolume.hh"
#include "G4Material.hh"
#include "G4Neutron.hh"
#include "G4NistManager.hh"
#include "G4PVPlacement.hh"
#include "G4PVReplica.hh"
#include "G4ParticleGun.hh"
#include "G4PhysListFactory.hh"
#include "G4PhysicalConstants.hh"
#include "CLHEP/Random/RandPoisson.h"
#include "G4NeutronKiller.hh"
#if __has_include("G4NeutronGeneralProcess.hh")
#include "G4NeutronGeneralProcess.hh"
#endif
#include "G4ProcessManager.hh"
#include "G4UserSteppingAction.hh"
#include "G4VProcess.hh"
#include <limits>
#include "G4RunManager.hh"
#include "G4SDManager.hh"
#include "G4Step.hh"
#include "G4SystemOfUnits.hh"
#include "G4Tubs.hh"
#include "G4UserEventAction.hh"
#include "G4VModularPhysicsList.hh"
#include "G4VSensitiveDetector.hh"
#include "G4VUserDetectorConstruction.hh"
#include "G4VUserPrimaryGeneratorAction.hh"
#include "G4Version.hh"
#include "Randomize.hh"

#include <cmath>
#include <memory>
#include <optional>
#include <stdexcept>

namespace planetary {
namespace {
class Boundary final : public G4VSensitiveDetector {
public:
    explicit Boundary(Tallies& scores) : G4VSensitiveDetector("boundary"), scores_(scores) {}

    G4bool ProcessHits(G4Step* step, G4TouchableHistory*) override {
        const auto* pre = step->GetPreStepPoint();
        if (pre->GetStepStatus() != fGeomBoundary) return false;
        const auto* track = step->GetTrack();
        const auto* particle = track->GetDefinition();
        if (particle != G4Neutron::Definition() && particle != G4Gamma::Definition()) return false;
        const auto& x = pre->GetPosition();
        // All observables refer to the same point, before any process in the slab.
        scores_.enter(particle == G4Gamma::Definition() ? Species::gamma : Species::neutron,
                      track->GetTrackID(), track->GetParentID(), x.perp() / m, x.z() / m,
                      pre->GetMomentumDirection().z(), pre->GetKineticEnergy() / MeV,
                      pre->GetGlobalTime() / ns);
        return true;
    }
private:
    Tallies& scores_;
};

class Deposition final : public G4VSensitiveDetector {
public:
    explicit Deposition(Tallies& scores) : G4VSensitiveDetector("deposition"), scores_(scores) {}

    G4bool ProcessHits(G4Step* step, G4TouchableHistory*) override {
        const double amount = step->GetTotalEnergyDeposit() / joule;
        if (amount == 0.) return false;
        const auto& touch = step->GetPreStepPoint()->GetTouchableHandle();
        // The radial replica sits inside a physical depth slice. If a scoring
        // bin straddles two materials they share the same depth copy number.
        scores_.deposit(touch->GetCopyNumber(0), touch->GetCopyNumber(1), amount);
        return true;
    }
private:
    Tallies& scores_;
};

G4Material* material(const std::string& name, double density, const environment::Fractions& fractions,
                     const environment::Layer* gas = nullptr) {
    const int size = static_cast<int>(fractions.size());
    auto* result = gas ? new G4Material(name, density * kg / m3, size, kStateGas,
                                        gas->temperatureK * kelvin, gas->pressurePa * pascal)
                       : new G4Material(name, density * kg / m3, size, kStateSolid);
    for (const auto& [symbol, fraction] : fractions) {
        auto* element = G4NistManager::Instance()->FindOrBuildElement(symbol);
        if (!element) throw std::runtime_error("Unknown material element " + symbol);
        result->AddElement(element, fraction);
    }
    return result;
}

G4LogicalVolume* slab(G4LogicalVolume* parent, G4Material* substance,
                      double lowM, double highM, const std::string& name) {
    auto* shape = new G4Box(name, 50. * km, 50. * km, 0.5 * (highM - lowM) * m);
    auto* volume = new G4LogicalVolume(shape, substance, name);
    new G4PVPlacement(nullptr, {0, 0, 0.5 * (lowM + highM) * m}, volume, name, parent, false, 0);
    return volume;
}

class Detector final : public G4VUserDetectorConstruction {
public:
    explicit Detector(Tallies& scores) : scores_(scores) {}

    G4VPhysicalVolume* Construct() override {
        auto* vacuum = G4NistManager::Instance()->FindOrBuildMaterial("G4_Galactic");
        auto* box = new G4Box("world", 100. * km, 100. * km, 80. * km);
        auto* world = new G4LogicalVolume(box, vacuum, "world");
        auto* root = new G4PVPlacement(nullptr, {}, world, "world", nullptr, false, 0);
        const auto& c = scores_.options;
        const auto& p = scores_.environment;

        auto* airParent = world;
        double airCentreM = 0;
        for (std::size_t i = 0; i < p.layers.size(); ++i) {
            const auto& layer = p.layers[i];
            const std::string id = "gas-" + std::to_string(i);
            auto* gas = material(id, layer.densityKgM3, p.gasFractions, &layer);
            auto* volume = slab(world, gas, layer.lowM, layer.highM, id);
            if (i == 0) {
                airParent = volume;
                airCentreM = (layer.lowM + layer.highM) / 2.;
                if (layer.highM <= c.planeM())
                    throw std::runtime_error("First atmospheric layer too thin for scoring plane");
            }
        }
        // One physical disk. Radial boundaries exist only in analysis, so
        // travelling from one ring to the next never creates an extra entry.
        auto* sheet = new G4Tubs("sheet", 0., c.radiusM * m, 0.5 * c.detectorMM * mm, 0., twopi);
        boundary_ = new G4LogicalVolume(sheet, airParent->GetMaterial(), "sheet");
        const double z = (0.5 * (c.planeM() + Options::bottomM) - airCentreM) * m;
        new G4PVPlacement(nullptr, {0, 0, z}, boundary_, "sheet", airParent, false, 0);

        ground_.clear();
        for (std::size_t j = 0; j < p.subsurface.size(); ++j) {
            const auto& layer = p.subsurface[j];
            const auto id = "soil-" + std::to_string(j);
            auto* mix = material(id, layer.material.densityKgM3, layer.material.fractions);
            auto* parent = slab(world, mix, -layer.bottomDepthM, -layer.topDepthM, id);
            const double centre = 0.5 * (layer.bottomDepthM + layer.topDepthM);
            for (const auto& section : scores_.sections) {
                if (section.layer != static_cast<int>(j)) continue;
                const auto name = id + "-slice-" + std::to_string(section.depth);
                const double half = 0.5 * (section.bottomM - section.topM) * m;
                const double position = (centre - 0.5 * (section.bottomM + section.topM)) * m;
                auto* disc = new G4Tubs(name, 0., c.radiusM * m, half, 0., twopi);
                auto* slice = new G4LogicalVolume(disc, mix, name);
                new G4PVPlacement(nullptr, {0, 0, position}, slice, name, parent, false, section.depth);
                const double width = c.radiusM * m / c.rings;
                auto* solid = new G4Tubs(name + "-ring", 0., width, half, 0., twopi);
                auto* ring = new G4LogicalVolume(solid, mix, name + "-ring");
                new G4PVReplica(name + "-replica", ring, slice, kRho, c.rings, width);
                ground_.push_back(ring);
            }
        }
        return root;
    }

    void ConstructSDandField() override {
        auto* manager = G4SDManager::GetSDMpointer();
        auto* surface = new Boundary(scores_);
        manager->AddNewDetector(surface);
        boundary_->SetSensitiveDetector(surface);
        if (!ground_.empty()) {
            auto* deposition = new Deposition(scores_);
            manager->AddNewDetector(deposition);
            for (auto* volume : ground_) volume->SetSensitiveDetector(deposition);
        }
    }

private:
    Tallies& scores_;
    G4LogicalVolume* boundary_{};
    std::vector<G4LogicalVolume*> ground_;
};

// Optional passive trace. No draws or changes to the transported tracks.
// With tracing disabled the run manager installs no stepping action.
class Trace final : public G4UserSteppingAction {
public:
    Trace(const Tallies& scores, Records& records) : scores_(scores), records_(records) {}
    void UserSteppingAction(const G4Step* step) override {
        if (scores_.completed >= scores_.options.traceEvents) return;
        const auto* track = step->GetTrack();
        const auto* particle = track->GetDefinition();
        if (particle != G4Neutron::Definition() && particle != G4Gamma::Definition()) return;
        if (!records_.acceptSegment()) return;
        const auto* pre = step->GetPreStepPoint();
        const auto* post = step->GetPostStepPoint();
        const auto* process = post->GetProcessDefinedStep();
        const auto* medium = pre->GetMaterial();
        auto metres = [](const G4ThreeVector& x) {
            return beam::Vec3{x.x() / m, x.y() / m, x.z() / m};
        };
        records_.segment(scores_.completed, track->GetTrackID(), track->GetParentID(),
                         particle == G4Gamma::Definition() ? Species::gamma : Species::neutron,
                         track->GetCurrentStepNumber(), metres(pre->GetPosition()),
                         metres(post->GetPosition()), pre->GetGlobalTime() / ns,
                         post->GetGlobalTime() / ns, pre->GetKineticEnergy() / MeV,
                         post->GetKineticEnergy() / MeV,
                         process ? process->GetProcessName() : G4String("unknown"),
                         medium ? medium->GetName() : G4String("unknown"));
    }

private:
    const Tallies& scores_;
    Records& records_;
};

class Source final : public G4VUserPrimaryGeneratorAction {
public:
    explicit Source(Tallies& scores) : scores_(scores), config_(scores.options) {
        if (!config_.lines.empty()) lines_.emplace(config_.lines);
    }

    void GeneratePrimaries(G4Event* event) override {
        scores_.begin();
        if (config_.source == "mixed") {
            // G4Poisson in Geant4 11.2 switches to a rounded normal above
            // 16. CLHEP's RandPoisson uses rejection across our mean range.
            auto* engine = G4Random::getTheEngine();
            const int neutrons = static_cast<int>(CLHEP::RandPoisson::shoot(engine, config_.meanNeutrons));
            const int gammas = static_cast<int>(CLHEP::RandPoisson::shoot(engine, config_.meanGammas));
            fire(event, Species::neutron, neutrons);
            fire(event, Species::gamma, gammas);
        } else {
            fire(event, config_.source == "neutron" ? Species::neutron : Species::gamma, 1);
        }
    }

private:
    double energy(Species species) const {
        if (lines_) return lines_->sample(G4UniformRand());
        if (config_.source != "mixed") return config_.energyMeV;
        if (species == Species::neutron)
            return maxwellMeV(config_.temperatureMeV, []{ return G4UniformRand(); });
        return G4UniformRand() < .95 ? 1.001 : .662;
    }

    void fire(G4Event* event, Species species, int count) {
        if (species == Species::neutron) gun_.SetParticleDefinition(G4Neutron::Definition());
        else gun_.SetParticleDefinition(G4Gamma::Definition());
        for (int i = 0; i < count; ++i) {
            // Keep every draw explicitly sequenced, including the position
            // and direction pairs. C++ function argument order is unspecified.
            const double energyMeV = energy(species);
            const double u = G4UniformRand();
            const double v = G4UniformRand();
            const auto pos = beam::position(config_.beam, config_.heightM, u, v);
            const double a = G4UniformRand();
            const double b = G4UniformRand();
            const auto dir = beam::direction(config_.beam, config_.direction, config_.coneDeg, a, b);
            scores_.emit(species, beam::intersects(pos, dir, config_.planeM(), config_.radiusM));
            gun_.SetParticleEnergy(energyMeV * MeV);
            gun_.SetParticlePosition({pos.x * m, pos.y * m, pos.z * m});
            gun_.SetParticleMomentumDirection({dir.x, dir.y, dir.z});
            gun_.GeneratePrimaryVertex(event);
        }
    }

    Tallies& scores_;
    const Options& config_;
    G4ParticleGun gun_{1};
    std::optional<beam::LineSpectrum> lines_;
};

class EventWriter final : public G4UserEventAction {
public:
    EventWriter(Tallies& scores, Records& records) : scores_(scores), records_(records) {}
    void EndOfEventAction(const G4Event* event) override {
        if (event->IsAborted()) throw std::runtime_error("Aborted event");
        scores_.end();
        records_.append(event->GetEventID());
    }
private:
    Tallies& scores_;
    Records& records_;
};
} // namespace

int transport(Tallies& scores, Records& records) {
    G4Random::setTheSeed(scores.options.seed);
    auto manager = std::make_unique<G4RunManager>();
    manager->SetUserInitialization(new Detector(scores));
    G4PhysListFactory factory;
    factory.SetVerbose(0);
    if (!factory.IsReferencePhysList(scores.options.physics))
        throw std::runtime_error("Unavailable physics list " + scores.options.physics);
    auto* physics = factory.GetReferencePhysList(scores.options.physics);
    if (!physics) throw std::runtime_error("Failed to create physics list");
    manager->SetUserInitialization(physics);
    manager->SetUserAction(new Source(scores));
    manager->SetUserAction(new EventWriter(scores, records));
    if (scores.options.traceEvents > 0) manager->SetUserAction(new Trace(scores, records));
    manager->Initialize();
    // A 1 MeV neutron takes about 72 us to traverse 1 km. The default
    // 10 us tracking limit of some lists would couple a physical arrival
    // to the number of layer interfaces crossed. Avoid a transport cutoff.
    auto* neutronProcesses = G4Neutron::Definition()->GetProcessManager();
    for (int i = 0; i < neutronProcesses->GetProcessListLength(); ++i) {
        auto* process = (*neutronProcesses->GetProcessList())[i];
        constexpr auto unlimited = std::numeric_limits<G4double>::max();
        if (auto* killer = dynamic_cast<G4NeutronKiller*>(process)) killer->SetTimeLimit(unlimited);
#if __has_include("G4NeutronGeneralProcess.hh")
        if (auto* general = dynamic_cast<G4NeutronGeneralProcess*>(process)) general->SetTimeLimit(unlimited);
#endif
    }
    manager->BeamOn(scores.options.events);
    return G4VERSION_NUMBER;
}
} // namespace planetary
