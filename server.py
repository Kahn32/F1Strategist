import json
import logging
import os
from pathlib import Path
from flask import Flask, jsonify, request
from flask_cors import CORS
from flask_socketio import SocketIO, emit
from pipeline import make_decision, train_stub
import glob
from auth import require_auth, authenticate_user, create_jwt_token, verify_driver_access
from database import save_prediction, save_telemetry, get_race_history, update_actual_decisions, create_session
import pandas as pd
from flask import Response
import uuid

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": "*"}})
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

# Global state for models and live buffer
DRIVER_MODELS = {}
TRACK_DB = {}  # Store track database
LIVE_BUFFER = []
SIM_INDEX = 0
CURRENT_SESSION = None  # Track current race session

# Driver codes for 2024 season
DRIVER_CODES = [
    "VER", "PER", "SAI", "LEC", "HAM", "RUS", "NOR", "PIA", 
    "ALO", "STR", "GAS", "OCO", "ALB", "SAR", "MAG", "HUL",
    "TSU", "RIC", "BOT", "ZHO", "BEA", "COL", "LAW"
]

def load_track_database():
    """Load the comprehensive F1 track database"""
    global TRACK_DB
    try:
        db_path = Path("data/f1_tracks_database_expanded.json")
        if db_path.exists():
            with open(db_path, 'r') as f:
                data = json.load(f)
                # Convert list to dict keyed by track_id for faster lookup
                TRACK_DB = {t['track_id']: t for t in data.get('tracks', [])}
            logger.info(f"Loaded {len(TRACK_DB)} tracks from database")
        else:
            logger.warning(f"Track database not found at {db_path}")
    except Exception as e:
        logger.error(f"Failed to load track database: {e}")

def load_driver_models():
    """Load all driver-specific models on startup"""
    global DRIVER_MODELS
    
    logger.info("Loading driver-specific models...")
    driver_dir = Path("artifacts/drivers")
    
    if not driver_dir.exists():
        logger.warning("No driver models found, loading base model only")
        base_path = Path("artifacts/base_model_2024.pkl")
        if base_path.exists():
            import pickle
            with open(base_path, 'rb') as f:
                DRIVER_MODELS["DEFAULT"] = pickle.load(f)
        return
    
    # Load each driver model
    import pickle
    loaded = 0
    for driver_code in DRIVER_CODES:
        model_path = driver_dir / f"model_{driver_code}_2024.pkl"
        if model_path.exists():
            try:
                with open(model_path, 'rb') as f:
                    DRIVER_MODELS[driver_code] = pickle.load(f)
                loaded += 1
            except Exception as e:
                logger.error(f"Failed to load {driver_code} model: {e}")
        else:
            logger.warning(f"Model not found for {driver_code}")
    
    # Load base model as fallback
    base_path = Path("artifacts/base_model_2024.pkl")
    if base_path.exists():
        with open(base_path, 'rb') as f:
            DRIVER_MODELS["DEFAULT"] = pickle.load(f)
    
    logger.info(f"Loaded {loaded} driver-specific models")

