#include "Geometry.hh"

#include "G4Box.hh"
#include "G4Gamma.hh"
#include "G4LogicalVolume.hh"
#include "G4Material.hh"
#include "G4Neutron.hh"
#include "G4NistManager.hh"
#include "G4PVPlacement.hh"
#include "G4PhysicalConstants.hh"
#include "G4SDManager.hh"
#include "G4Step.hh"
#include "G4Tubs.hh"
#include "G4VSensitiveDetector.hh"
#include <cmath>
#include <stdexcept>

namespace {
class Recorder final : public G4VSensitiveDetector {
public:
    Recorder(Event& event, bool soil)
        : G4VSensitiveDetector(soil ? "ground" : "air"), event_(event), soil_(soil) {}

    G4bool ProcessHits(G4Step* step, G4TouchableHistory*) override {
        if (soil_) {
            event_.joules += step->GetTotalEnergyDeposit() / joule;
            return true;
        }
        const auto* pre = step->GetPreStepPoint();
        if (pre->GetStepStatus() != fGeomBoundary) return false;
        const auto* track = step->GetTrack();
        const auto* particle = track->GetDefinition();
        Entries* entries = nullptr;
        if (particle == G4Neutron::Definition()) entries = &event_.neutrons;
        else if (particle == G4Gamma::Definition()) entries = &event_.gammas;
        else return false;
        entries->enter(track->GetTrackID(), track->GetParentID(), pre->GetKineticEnergy() / MeV,
                       pre->GetMomentumDirection().z(), track->GetMomentumDirection().z());
        return true;
    }

private:
    Event& event_;
    bool soil_;
};

G4Material* makeGas(bool earth, int layer) {
    auto* db = G4NistManager::Instance();
    const double z = (layer + 0.5) * km;
    const double scale = (earth ? 8.5 : 11.) * km;
    const double density = (earth ? 1.225 : 0.020) * std::exp(-z / scale) * kg / m3;
    const auto name = "gas-" + std::to_string(layer);
    if (earth) {
        auto* air = new G4Material(name, density, 3, kStateGas, 288.15 * kelvin, CLHEP::atmosphere);
        air->AddElement(db->FindOrBuildElement("N"), 0.755267);
        air->AddElement(db->FindOrBuildElement("O"), 0.231781);
        air->AddElement(db->FindOrBuildElement("Ar"), 0.012952);
        return air;
    }
    auto* co2 = new G4Material(name, density, 2, kStateGas, 210. * kelvin, 600. * pascal);
    co2->AddElement(db->FindOrBuildElement("C"), 1);
    co2->AddElement(db->FindOrBuildElement("O"), 2);
    return co2;
}

G4Material* soil(const std::string& body) {
    auto* db = G4NistManager::Instance();
    if (body == "earth") return db->FindOrBuildMaterial("G4_CONCRETE");
    if (body == "mars") return db->FindOrBuildMaterial("G4_SILICON_DIOXIDE");
    auto* regolith = new G4Material("regolith", 1.6 * g / cm3, 3);
    regolith->AddElement(db->FindOrBuildElement("Si"), 0.45);
    regolith->AddElement(db->FindOrBuildElement("O"), 0.42);
    regolith->AddElement(db->FindOrBuildElement("Fe"), 0.13);
    return regolith;
}

G4LogicalVolume* slab(G4LogicalVolume* parent, G4Material* material,
                      double halfHeight, double z, const std::string& name) {
    if (!material) throw std::runtime_error("Missing material for " + name);
    auto* shape = new G4Box(name, 50 * km, 50 * km, halfHeight);
    auto* logical = new G4LogicalVolume(shape, material, name);
    new G4PVPlacement(nullptr, {0, 0, z}, logical, name, parent, false, 0);
    return logical;
}

void placeRings(G4LogicalVolume* mother, double centre, double thickness,
                const std::string& name, std::vector<G4LogicalVolume*>& volumes) {
    const double width = model::radius / model::rings;
    for (int i = 0; i < model::rings; ++i) {
        const double low = width * i + (i == 0 ? 0 : 0.5 * um);
        const double high = width * (i + 1) - (i + 1 == model::rings ? 0 : 0.5 * um);
        const auto id = name + std::to_string(i);
        auto* tube = new G4Tubs(id, low, high, thickness / 2, 0, twopi);
        auto* volume = new G4LogicalVolume(tube, mother->GetMaterial(), id);
        new G4PVPlacement(nullptr, {0, 0, centre}, volume, id, mother, false, i);
        volumes.push_back(volume);
    }
}
}  // namespace

G4VPhysicalVolume* Geometry::Construct() {
    auto* vacuum = G4NistManager::Instance()->FindOrBuildMaterial("G4_Galactic");
    auto* box = new G4Box("world", 100 * km, 100 * km, 80 * km);
    auto* world = new G4LogicalVolume(box, vacuum, "world");
    auto* physical = new G4PVPlacement(nullptr, {}, world, "world", nullptr, false, 0);
    air_.clear();
    ground_.clear();
    auto* bottom = world;
    double centre = model::clearance + 0.5 * model::airThickness;
    if (body_ == "earth" || body_ == "mars") {
        for (int i = 0; i < 50; ++i) {
            auto* layer = slab(world, makeGas(body_ == "earth", i), 0.5 * km,
                               (i + 0.5) * km, "layer" + std::to_string(i));
            if (i == 0) bottom = layer;
        }
        centre -= 0.5 * km;
    }
    placeRings(bottom, centre, model::airThickness, "air", air_);
    if (body_ != "vacuum") {
        auto* ground = slab(world, soil(body_), 5 * m, -5 * m, "ground");
        const double depth = 5 * m - model::clearance - 0.5 * model::groundThickness;
        placeRings(ground, depth, model::groundThickness, "soil", ground_);
    }
    return physical;
}

void Geometry::ConstructSDandField() {
    auto* manager = G4SDManager::GetSDMpointer();
    auto attach = [&](const std::vector<G4LogicalVolume*>& volumes, bool ground) {
        if (volumes.empty()) return;
        auto* recorder = new Recorder(event_, ground);
        manager->AddNewDetector(recorder);
        for (auto* volume : volumes) volume->SetSensitiveDetector(recorder);
    };
    attach(air_, false);
    attach(ground_, true);
}
