#pragma once

#include "G4VUserDetectorConstruction.hh"
#include "G4SystemOfUnits.hh"
#include "Scoring.hh"
#include <string>
#include <vector>
#include <utility>

class G4LogicalVolume;

namespace model {
inline constexpr int rings = 50;
inline constexpr double radius = 49.0 * km;
inline constexpr double height = 1.0 * km;
inline constexpr double clearance = 1.0 * mm;
inline constexpr double airThickness = 1.0 * cm;
inline constexpr double groundThickness = 2.0 * cm;
}

class Geometry final : public G4VUserDetectorConstruction {
public:
    Geometry(std::string body, Event& event) : body_(std::move(body)), event_(event) {}
    G4VPhysicalVolume* Construct() override;
    void ConstructSDandField() override;

private:
    std::string body_;
    Event& event_;
    std::vector<G4LogicalVolume*> air_, ground_;
};
