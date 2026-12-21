# End-to-end check for particle timing, trace limits and the neutron cut.
# Use a fresh child of the build tree, retaining it only if a check fails.
cmake_minimum_required(VERSION 3.16)
string(RANDOM LENGTH 16 ALPHABET 0123456789abcdef suffix)
set(output "${CMAKE_CURRENT_BINARY_DIR}/vacuum-${suffix}")
execute_process(
    COMMAND "${executable}" --out "${output}/" --body vacuum --physics FTFP_BERT
        --events 2 --seed 23013 --source neutron --energy-mev 1 --direction vertical
        --height-m 1000 --radius-m 100 --rings 1 --depth-bins 1
        --energy-min-mev 0.1 --energy-max-mev 1 --energy-bins 2
        --time-max-ns 10000 --time-bins 1 --trace-events 1 --trace-limit 2
    RESULT_VARIABLE status OUTPUT_QUIET)
if(NOT status EQUAL 0)
    message(FATAL_ERROR "Geant4 vacuum control failed with status ${status}")
endif()

file(READ "${output}/run.json" run)
if(NOT run MATCHES "\"segments\": 2, \"truncated\": true")
    message(FATAL_ERROR "The trace failed to saturate exactly at two steps")
endif()
file(STRINGS "${output}/tracks.csv" rows)
list(LENGTH rows count)
if(NOT count EQUAL 3)
    message(FATAL_ERROR "Expected two track segments and the header")
endif()

# t = (1000 - 0.011) m / (beta c) for a neutron of kinetic energy 1 MeV.
# The second step must cross the layer despite exceeding 10 microseconds.
list(GET rows 1 first)
list(GET rows 2 second)
string(REPLACE "," ";" first "${first}")
string(REPLACE "," ";" second "${second}")
list(GET first 12 arrival)
list(GET second 10 bottom)
if(arrival LESS 72350 OR arrival GREATER 72360 OR bottom LESS 0.00099 OR bottom GREATER 0.00101)
    message(FATAL_ERROR "Neutron time of flight or crossing position differs from the straight ray")
endif()

file(STRINGS "${output}/radial.csv" radial)
list(GET radial 1 entries)
if(NOT entries MATCHES "^neutron,down,0,0,100,[0-9.]+,2,2,0,0,0,2,2$")
    message(FATAL_ERROR "Expected two late downward primaries at the upper energy edge")
endif()
file(REMOVE_RECURSE "${output}")
