import sqlite3
from datetime import datetime
import json
from pathlib import Path
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DB_PATH = Path("race_data.db")

def init_db():
    """Create tables if they don't exist"""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    # Predictions table
    c.execute('''
        CREATE TABLE IF NOT EXISTS predictions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            team TEXT NOT NULL,
            driver TEXT NOT NULL,
            lap_number INTEGER,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            tire_life_pct REAL,
            recommendation TEXT,
            confidence REAL,
            actual_decision TEXT,
            correct BOOLEAN,
            session_id TEXT
        )
    ''')
    
    # Telemetry table
    c.execute('''
        CREATE TABLE IF NOT EXISTS telemetry (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            team TEXT NOT NULL,
            driver TEXT NOT NULL,
            lap_number INTEGER,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            tire_temps TEXT,
            tire_pressure TEXT,
            lap_time REAL,
            session_id TEXT
        )
    ''')
    
    # Sessions table (track race sessions)
    c.execute('''
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            team TEXT NOT NULL,
            race_name TEXT,
            start_time DATETIME DEFAULT CURRENT_TIMESTAMP,
            end_time DATETIME,
            total_laps INTEGER,
            accuracy REAL
        )
    ''')
    
    conn.commit()
    conn.close()
    logger.info("Database initialized successfully")

def save_prediction(team: str, driver: str, lap: int, prediction_data: dict, session_id: str = None):
    """Save prediction to database"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        
        c.execute('''
            INSERT INTO predictions 
            (team, driver, lap_number, tire_life_pct, recommendation, confidence, session_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (
            team,
            driver,
            lap,
            prediction_data.get('context', {}).get('tire_life_pct'),
            prediction_data.get('decision', {}).get('call'),
            prediction_data.get('decision', {}).get('confidence'),
            session_id
        ))
        
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        logger.error(f"Error saving prediction: {e}")
        return False

def save_telemetry(team: str, driver: str, lap: int, telemetry_data: dict, session_id: str = None):
    """Save telemetry data to database"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        
        c.execute('''
            INSERT INTO telemetry 
            (team, driver, lap_number, tire_temps, tire_pressure, lap_time, session_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (
            team,
            driver,
            lap,
            json.dumps(telemetry_data.get('tire_temps', [])),
            json.dumps(telemetry_data.get('tire_pressure', [])),
            telemetry_data.get('lap_time'),
            session_id
        ))
        
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        logger.error(f"Error saving telemetry: {e}")
        return False

def get_race_history(team: str, session_id: str = None):
    """Get all predictions for a team/session"""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    if session_id:
        c.execute('''
            SELECT lap_number, driver, timestamp, tire_life_pct, 
                   recommendation, confidence, actual_decision, correct
            FROM predictions 
            WHERE team = ? AND session_id = ?
            ORDER BY lap_number
        ''', (team, session_id))
    else:
        c.execute('''
            SELECT lap_number, driver, timestamp, tire_life_pct, 
                   recommendation, confidence, actual_decision, correct
            FROM predictions 
            WHERE team = ?
            ORDER BY timestamp DESC
            LIMIT 100
        ''', (team,))
    
    rows = c.fetchall()
    conn.close()
    
    return [
        {
            'lap': row[0],
            'driver': row[1],
            'timestamp': row[2],
            'tire_life_pct': row[3],
            'recommendation': row[4],
            'confidence': row[5],
            'actual_decision': row[6],
            'correct': row[7]
        }
        for row in rows
    ]

def update_actual_decisions(team: str, actual_decisions: list, session_id: str = None):
    """Update predictions with actual decisions and calculate accuracy"""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    correct_count = 0
    total_count = 0
    
    for actual in actual_decisions:
        lap = actual['lap']
        decision = actual['decision']
        
        # Get prediction for this lap
        query = 'SELECT recommendation FROM predictions WHERE team = ? AND lap_number = ?'
        params = [team, lap]
        
        if session_id:
            query += ' AND session_id = ?'
            params.append(session_id)
        
        c.execute(query, params)
        result = c.fetchone()
        
        if result:
            predicted = result[0]
            correct = (predicted == decision)
            correct_count += correct
            total_count += 1
            
            # Update database
            update_query = '''
                UPDATE predictions 
                SET actual_decision = ?, correct = ?
                WHERE team = ? AND lap_number = ?
            '''
            update_params = [decision, correct, team, lap]
            
            if session_id:
                update_query += ' AND session_id = ?'
                update_params.append(session_id)
            
            c.execute(update_query, update_params)
    
    conn.commit()
    conn.close()
    
    accuracy = (correct_count / total_count * 100) if total_count > 0 else 0
    
    return {
        'accuracy': round(accuracy, 1),
        'correct': correct_count,
        'total': total_count
    }

def create_session(team: str, race_name: str):
    """Create a new race session"""
    import uuid
    session_id = str(uuid.uuid4())
    
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    c.execute('''
        INSERT INTO sessions (id, team, race_name)
        VALUES (?, ?, ?)
    ''', (session_id, team, race_name))
    
    conn.commit()
    conn.close()
    
    return session_id

# Initialize database on import
init_db()
