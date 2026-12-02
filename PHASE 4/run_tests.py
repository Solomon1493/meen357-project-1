import csv
import numpy as np
from subfunctions_Phase4 import *
from define_experiment import *

chassis = ['steel', 'magnesium'] #carbon left out since it busts budget of 7.2M
motors = ['base', 'base_he', 'torque', 'torque_he', 'speed', 'speed_he']
batteries = ['LiFePO4', 'NiMH', 'NiCD', 'PbAcid-1', 'PbAcid-2', 'PbAcid-3']

#Lightest chassis that meets strength 40000 (strength = specific strength x mass)
#steel: 40000/100 = 400 kg, magnesium: 40000/250 = 160 kg -> 250 kg (lower bound)
chassis_mass = {'steel': 400.0, 'magnesium': 250.0}

max_cost = 7.2e6
tmax = 5000

planet = define_planet()
mission_events = define_mission_events()
experiment, end_event = experiment1()


def make_system(chassis, motor, battery, n_modules, x):
    #Builds a fresh edl_system with the given parts and design vector
    #x = [parachute diameter, wheel radius, chassis mass, d2, fuel mass]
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
    return edl_system


#PART 1: drive every combination on experiment1 and rank by rover time.
#Fast setup for everyone: biggest wheel, smallest gear, lightest chassis.
#Battery: fewest modules that cover the drive with 20% energy to spare.
sweep = []
for chassis in chassis:
    for motor in motors:
        for battery in batteries:
            x = [15.0, 0.7, chassis_mass[chassis], 0.05, 250.0]
            status = 'needs more than 40 modules'
            for n_modules in range(1, 41):
                edl_system = make_system(chassis, motor, battery, n_modules, x)
                rover = simulate_rover(edl_system['rover'], planet, experiment, end_event)
                distance = rover['telemetry']['distance_traveled']
                energy = rover['telemetry']['battery_energy']
                capacity = rover['power_subsys']['battery']['capacity']
                if distance < 999.999:
                    status = 'stalled'
                    break
                if energy * 1.2 <= capacity:
                    status = 'ok'
                    break

            cost = get_cost_edl(edl_system)
            if status == 'ok' and cost > max_cost:
                status = 'over cost'
            rover_time = rover['telemetry']['completion_time']
            sweep.append([chassis, motor, battery, n_modules, status, rover_time, energy, capacity, cost])
            print(f'{chassis:9s} {motor:9s} {battery:8s} x{n_modules:<2d} {status:12s} rover time = {rover_time:.1f} s')

with open('sweep_results.csv', 'w', newline='') as file:
    writer = csv.writer(file)
    writer.writerow(['chassis', 'motor', 'battery', 'n_modules', 'status', 'time_rover',
                     'energy_used', 'capacity', 'cost'])
    writer.writerows(sweep)

#Keep only the ones that work, fastest first
ok_rows = [row for row in sweep if row[4] == 'ok']
ok_rows.sort(key=lambda row: row[5])
finalists = ok_rows[:4]


#PART 2: for the 4 fastest, grid search parachute diameter and fuel mass (the landing).
#A point only counts if it lands AND 5 kg more fuel also lands, so we never pick a
#point right next to a crash.
d_values = np.arange(14.0, 19.01, 0.5)
fuel_values = np.arange(100.0, 290.01, 5.0)

with open('finalists.csv', 'w', newline='') as file:
    writer = csv.writer(file)
    writer.writerow(['rank', 'chassis', 'motor', 'battery', 'n_modules', 'D', 'r', 'm_chassis',
                     'd2', 'fuel', 'time_edl', 'time_rover', 'time_total', 'cost'])

    for rank, (chassis, motor, battery, n_modules, status, rover_time, energy, capacity, cost) in enumerate(finalists, start=1):
        best = None   #(edl time, D, fuel)
        for D in d_values:
            landed = []
            edl_time = []
            for fuel in fuel_values:
                x = [D, 0.7, chassis_mass[chassis], 0.05, fuel]
                edl_system = make_system(chassis, motor, battery, n_modules, x)
                t, _, edl_system = simulate_edl(edl_system, planet, mission_events, tmax, False)
                speed = edl_system.get('rover_touchdown_speed', 99)
                landed.append(edl_system['rover']['on_ground'] and abs(speed) <= 1.0)
                edl_time.append(t[-1])

            for k in range(len(fuel_values) - 1):
                if landed[k] and landed[k + 1]:
                    if best is None or edl_time[k] < best[0]:
                        best = (edl_time[k], D, fuel_values[k])

        edl_t, D, fuel = best
        x = [D, 0.7, chassis_mass[chassis], 0.05, fuel]
        cost = get_cost_edl(make_system(chassis, motor, battery, n_modules, x))
        writer.writerow([rank, chassis, motor, battery, n_modules, D, 0.7, chassis_mass[chassis],
                         0.05, fuel, edl_t, rover_time, edl_t + rover_time, cost])
        print(f'#{rank} {chassis}/{motor}/{battery} x{n_modules}: D = {D}, fuel = {fuel}, '
              f'total time = {edl_t + rover_time:.1f} s, cost = ${cost/1e6:.2f}M')

print('Done. Results saved to sweep_results.csv and finalists.csv')