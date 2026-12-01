"""
opt_SLSQP.py

Runs one optimizer (SLSQP) on our best motor/battery/chassis combinations
from run_tests.py, starting from a few different points, and saves every
result to results_SLSQP.csv.

Built from the instructor's opt_edl_sys.py: same objective (obj_fun_time),
same constraints (constraints_edl_system), same bounds. Each teammate has a
copy of this file; the only differences are METHOD and run_optimizer().
"""
import csv
import time
import numpy as np
from scipy.optimize import minimize, differential_evolution, Bounds, NonlinearConstraint
from subfunctions_Phase4 import *
from define_experiment import *

METHOD = 'SLSQP'

# Combinations to optimize: (chassis, motor, battery, number of modules).
# Copied from finalists.csv, the output of run_tests.py.
CANDIDATES = [
    ('magnesium', 'speed',    'LiFePO4', 5),
    ('magnesium', 'speed',    'NiMH',    7),
    ('magnesium', 'speed_he', 'NiMH',    6),
]

# Starting points: [parachute diameter, wheel radius, chassis mass, d2, fuel mass].
# The first is the best grid point from run_tests.py. The others are spread
# across the bounds to check whether the optimizer finds the same answer.
STARTS = [
    [14.0, 0.70, 250.0, 0.050, 225.0],
    [17.0, 0.60, 400.0, 0.070, 200.0],
    [18.5, 0.40, 600.0, 0.100, 150.0],
]

# Bounds and constraint limits (same values as opt_edl_sys.py)
lower = np.array([14, 0.2, 250, 0.05, 100])
upper = np.array([19, 0.7, 800, 0.12, 290])
bounds = Bounds(lower, upper)
max_rover_velocity = -1
min_strength = 40000
max_cost = 7.2e6
tmax = 5000

planet = define_planet()
mission_events = define_mission_events()
experiment, end_event = experiment1()


def run_optimizer(obj_f, cons_f, x0):
    # The only part that differs between teammates' files.
    ineq_cons = {'type': 'ineq', 'fun': lambda x: -cons_f(x)}   # SLSQP wants >= 0
    return minimize(obj_f, x0, method='SLSQP', constraints=ineq_cons,
                    bounds=bounds, options={'maxiter': 50})


with open(f'results_{METHOD}.csv', 'w', newline='') as file:
    writer = csv.writer(file)
    writer.writerow(['method', 'chassis', 'motor', 'battery', 'n_modules', 'start',
                     'D', 'r', 'm_chassis', 'd2', 'fuel',
                     'time_total', 'feasible', 'n_evals', 'seconds'])

    for chassis, motor, battery, n_modules in CANDIDATES:
        # Build the system the same way opt_edl_sys.py does
        edl_system = define_edl_system()
        edl_system = define_chassis(edl_system, chassis)
        edl_system = define_motor(edl_system, motor)
        edl_system = define_batt_pack(edl_system, battery, n_modules)
        max_batt_energy_per_meter = edl_system['rover']['power_subsys']['battery']['capacity'] / 1000

        obj_f = lambda x: obj_fun_time(np.clip(x, lower, upper), edl_system, planet,
                                       mission_events, tmax, experiment, end_event)
        cons_f = lambda x: np.nan_to_num(
            constraints_edl_system(np.clip(x, lower, upper), edl_system, planet,
                                   mission_events, tmax, experiment, end_event,
                                   min_strength, max_rover_velocity, max_cost,
                                   max_batt_energy_per_meter), nan=10.0)

        for start_num, x0 in enumerate(STARTS, start=1):
            t0 = time.time()
            res = run_optimizer(obj_f, cons_f, np.array(x0))
            x_best = np.clip(res.x, lower, upper)
            feasible = np.max(cons_f(x_best)) <= 1e-6

            writer.writerow([METHOD, chassis, motor, battery, n_modules, start_num,
                             *np.round(x_best, 4), round(res.fun, 1), feasible,
                             res.nfev, round(time.time() - t0)])
            file.flush()   # save each row now, so a crash doesn't lose earlier results
            print(f'{chassis}/{motor}/{battery} x{n_modules}, start {start_num}: '
                  f'time = {res.fun:.1f} s, feasible = {feasible}, '
                  f'evals = {res.nfev}, {time.time() - t0:.0f} s')

print(f'Done. Results saved to results_{METHOD}.csv')
