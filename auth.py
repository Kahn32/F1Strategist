import jwt
from datetime import datetime, timedelta
from functools import wraps
from flask import request, jsonify
import hashlib
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Secret key for JWT (in production: use environment variable)
SECRET_KEY = "f1_tdp_sa_secret_key_change_in_production"

# Team credentials (in production: move to database with bcrypt)
# Passwords are SHA256 hashed (in production: use bcrypt)
TEAMS = {
    "mercedes": {
        "password": hashlib.sha256("merc2024".encode()).hexdigest(),
        "api_key": "merc_2024_key_abc123",
        "drivers": ["HAM", "RUS"],
        "team_code": "MER",
        "team_name": "Mercedes-AMG Petronas"
    },
    "ferrari": {
        "password": hashlib.sha256("ferr2024".encode()).hexdigest(),
        "api_key": "ferr_2024_key_xyz789",
        "drivers": ["LEC", "SAI"],
        "team_code": "FER",
        "team_name": "Scuderia Ferrari"
    },
    "redbull": {
        "password": hashlib.sha256("rbr2024".encode()).hexdigest(),
        "api_key": "rbr_2024_key_def456",
        "drivers": ["VER", "PER"],
        "team_code": "RBR",
        "team_name": "Oracle Red Bull Racing"
    },
    "mclaren": {
        "password": hashlib.sha256("mcl2024".encode()).hexdigest(),
        "api_key": "mcl_2024_key_ghi789",
        "drivers": ["NOR", "PIA"],
        "team_code": "MCL",
        "team_name": "McLaren F1 Team"
    },
    # Demo account for testing
    "demo": {
        "password": hashlib.sha256("demo".encode()).hexdigest(),
        "api_key": "demo_key_000",
        "drivers": ["VER", "HAM", "LEC", "SAI", "NOR"],  # Can access any driver
        "team_code": "DEMO",
        "team_name": "Demo Team"
    }
}

def create_jwt_token(username: str) -> str:
    """Generate JWT token for authenticated user"""
    payload = {
        "username": username,
        "team": TEAMS[username]["team_code"],
        "team_name": TEAMS[username]["team_name"],
        "drivers": TEAMS[username]["drivers"],
        "exp": datetime.utcnow() + timedelta(hours=24)
    }
    return jwt.encode(payload, SECRET_KEY, algorithm="HS256")

def verify_jwt_token(token: str) -> dict:
    """Verify JWT token and return payload"""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return payload
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None

def require_auth(f):
    """Decorator to protect routes with JWT authentication"""
    @wraps(f)
    def decorated(*args, **kwargs):
        # Check for JWT token in Authorization header
        auth_header = request.headers.get('Authorization')
        
        if not auth_header:
            return jsonify({"error": "Missing authorization header"}), 401
        
        # Extract token (format: "Bearer <token>")
        parts = auth_header.split()
        if len(parts) != 2 or parts[0].lower() != 'bearer':
            return jsonify({"error": "Invalid authorization header format"}), 401
        
        token = parts[1]
        payload = verify_jwt_token(token)
        
        if not payload:
            return jsonify({"error": "Invalid or expired token"}), 401
        
        # Attach user info to request
        request.user = payload
        
        return f(*args, **kwargs)
    
    return decorated

def verify_driver_access(driver: str, user_data: dict) -> bool:
    """Check if user's team has access to this driver"""
    allowed_drivers = user_data.get('drivers', [])
    return driver in allowed_drivers

def authenticate_user(username: str, password: str) -> dict:
    """Authenticate user credentials"""
    if username not in TEAMS:
        logger.warning(f"Login attempt for unknown user: {username}")
        return None
    
    # Hash password and compare
    password_hash = hashlib.sha256(password.encode()).hexdigest()
    
    if password_hash != TEAMS[username]['password']:
        logger.warning(f"Invalid password for user: {username}")
        return None
    
    logger.info(f"Successful login: {username}")
    return {
        "username": username,
        "team_code": TEAMS[username]["team_code"],
        "team_name": TEAMS[username]["team_name"],
        "drivers": TEAMS[username]["drivers"]
    }
