import fastf1
import numpy as np
import pandas as pd
import pickle
from pathlib import Path
import logging
from collections import defaultdict

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Cache directory for FastF1
CACHE_DIR = Path("~/.fastf1_cache").expanduser()
CACHE_DIR.mkdir(exist_ok=True)
fastf1.Cache.enable_cache(CACHE_DIR)

DATA_OUTPUT_UNIFIED = Path("data/processed_data_2024.pkl")
DATA_OUTPUT_DRIVERS = Path("data/drivers")
DATA_OUTPUT_UNIFIED.parent.mkdir(exist_ok=True)
DATA_OUTPUT_DRIVERS.mkdir(exist_ok=True)

# Config - 2024 SEASON
SEASON = 2024
# Expanded race selection (high-deg + variety)
RACES = [
    'Bahrain', 'Saudi Arabia', 'Australia', 'Japan', 'China',
    'Miami', 'Emilia Romagna', 'Monaco', 'Spain', 'Canada',
    'Austria', 'Great Britain', 'Hungary', 'Belgium', 'Netherlands', 
    'Italy', 'Singapore', 'United States', 'Mexico', 'Brazil', 'Qatar'
]
WINDOW_SIZE = 15

def inject_nightmare(X_window, y_target):
    """Nightmare scenario injection"""
    cliff_factor = np.linspace(1.0, 1.5, WINDOW_SIZE)
    X_window[:, 0] = X_window[:, 0] * cliff_factor
    heat_spike = np.linspace(0, 40, WINDOW_SIZE)
    X_window[:, 2] = X_window[:, 2] + heat_spike
    y_target = y_target + 5.0
    return X_window, y_target

def calculate_stint_laps(driver_laps):
    """Calculate stint lap numbers based on pit stops"""
    stint_laps = np.zeros(len(driver_laps), dtype=int)
    current_stint_lap = 1
    
    for i in range(len(driver_laps)):
        stint_laps[i] = current_stint_lap
        if i < len(driver_laps) - 1:
            if pd.notna(driver_laps.iloc[i+1]['PitOutTime']):
                current_stint_lap = 1
            else:
                current_stint_lap += 1
        else:
            current_stint_lap += 1
    
    return stint_laps

def generate_realistic_temps(stint_lap, window_size):
    """Generate realistic tire temperatures"""
    base_temps = []
    for lap in stint_lap:
        if lap <= 5:
            base_temp = np.random.normal(85, 3)
        elif lap <= 15:
            base_temp = np.random.normal(98, 4)
        else:
            base_temp = np.random.normal(110, 5)
        base_temps.append(base_temp)
    return np.array(base_temps)

def generate_realistic_pressure(stint_lap, window_size):
    """Generate realistic tire pressures"""
    base_press = []
    for lap in stint_lap:
        if lap <= 5:
            base_p = np.random.normal(19.5, 0.3)
        elif lap <= 15:
            base_p = np.random.normal(20.5, 0.4)
        else:
            base_p = np.random.normal(21.5, 0.5)
        base_press.append(base_p)
    return np.array(base_press)

def process_race(race_name):
    logger.info(f"Processing {race_name}...")
    try:
        session = fastf1.get_session(SEASON, race_name, 'R')
        session.load(laps=True, telemetry=False, weather=False, messages=False)
    except Exception as e:
        logger.error(f"Failed to load {race_name}: {e}")
        return {}

    laps = session.laps
    laps = laps.pick_quicklaps()
    laps['LapTimeSeconds'] = laps['LapTime'].dt.total_seconds()
    laps = laps.dropna(subset=['LapTimeSeconds'])

    # Driver-specific storage
    driver_data = defaultdict(lambda: {
        'X': [], 'y': [], 'rival': [], 'pit': [], 'stint_lap': [], 'driver_code': None, 'team': None
    })

    for driver in laps['Driver'].unique():
        driver_laps = laps[laps['Driver'] == driver].sort_values('LapNumber').reset_index(drop=True)
        lt = driver_laps['LapTimeSeconds'].values
        pit_flags = driver_laps['PitInTime'].notna().values
        
        # Get team name (from first lap)
        team = driver_laps['Team'].iloc[0] if len(driver_laps) > 0 else "Unknown"
        
        stint_laps_arr = calculate_stint_laps(driver_laps)

        if len(lt) < 2:
            continue

        driver_code = str(driver)
        driver_data[driver_code]['driver_code'] = driver_code
        driver_data[driver_code]['team'] = team

        for i in range(1, len(lt)):
            window_start = max(0, i - WINDOW_SIZE)
            window_length = i - window_start
            
            window_lt = lt[window_start:i]
            window_stint_laps = stint_laps_arr[window_start:i]
            
            if window_length < WINDOW_SIZE:
                pad_length = WINDOW_SIZE - window_length
                window_lt = np.concatenate([np.full(pad_length, window_lt[0]), window_lt])
                window_stint_laps = np.concatenate([np.zeros(pad_length, dtype=int), window_stint_laps])
            
            temps = generate_realistic_temps(window_stint_laps, WINDOW_SIZE)
            press = generate_realistic_pressure(window_stint_laps, WINDOW_SIZE)
            
            target = lt[i]
            rival_delta = np.random.uniform(-0.5, 1.5)
            rival_val = target - rival_delta
            
            feat = np.stack([window_lt, window_stint_laps, temps, press], axis=1)
            
            driver_data[driver_code]['X'].append(feat)
            driver_data[driver_code]['y'].append(target)
            driver_data[driver_code]['rival'].append(rival_val)
            driver_data[driver_code]['pit'].append(pit_flags[i])
            driver_data[driver_code]['stint_lap'].append(stint_laps_arr[i])
            
            # Nightmares (reduced to 10% for cleaner data)
            if np.random.rand() < 0.10 and stint_laps_arr[i] > 10:
                feat_nightmare = feat.copy()
                target_nightmare = target
                feat_nightmare, target_nightmare = inject_nightmare(feat_nightmare, target_nightmare)
                
                driver_data[driver_code]['X'].append(feat_nightmare)
                driver_data[driver_code]['y'].append(target_nightmare)
                driver_data[driver_code]['rival'].append(rival_val)
                driver_data[driver_code]['pit'].append(True)
                driver_data[driver_code]['stint_lap'].append(25)

    return driver_data

