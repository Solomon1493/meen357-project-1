"""
sweep_discrete.py
Screen every chassis x motor x battery combination at one fixed set of
continuous variables, sizing the battery pack to the minimum module count
that covers the drive. One row per combination goes to sweep_results.csv.
"""
import csv
import math
import time as clock
import numpy as np
from subfunctions_Phase4 import *
from define_experiment import experiment1

# ---------------------------------------------------------------- settings
CHASSIS   = ['steel', 'magnesium']          # carbon can't meet the $7.2M cap
MOTORS    = ['base', 'base_he', 'torque', 'torque_he', 'speed', 'speed_he']
BATTERIES = ['LiFePO4', 'NiMH', 'NiCD', 'PbAcid-1', 'PbAcid-2', 'PbAcid-3']

MIN_STRENGTH  = 40000
MAX_COST      = 7.2e6
MAX_LAND_V    = 1.0     # [m/s]
ENERGY_MARGIN = 0.20    # size battery for 20% more energy than this terrain needs
MAX_MODULES   = 40      # give up on a battery type past this

# continuous variables held fixed for the screen:
# [parachute D, wheel r, chassis mass, d2, fuel mass]
X_BASE = [19.0, 0.55, None, 0.07, 250.0]   # chassis mass filled in per material

TMAX = 5000
OUT_FILE = 'sweep_results.csv'

planet = define_planet()
mission_events = define_mission_events()
experiment, end_event = experiment1()


# ---------------------------------------------------------------- helpers
def build_system(chassis, motor, battery, n_modules):
    """Fresh system every time: define_motor scales arrays in place."""
    edl = define_edl_system()
    edl = define_chassis(edl, chassis)
    edl = define_motor(edl, motor)
    edl = define_batt_pack(edl, battery, n_modules)
    return edl


def min_chassis_mass(chassis):
    """Lightest chassis that meets strength, within the 250-800 kg bounds."""
    ss = build_system(chassis, 'base', 'NiCD', 1)['rover']['chassis']['specific_strength']
    return max(250.0, MIN_STRENGTH / ss)


def evaluate(edl, x):
    """Run landing + drive once at design x. Returns a dict of results."""
    edl = redefine_edl_system(edl)
    edl['parachute']['diameter'] = x[0]
    edl['rover']['wheel_assembly']['wheel']['radius'] = x[1]
    edl['rover']['chassis']['mass'] = x[2]
    edl['rover']['wheel_assembly']['speed_reducer']['diam_gear'] = x[3]
    edl['rocket']['initial_fuel_mass'] = x[4]
    edl['rocket']['fuel_mass'] = x[4]

    t_edl, _, edl = simulate_edl(edl, planet, mission_events, TMAX, False)
    touchdown_v = edl.get('rover_touchdown_speed', np.nan)
    landed = edl['rover']['on_ground'] and abs(touchdown_v) <= MAX_LAND_V

    edl['rover'] = simulate_rover(edl['rover'], planet, experiment, end_event)
    tel = edl['rover']['telemetry']

    return {
        'landed':       landed,
        'touchdown_v':  touchdown_v,
        'time_edl':     t_edl[-1],
        'time_rover':   tel['completion_time'],
        'time_total':   t_edl[-1] + tel['completion_time'],
        'distance':     tel['distance_traveled'],
        'avg_v':        tel['distance_traveled'] / tel['completion_time'],
        'energy_used':  tel['battery_energy'],
        'energy_per_m': tel['energy_per_distance'],
        'capacity':     edl['rover']['power_subsys']['battery']['capacity'],
        'cost':         get_cost_edl(edl),
        'strength':     x[2] * edl['rover']['chassis']['specific_strength'],
    }


def size_battery(chassis, motor, battery, x):
    """
    Smallest module count whose capacity covers the drive (+ margin).
    Energy use depends on rover mass, which depends on module count, so
    guess -> simulate -> resize, until the count stops changing.
    """
    j_per_module = build_system(chassis, motor, battery, 1)['rover']['power_subsys']['battery']['capacity']
    n = 1
    for _ in range(5):
        r = evaluate(build_system(chassis, motor, battery, n), x)
        if r['distance'] < end_event['max_distance'] - 1e-6:
            return n, r                     # stalls regardless of battery size
        n_needed = math.ceil(r['energy_used'] * (1 + ENERGY_MARGIN) / j_per_module)
        if n_needed > MAX_MODULES:
            return n_needed, None           # battery type isn't practical
        if n_needed == n:
            return n, r                     # converged
        n = n_needed
    return n, evaluate(build_system(chassis, motor, battery, n), x)


# ---------------------------------------------------------------- main loop
rows = []
t_start = clock.time()

for chassis in CHASSIS:
    x = list(X_BASE)
    x[2] = min_chassis_mass(chassis)

    for motor in MOTORS:
        for battery in BATTERIES:
            row = {'chassis': chassis, 'motor': motor, 'battery': battery,
                   'r': x[1], 'd2': x[3], 'm_chassis': x[2]}
            try:
                n, r = size_battery(chassis, motor, battery, x)
                row['n_modules'] = n
                if r is None:
                    row['status'] = f'needs >{MAX_MODULES} modules'
                else:
                    row.update(r)
                    fails = []
                    if not r['landed']:                           fails.append('landing')
                    if r['distance'] < end_event['max_distance']: fails.append('stalled')
                    if r['strength'] < MIN_STRENGTH:              fails.append('strength')
                    if r['cost'] > MAX_COST:                      fails.append('cost')
                    if r['energy_used'] > r['capacity']:          fails.append('battery')
                    row['status'] = 'ok' if not fails else 'fail: ' + ','.join(fails)
            except Exception as e:                                # keep the sweep alive
                row['status'] = f'error: {e}'

            rows.append(row)
            print(f"{chassis:9s} {motor:9s} {battery:8s} "
                  f"n={row.get('n_modules', '-'):>3}  "
                  f"t={row.get('time_total', float('nan')):8.1f} s  "
                  f"cost=${row.get('cost', float('nan'))/1e6:5.2f}M  {row['status']}")

# ---------------------------------------------------------------- save + summary
fields = ['chassis', 'motor', 'battery', 'n_modules', 'status', 'time_total',
          'time_edl', 'time_rover', 'avg_v', 'distance', 'cost', 'energy_used',
          'capacity', 'energy_per_m', 'strength', 'touchdown_v', 'landed',
          'r', 'd2', 'm_chassis']
with open(OUT_FILE, 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
    w.writeheader()
    w.writerows(rows)

ok = sorted([r for r in rows if r['status'] == 'ok'], key=lambda r: r['time_total'])
print(f"\n{len(ok)}/{len(rows)} feasible, {clock.time() - t_start:.0f} s elapsed. Fastest:")
for r in ok[:8]:
    print(f"  {r['time_total']:8.1f} s  ${r['cost']/1e6:5.2f}M  "
          f"{r['chassis']}/{r['motor']}/{r['battery']} x{r['n_modules']}")