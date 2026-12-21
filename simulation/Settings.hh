#pragma once

#include "Beam.hh"
#include "Environment.hh"
#include <filesystem>
#include <iosfwd>
#include <string>
#include <vector>

namespace planetary {

struct Options {
    std::filesystem::path out;
    int events = 100;
    int traceEvents = 0;
    int traceLimit = 20000;
    int seed = 23013;
    std::string source = "gamma";
    double energyMeV = 1.;
    std::string lines;
    std::string direction = "isotropic";
    double coneDeg = 15.;
    double heightM = 1000.;
    double meanNeutrons = 24.;
    double meanGammas = 36.;
    double temperatureMeV = 1.3;
    std::string physics = "FTFP_BERT_HP";
    environment::Settings site;
    beam::Settings beam;
    double radiusM = 49000.;
    int rings = 50;
    double depthM = 0.02;
    int depthBins = 4;
    double energyMinMeV = 0.001;
    double energyMaxMeV = 20.;
    int energyBins = 80;
    double timeMaxNs = 100000.;
    int timeBins = 20;
    double detectorMM = 10.;
    static constexpr double bottomM = 0.001;
    double planeM() const { return bottomM + detectorMM / 1000.; }
};

Options parse(const std::vector<std::string>& args);
void usage(std::ostream& out);
void writeConfig(std::ostream& out, const Options& options);
void startDirectory(const std::filesystem::path& path);

}  // namespace planetary