def main():
    all_driver_data = defaultdict(lambda: {
        'X': [], 'y': [], 'rival': [], 'pit': [], 'stint_lap': [], 'driver_code': None, 'team': None
    })

    for race in RACES:
        race_data = process_race(race)
        
        # Merge race data into global driver data
        for driver_code, data in race_data.items():
            all_driver_data[driver_code]['X'].extend(data['X'])
            all_driver_data[driver_code]['y'].extend(data['y'])
            all_driver_data[driver_code]['rival'].extend(data['rival'])
            all_driver_data[driver_code]['pit'].extend(data['pit'])
            all_driver_data[driver_code]['stint_lap'].extend(data['stint_lap'])
            all_driver_data[driver_code]['driver_code'] = data['driver_code']
            all_driver_data[driver_code]['team'] = data['team']

    # Save unified dataset (all drivers combined)
    all_X, all_y, all_rival, all_pit, all_stint_lap = [], [], [], [], []
    
    for driver_code, data in all_driver_data.items():
        all_X.extend(data['X'])
        all_y.extend(data['y'])
        all_rival.extend(data['rival'])
        all_pit.extend(data['pit'])
        all_stint_lap.extend(data['stint_lap'])

    X_arr = np.array(all_X, dtype=np.float32)
    y_arr = np.array(all_y, dtype=np.float32)
    rival_arr = np.array(all_rival, dtype=np.float32)
    pit_arr = np.array(all_pit, dtype=bool)
    stint_lap_arr = np.array(all_stint_lap, dtype=int)

    logger.info(f"Unified dataset: X={X_arr.shape}, y={y_arr.shape}")
    
    unified_data = {
        "X": X_arr, "y": y_arr, "rival": rival_arr, 
        "pit": pit_arr, "stint_lap": stint_lap_arr
    }

    with open(DATA_OUTPUT_UNIFIED, "wb") as f:
        pickle.dump(unified_data, f)
    logger.info(f"Saved unified data to {DATA_OUTPUT_UNIFIED}")

    # Save per-driver datasets
    driver_count = 0
    for driver_code, data in all_driver_data.items():
        if len(data['X']) < 50:  # Skip drivers with <50 samples
            logger.warning(f"Skipping {driver_code}: only {len(data['X'])} samples")
            continue
            
        driver_dataset = {
            "X": np.array(data['X'], dtype=np.float32),
            "y": np.array(data['y'], dtype=np.float32),
            "rival": np.array(data['rival'], dtype=np.float32),
            "pit": np.array(data['pit'], dtype=bool),
            "stint_lap": np.array(data['stint_lap'], dtype=int),
            "driver_code": data['driver_code'],
            "team": data['team']
        }
        
        output_path = DATA_OUTPUT_DRIVERS / f"{driver_code}_2024.pkl"
        with open(output_path, "wb") as f:
            pickle.dump(driver_dataset, f)
        
        logger.info(f"Saved {driver_code} ({data['team']}): {len(data['X'])} samples")
        driver_count += 1

    logger.info(f"Saved {driver_count} driver-specific datasets")

if __name__ == "__main__":
    main()
