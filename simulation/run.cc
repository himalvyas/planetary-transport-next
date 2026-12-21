#include "Records.hh"
#include <iostream>

int main(int argc, char** argv) {
    try {
        if (argc == 2 && std::string(argv[1]) == "--help") {
            planetary::usage(std::cout);
            return 0;
        }
        const auto options = planetary::parse({argv + 1, argv + argc});
        const auto profile = environment::build(options.site);
        planetary::Tallies tallies(options, profile);
        planetary::startDirectory(options.out);
        planetary::Records records(tallies);
        const int version = planetary::transport(tallies, records);
        records.finish(version);
        std::cout << "Completed " << tallies.completed << " events in " << options.out << '\n';
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "planetary-run: " << error.what() << '\n';
        return 1;
    }
}