@app.route('/api/decision', methods=['GET'])
def get_decision():
    global SIM_INDEX
    try:
        # Check for query params
        driver = request.args.get('driver', 'VER')  # Default: Verstappen
        team = request.args.get('team')
        track_id = request.args.get('track_id')
        advance = request.args.get('advance') == '1'
        
        # Select driver-specific model
        model = DRIVER_MODELS.get(driver, DRIVER_MODELS.get("DEFAULT"))
        if model is None:
            return jsonify({"error": "No models loaded"}), 500
        
        # Get track data if available
        track_data = TRACK_DB.get(track_id.upper()) if track_id else None
        
        if LIVE_BUFFER:
            # Use the latest buffered point
            idx = len(LIVE_BUFFER) - 1
        else:
            # Simulation mode: Advance naturally through all samples
            total_samples = model.get("count", 100)
            
            if advance:
                SIM_INDEX = (SIM_INDEX + 1) % total_samples
            
            idx = SIM_INDEX
            
        decision = make_decision(model, idx=idx, driver_filter=driver, team_filter=team, track_data=track_data)
        
        # Add personalization flag
        decision["personalized"] = driver in DRIVER_MODELS
        decision["driver_model"] = driver if driver in DRIVER_MODELS else "DEFAULT"
        decision["track_context"] = track_data["track_name"] if track_data else "Generic"
        
        # Debug logging
        logger.info(f"[DEBUG] Driver={driver}, Track={decision['track_context']}, SIM_INDEX={SIM_INDEX}, idx={idx}, Call={decision['decision']['call']}")
        
        return jsonify(decision)
    except Exception as e:
        logger.error(f"Error generating decision: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500

@app.route('/api/reset', methods=['POST'])
def reset_simulation():
    """Reset the simulation index to 0"""
    global SIM_INDEX
    SIM_INDEX = 0
    logger.info("Simulation reset to index 0")
    return jsonify({"status": "ok", "sim_index": SIM_INDEX})

@app.route('/api/drivers', methods=['GET'])
def list_drivers():
    """List all available driver models"""
    available_drivers = []
    for driver_code in DRIVER_CODES:
        if driver_code in DRIVER_MODELS:
            model = DRIVER_MODELS[driver_code]
            available_drivers.append({
                "code": driver_code,
                "team": model.get("team", "Unknown"),
                "samples": model.get("count", 0)
            })
    
    return jsonify({
        "drivers": available_drivers,
        "total": len(available_drivers)
    })

@app.route('/api/tracks', methods=['GET'])
def list_tracks():
    """List all available tracks"""
    tracks = []
    for t_id, t_data in TRACK_DB.items():
        tracks.append({
            "id": t_id,
            "name": t_data.get("track_name"),
            "country": t_data.get("country"),
            "round": t_data.get("round")
        })
    # Sort by round
    tracks.sort(key=lambda x: x.get("round", 99))
    return jsonify({"tracks": tracks, "total": len(tracks)})

@app.route('/api/track/<track_id>', methods=['GET'])
def get_track(track_id):
    """Get full details for a specific track"""
    track = TRACK_DB.get(track_id.upper())
    if not track:
        return jsonify({"error": "Track not found"}), 404
    return jsonify(track)

@app.route('/api/telemetry', methods=['POST'])
def ingest_telemetry():
    """
    Ingest a live telemetry packet via REST.
    """
    try:
        data = request.json
        if not data:
            return jsonify({"error": "No data provided"}), 400
            
        logger.info(f"Received telemetry for {data.get('driver_id')}")
        
        LIVE_BUFFER.append(data)
        
        # Keep buffer small
        if len(LIVE_BUFFER) > 100:
            LIVE_BUFFER.pop(0)
            
        # Broadcast to WebSocket clients
        socketio.emit('telemetry_update', data, broadcast=True)
            
        return jsonify({"status": "ok", "buffer_size": len(LIVE_BUFFER)})
    except Exception as e:
        logger.error(f"Error ingesting telemetry: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500

# WebSocket event handlers
@socketio.on('connect')
def handle_connect():
    logger.info(f"Client connected: {request.sid}")
    emit('connected', {'status': 'success', 'message': 'Connected to F1 TDP-SA WebSocket'})

@socketio.on('disconnect')
def handle_disconnect():
    logger.info(f"Client disconnected: {request.sid}")

@socketio.on('telemetry_stream')
def handle_telemetry_stream(data):
    """
    Real-time telemetry stream via WebSocket.
    Teams send data at 10Hz.
    """
    try:
        logger.debug(f"WebSocket telemetry from {data.get('driver_id')}")
        
        # Add to buffer
        LIVE_BUFFER.append(data)
        if len(LIVE_BUFFER) > 100:
            LIVE_BUFFER.pop(0)
        
        # Select driver-specific model
        driver = data.get('driver_id', 'VER')
        model = DRIVER_MODELS.get(driver, DRIVER_MODELS.get("DEFAULT"))
        
        # Process with AI model
        idx = len(LIVE_BUFFER) - 1
        decision = make_decision(model, idx=idx, driver_filter=driver)
        
        # Send prediction back to client
        emit('prediction', decision, room=request.sid)
        
    except Exception as e:
        logger.error(f"Error processing WebSocket telemetry: {e}", exc_info=True)
        emit('error', {'message': str(e)}, room=request.sid)

@app.route('/health', methods=['GET'])
def health():
    return jsonify({
        "status": "healthy",
        "models_loaded": len(DRIVER_MODELS),
        "drivers": list(DRIVER_MODELS.keys()),
        "tracks_loaded": len(TRACK_DB)
    }), 200

# ============= NEW AUTH & PRODUCTION ENDPOINTS =============

@app.route('/api/login', methods=['POST'])
def login():
    """Team login endpoint"""
    data = request.json
    username = data.get('username')
    password = data.get('password')
    
    if not username or not password:
        return jsonify({"error": "Missing username or password"}), 400
    
    user_data = authenticate_user(username, password)
    
    if not user_data:
        return jsonify({"error": "Invalid credentials"}), 401
    
    token = create_jwt_token(username)
    
    return jsonify({
        "token": token,
        "team": user_data["team_code"],
        "team_name": user_data["team_name"],
        "drivers": user_data["drivers"]
    })

@app.route('/api/manual_telemetry', methods=['POST'])
@require_auth
def manual_telemetry():
    """
    Accept manual telemetry input from UI form
    """
    data = request.json
    driver = data.get('driver')
    team = request.user['team']
    
    # Verify team has access to this driver
    if not verify_driver_access(driver, request.user):
        return jsonify({"error": "Access denied to this driver"}), 403
    
    # Validate tire temps (60-150°C reasonable range)
    tire_temps = data.get('tire_temps', [])
    if not all(60 <= t <= 150 for t in tire_temps):
        return jsonify({"error": "Invalid tire temperatures (must be 60-150°C)"}), 400
    
    # Validate tire pressures (18-25 PSI reasonable range)
    tire_pressure = data.get('tire_pressure', [])
    if not all(18 <= p <= 25 for p in tire_pressure):
        return jsonify({"error": "Invalid tire pressures (must be 18-25 PSI)"}), 400
    
    # Save telemetry to database
    save_telemetry(
        team=team,
        driver=driver,
        lap=data.get('lap_number', 0),
        telemetry_data=data,
        session_id=CURRENT_SESSION
    )
    
    # Get prediction using the driver's model
    model = DRIVER_MODELS.get(driver, DRIVER_MODELS.get("DEFAULT"))
    if not model:
        return jsonify({"error": "No model available"}), 500
    
    # Use simulation index for manual input
    idx = data.get('lap_number', SIM_INDEX)
    decision = make_decision(model, idx=idx, driver_filter=driver, team_filter=team)
    
    # Save prediction
    save_prediction(
        team=team,
        driver=driver,
        lap=idx,
        prediction_data=decision,
        session_id=CURRENT_SESSION
    )
    
    return jsonify({
        "status": "accepted",
        "prediction": decision,
        "manual_input": True
    })

@app.route('/api/export_race', methods=['GET'])
@require_auth
def export_race():
    """Export race data as CSV or JSON"""
    format_type = request.args.get('format', 'csv')
    team = request.user['team']
    session_id = request.args.get('session_id')
    
    # Get race history
    history = get_race_history(team, session_id)
    
    if not history:
        return jsonify({"error": "No data found"}), 404
    
    if format_type == 'csv':
        df = pd.DataFrame(history)
        csv = df.to_csv(index=False)
        return Response(
            csv,
            mimetype='text/csv',
            headers={"Content-Disposition": "attachment;filename=race_export.csv"}
        )
    else:
        return jsonify(history)

@app.route('/api/post_race_analysis', methods=['POST'])
@require_auth
def post_race_analysis():
    """
    Accept actual decisions and calculate accuracy
    """
    data = request.json
    team = request.user['team']
    actual_decisions = data.get('actual_decisions', [])
    session_id = data.get('session_id')
    
    if not actual_decisions:
        return jsonify({"error": "No decisions provided"}), 400
    
    # Update database and calculate accuracy
    results = update_actual_decisions(team, actual_decisions, session_id)
    
    return jsonify({
        "accuracy": results['accuracy'],
        "correct_predictions": results['correct'],
        "total_decisions": results['total'],
        "details_saved": True
    })

@app.route('/api/start_session', methods=['POST'])
@require_auth
def start_session():
    """Start a new race session"""
    global CURRENT_SESSION
    
    data = request.json
    team = request.user['team']
    race_name = data.get('race_name', 'Unknown Race')
    
    CURRENT_SESSION = create_session(team, race_name)
    
    return jsonify({
        "session_id": CURRENT_SESSION,
        "race_name": race_name,
        "team": team
    })

@app.route('/api/history', methods=['GET'])
@require_auth
def get_history():
    """Get prediction history for team"""
    team = request.user['team']
    session_id = request.args.get('session_id')
    
    history = get_race_history(team, session_id)
    
    return jsonify({
        "predictions": history,
        "total": len(history)
    })

if __name__ == '__main__':
    # Load all driver models
    load_driver_models()
    # Load track database
    load_track_database()
    
    port = int(os.environ.get('PORT', 5002))
    logger.info(f"Starting server on port {port}")
    socketio.run(app, host='0.0.0.0', port=port, debug=False, allow_unsafe_werkzeug=True)
