"""
run_tests.py
Stage 1: screen every chassis x motor x battery combination at fast gearing,
         sizing the battery to the minimum module count. Ranked by ROVER time,
         because one fixed parachute/fuel setting is wrong for every rover mass.
Stage 2: for the top finalists, grid-search parachute diameter and fuel mass
         (the landing), keeping only points whose grid neighbours also land.
Outputs (next to this file): sweep_results.csv, finalists.csv
"""
import csv
import math
import os
import time as clock
import numpy as np
from subfunctions_Phase4 import *
from define_experiment import experiment1

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- settings
CHASSIS   = ['steel', 'magnesium']          # carbon can't meet the $7.2M cap
MOTORS    = ['base', 'base_he', 'torque', 'torque_he', 'speed', 'speed_he']
BATTERIES = ['LiFePO4', 'NiMH', 'NiCD', 'PbAcid-1', 'PbAcid-2', 'PbAcid-3']

MIN_STRENGTH  = 40000
MAX_COST      = 7.2e6
MAX_LAND_V    = 1.0     # [m/s]
ENERGY_MARGIN = 0.20    # battery sized for 20% more energy than experiment1 needs
MAX_MODULES   = 40

# [parachute D, wheel r, chassis mass, d2, fuel mass]; chassis mass set per material
X_BASE = [15.0, 0.7, None, 0.05, 250.0]

N_FINALISTS = 4
D_GRID    = np.arange(14.0, 19.0 + 1e-9, 0.5)     # 11 values
FUEL_GRID = np.arange(100.0, 290.0 + 1e-9, 5.0)   # 39 values

TMAX = 5000
SWEEP_FILE     = os.path.join(HERE, 'sweep_results.csv')
FINALISTS_FILE = os.path.join(HERE, 'finalists.csv')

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


def apply_x(edl, x):
    edl = redefine_edl_system(edl)
    edl['parachute']['diameter'] = x[0]
    edl['rover']['wheel_assembly']['wheel']['radius'] = x[1]
    edl['rover']['chassis']['mass'] = x[2]
    edl['rover']['wheel_assembly']['speed_reducer']['diam_gear'] = x[3]
    edl['rocket']['initial_fuel_mass'] = x[4]
    edl['rocket']['fuel_mass'] = x[4]
    return edl


def min_chassis_mass(chassis):
    """Lightest chassis that meets strength, within the 250-800 kg bounds."""
    ss = build_system(chassis, 'base', 'NiCD', 1)['rover']['chassis']['specific_strength']
    return max(250.0, MIN_STRENGTH / ss)


def rover_eval(edl, x):
    """Drive only. Rover time does not depend on parachute or fuel."""
    edl = apply_x(edl, x)
    edl['rover'] = simulate_rover(edl['rover'], planet, experiment, end_event)
    tel = edl['rover']['telemetry']
    return {
        'time_rover':  tel['completion_time'],
        'distance':    tel['distance_traveled'],
        'avg_v':       tel['distance_traveled'] / tel['completion_time'],
        'energy_used': tel['battery_energy'],
        'capacity':    edl['rover']['power_subsys']['battery']['capacity'],
        'strength':    x[2] * edl['rover']['chassis']['specific_strength'],
        'cost':        get_cost_edl(edl),   # approximate until D and fuel are tuned
    }


def landing_eval(edl, x):
    """Landing only. Returns (landed safely?, EDL time)."""
    edl = apply_x(edl, x)
    t_edl, _, edl = simulate_edl(edl, planet, mission_events, TMAX, False)
    v = edl.get('rover_touchdown_speed', np.nan)
    landed = bool(edl['rover']['on_ground']) and abs(v) <= MAX_LAND_V
    return landed, t_edl[-1]


def size_battery(chassis, motor, battery, x):
    """Smallest module count covering the drive (+ margin); iterate because modules add mass."""
    j_per_module = build_system(chassis, motor, battery, 1)['rover']['power_subsys']['battery']['capacity']
    n = 1
    for _ in range(5):
        r = rover_eval(build_system(chassis, motor, battery, n), x)
        if r['distance'] < end_event['max_distance'] - 1e-6:
            return n, r                      # stalls regardless of battery size
        n_needed = math.ceil(r['energy_used'] * (1 + ENERGY_MARGIN) / j_per_module)
        if n_needed > MAX_MODULES:
            return n_needed, None
        if n_needed == n:
            return n, r
        n = n_needed
    return n, rover_eval(build_system(chassis, motor, battery, n), x)


