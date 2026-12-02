import csv
import time
import numpy as np
from subfunctions_Phase4 import *
from define_experiment import *

#Best designs from the optimizer CSVs: (label, chassis, motor, battery, n_modules, x)
#x = [parachute diameter, wheel radius, chassis mass, d2, fuel mass]
DESIGNS = [
    ('COBYLA speed x12', 'magnesium', 'speed', 'NiMH',             12, [14.0058, 0.6843, 251.2103, 0.0501, 232.4361]),
    ('COBYLA speed_he x12',    'magnesium', 'speed_he', 'NiMH',    12, [14.769, 0.6977, 256.2928, 0.0503, 249.0985]),
    ('COBYLA NiMH x6', 'magnesium', 'speed_he', 'NiMH',             6, [14.769, 0.6977, 256.2928, 0.0503, 249.0985]),
]

planet = define_planet()

#Build different terrains to test
experiment, end_event = experiment1()
base_slopes = experiment['alpha_deg']
base_crr = experiment['Crr']

TERRAINS = [
    ('experiment1',    base_slopes,         base_crr),
    ('slopes x1.5',    base_slopes * 1.5,   base_crr),
    ('slopes x2',      base_slopes * 2,     base_crr),
    ('slopes x3',      base_slopes * 3,     base_crr),
    ('reversed',       base_slopes[::-1],   base_crr),
]
rng = np.random.default_rng(1)   #fixed seed so everyone gets the same random hills
for i in range(5):
    TERRAINS.append((f'random {i+1}', rng.uniform(-5, 15, len(base_slopes)), base_crr))

with open('terrain_results.csv', 'w', newline='') as file:
    writer = csv.writer(file)
    writer.writerow(['design', 'terrain', 'finished', 'time_rover', 'energy_used',
                     'capacity', 'battery_ok'])

    for label, chassis, motor, battery, n_modules, x in DESIGNS:
        for name, slopes, crr in TERRAINS:
            #Same design setup as opt_edl_sys.py
            edl_system = define_edl_system()
            edl_system = define_chassis(edl_system, chassis)
            edl_system = define_motor(edl_system, motor)
            edl_system = define_batt_pack(edl_system, battery, n_modules)
            edl_system = redefine_edl_system(edl_system)
            edl_system['parachute']['diameter'] = x[0]
            edl_system['rover']['wheel_assembly']['wheel']['radius'] = x[1]
            edl_system['rover']['chassis']['mass'] = x[2]
            edl_system['rover']['wheel_assembly']['speed_reducer']['diam_gear'] = x[3]
            edl_system['rocket']['initial_fuel_mass'] = x[4]
            edl_system['rocket']['fuel_mass'] = x[4]

            #Swaps in the new terrain
            experiment, end_event = experiment1()
            experiment['alpha_deg'] = slopes
            experiment['Crr'] = crr

            #Only simualting the drive (not landing)
            rover = simulate_rover(edl_system['rover'], planet, experiment, end_event)
            tel = rover['telemetry']
            capacity = rover['power_subsys']['battery']['capacity']
            finished = tel['distance_traveled'] >= end_event['max_distance'] - 1e-6
            battery_ok = tel['battery_energy'] <= capacity

            writer.writerow([label, name, finished, round(tel['completion_time'], 1),
                             round(tel['battery_energy']), round(capacity), battery_ok])
            print(f'{label:12s} {name:12s} finished = {finished}, '
                  f'rover time = {tel["completion_time"]:6.1f} s, '
                  f'battery used = {100 * tel["battery_energy"] / capacity:5.1f} %')

print('Done. Results saved to terrain_results.csv')