def tune_landing(chassis, motor, battery, n, x):
    """
    Grid over (D, fuel). A point counts only if it lands AND its four grid
    neighbours land too, so the pick is never one step from the failure edge.
    Returns (D, fuel, t_edl, n_landed_points) or None.
    """
    landed = np.zeros((len(D_GRID), len(FUEL_GRID)), dtype=bool)
    t_edl  = np.full((len(D_GRID), len(FUEL_GRID)), np.inf)
    for i, D in enumerate(D_GRID):
        for j, fuel in enumerate(FUEL_GRID):
            xx = [D, x[1], x[2], x[3], fuel]
            try:
                landed[i, j], t_edl[i, j] = landing_eval(build_system(chassis, motor, battery, n), xx)
            except Exception:
                landed[i, j] = False

    best = None
    for i in range(len(D_GRID)):
        for j in range(len(FUEL_GRID)):
            if not landed[i, j]:
                continue
            nbrs = [(i + di, j + dj) for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1))
                    if 0 <= i + di < len(D_GRID) and 0 <= j + dj < len(FUEL_GRID)]
            if all(landed[a, b] for a, b in nbrs) and (best is None or t_edl[i, j] < best[2]):
                best = (D_GRID[i], FUEL_GRID[j], t_edl[i, j])
    return None if best is None else (*best, int(landed.sum()))


def evaluate_full(chassis, motor, battery, n, x):
    """Landing + drive at the final x, to confirm everything together."""
    landed, t_edl = landing_eval(build_system(chassis, motor, battery, n), x)
    r = rover_eval(build_system(chassis, motor, battery, n), x)
    r.update({'landed': landed, 'time_edl': t_edl, 'time_total': t_edl + r['time_rover']})
    return r


# ---------------------------------------------------------------- stage 1: discrete screen
t_start = clock.time()
rows = []
for chassis in CHASSIS:
    x = list(X_BASE)
    x[2] = min_chassis_mass(chassis)
    for motor in MOTORS:
        for battery in BATTERIES:
            row = {'chassis': chassis, 'motor': motor, 'battery': battery,
                   'D': x[0], 'r': x[1], 'm_chassis': x[2], 'd2': x[3], 'fuel': x[4]}
            try:
                n, r = size_battery(chassis, motor, battery, x)
                row['n_modules'] = n
                if r is None:
                    row['status'] = f'needs >{MAX_MODULES} modules'
                else:
                    row.update(r)
                    fails = []
                    if r['distance'] < end_event['max_distance'] - 1e-6: fails.append('stalled')
                    if r['strength'] < MIN_STRENGTH:                     fails.append('strength')
                    if r['cost'] > MAX_COST:                             fails.append('cost')
                    if r['energy_used'] > r['capacity']:                 fails.append('battery')
                    row['status'] = 'ok' if not fails else 'fail: ' + ','.join(fails)
            except Exception as e:
                row['status'] = f'error: {e}'
            rows.append(row)
            print(f"{chassis:9s} {motor:9s} {battery:8s} n={row.get('n_modules', '-'):>3}  "
                  f"t_rover={row.get('time_rover', float('nan')):7.1f} s  {row['status']}")

sweep_fields = ['chassis', 'motor', 'battery', 'n_modules', 'status', 'time_rover',
                'avg_v', 'distance', 'energy_used', 'capacity', 'strength', 'cost',
                'D', 'r', 'm_chassis', 'd2', 'fuel']
with open(SWEEP_FILE, 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=sweep_fields, extrasaction='ignore')
    w.writeheader()
    w.writerows(rows)
print(f"\nStage 1 done in {clock.time() - t_start:.0f} s -> {SWEEP_FILE}")

# ---------------------------------------------------------------- stage 2: tune landing for finalists
ok = sorted([r for r in rows if r['status'] == 'ok'], key=lambda r: r['time_rover'])
finalists = []
for rank, row in enumerate(ok[:N_FINALISTS], start=1):
    c, m, b, n = row['chassis'], row['motor'], row['battery'], row['n_modules']
    x = [row['D'], row['r'], row['m_chassis'], row['d2'], row['fuel']]
    t0 = clock.time()
    tuned = tune_landing(c, m, b, n, x)
    if tuned is None:
        print(f"#{rank} {c}/{m}/{b} x{n}: no safe landing on the grid")
        continue
    D, fuel, _, n_landed = tuned
    x_final = [D, x[1], x[2], x[3], fuel]
    r = evaluate_full(c, m, b, n, x_final)
    finalists.append({'rank': rank, 'chassis': c, 'motor': m, 'battery': b, 'n_modules': n,
                      'D': D, 'r': x[1], 'm_chassis': x[2], 'd2': x[3], 'fuel': fuel,
                      'landed': r['landed'], 'time_edl': r['time_edl'],
                      'time_rover': r['time_rover'], 'time_total': r['time_total'],
                      'cost': r['cost'], 'energy_used': r['energy_used'],
                      'capacity': r['capacity'], 'grid_points_landed': n_landed})
    print(f"#{rank} {c}/{m}/{b} x{n}: D={D:.1f} fuel={fuel:.0f}  "
          f"edl={r['time_edl']:.1f}  rover={r['time_rover']:.1f}  total={r['time_total']:.1f} s  "
          f"${r['cost']/1e6:.2f}M  ({clock.time() - t0:.0f} s)")

with open(FINALISTS_FILE, 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(finalists[0].keys()) if finalists else ['rank'])
    w.writeheader()
    w.writerows(finalists)
print(f"\nAll done in {clock.time() - t_start:.0f} s -> {FINALISTS_FILE}")
