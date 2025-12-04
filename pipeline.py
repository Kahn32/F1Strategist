import json
import random
import pickle
import logging
from pathlib import Path
from typing import Dict, Any, Optional

import numpy as np
import torch
import fastf1

from config import settings
from models import (
  TCN,
  BiLSTM,
  GRU,
  DAE,
  Seq2SeqTransformer,
  HybridTemporalFusion,
  make_meta_classifier,
  make_cost_model,
  make_rule_ensemble,
)

logger = logging.getLogger(__name__)

ARTIFACTS_DIR = Path("artifacts")
MODEL_PATH = ARTIFACTS_DIR / "models.pkl"

def load_fastf1_batch(season=2023, round_num=1, driver=None, window=15):
  try:
    session = fastf1.get_session(season, round_num, 'R')
    session.load(laps=True, telemetry=False)
    laps = session.laps.pick_driver(driver) if driver else session.laps.pick_fastest()
    laps = laps.copy()
    laps['LapTimeSeconds'] = laps['LapTime'].dt.total_seconds()
    laps = laps[laps['LapTimeSeconds'].notna()]
    lt = laps['LapTimeSeconds'].values
    if len(lt) < window + 1:
      raise ValueError("Not enough laps")
    # Rival: use second-fastest driver if available
    rival_laps = session.laps.pick_quicklaps().groupby('Driver')['LapTime'].mean().sort_values()
    rival_driver = rival_laps.index[1] if len(rival_laps) > 1 else None
    rival_series = session.laps.pick_driver(rival_driver)['LapTime'].dt.total_seconds() if rival_driver else None
    rival_arr = rival_series.values[:len(lt)] if rival_series is not None else lt + np.random.randn(len(lt))*0.3
    rows = []
    targets = []
    rivals = []
    pit_flags = []
    driver_code = laps['Driver'].iloc[0]
    team = laps['Team'].iloc[0] if 'Team' in laps.columns else 'Unknown'
    for i in range(window, len(lt)):
      window_lt = lt[i-window:i]
      # temp/press placeholders
      temps = np.linspace(90, 105, window)
      presses = np.linspace(19.8, 21.0, window)
      feat = np.stack([
        window_lt,
        np.arange(window),        # stint lap proxy
        temps,
        presses
      ], axis=1)
      rows.append(feat)
      targets.append(lt[i])
      rivals.append(rival_arr[i] if i < len(rival_arr) else lt[i] + 0.2)
      pit_flags.append(bool(laps.iloc[i]['PitInTime'] or laps.iloc[i]['PitOutTime']))
    x = np.asarray(rows, dtype=np.float32)
    y = np.asarray(targets, dtype=np.float32)
    rival = np.asarray(rivals, dtype=np.float32)
    pit_flags = np.asarray(pit_flags, dtype=bool)
    return x, y, rival, pit_flags, driver_code, team
  except Exception:
    return None, None, None, None, None, None


def synthetic_batch(batch=32, timesteps=20, features=4):
  np.random.seed(settings.seed)
  x = np.random.randn(batch, timesteps, features).astype(np.float32)
  y = np.random.randn(batch).astype(np.float32) * 0.5 + 90  # lap times ~90s
  rival = y + np.random.randn(batch) * 0.3
  pit = np.zeros(batch, dtype=bool)
  driver_code = "SIM"
  team = "SIM"
  return x, y, rival, pit, driver_code, team


def train_stub(driver=None, force_retrain=False):
  if not force_retrain and MODEL_PATH.exists():
      try:
          logger.info(f"Loading models from {MODEL_PATH}")
          with open(MODEL_PATH, 'rb') as f:
              return pickle.load(f)
      except Exception as e:
          logger.warning(f"Failed to load models: {e}. Retraining.")

  device = torch.device('cpu')
  X, y, rival, pit_flags, driver_code, team = load_fastf1_batch(season=2023, round_num=1, driver=driver, window=settings.laps_window)
  if X is None:
    X, y, rival, pit_flags, driver_code, team = synthetic_batch(batch=32, timesteps=settings.laps_window, features=4)
  X_t = torch.tensor(X, dtype=torch.float32, device=device)

  tcn = TCN(input_dim=X.shape[2]).to(device)
  bilstm = BiLSTM(input_dim=X.shape[2]).to(device)
  gru = GRU(input_dim=X.shape[2]).to(device)
  dae = DAE(input_dim=X.shape[2]).to(device)
  seq = Seq2SeqTransformer(input_dim=X.shape[2]).to(device)
  fusion = HybridTemporalFusion(input_dim=X.shape[2]).to(device)

  # Forward passes (no real training to keep CPU quick)
  with torch.no_grad():
    lap_pred, degr_pred = tcn(X_t)
    life_pred, ctx = bilstm(X_t)
    thermo = gru(X_t)
    recon = dae(X_t[:, -1, :])
    seq_out = seq(X_t, X_t[:, :5, :])
    fusion_out = fusion(X_t)

  # Build meta features
  meta_feats = np.column_stack([
    lap_pred.cpu().numpy(),
    degr_pred.cpu().numpy(),
    life_pred.cpu().numpy(),
    thermo[:, 0].cpu().numpy(),  # temp
    thermo[:, 1].cpu().numpy(),  # pressure
    np.linalg.norm((X[:, -1, :] - recon.cpu().numpy()), axis=1),  # anomaly score
    seq_out[:, -1].cpu().numpy(),
    fusion_out[:, 0].cpu().numpy(),
    fusion_out[:, 1].cpu().numpy(),
  ])

  meta_labels = (y < 89.5).astype(int)  # dummy pit label
  meta_clf = make_meta_classifier()
  meta_clf.fit(meta_feats, meta_labels)

  cost_model = make_cost_model()
  cost_model.fit(meta_feats, y - rival)

  rule_model = make_rule_ensemble()
  rule_model.fit(meta_feats, meta_labels)

  models = {
    "tcn": tcn,
    "bilstm": bilstm,
    "gru": gru,
    "dae": dae,
    "seq": seq,
    "fusion": fusion,
    "meta": meta_clf,
    "cost": cost_model,
    "rules": rule_model,
    "ctx": ctx.cpu().numpy(),
    "lap_pred": lap_pred.cpu().numpy(),
    "degr_pred": degr_pred.cpu().numpy(),
    "life_pred": life_pred.cpu().numpy(),
    "thermo": thermo.cpu().numpy(),
    "anomaly": np.linalg.norm((X[:, -1, :] - recon.cpu().numpy()), axis=1),
    "seq_out": seq_out.cpu().numpy(),
    "fusion_out": fusion_out.cpu().numpy(),
    "y_true": y,
    "rival": rival,
    "count": len(y),
    "pit_flags": pit_flags,
    "driver": driver_code,
    "team": team,
  }
  
  # Save models
  ARTIFACTS_DIR.mkdir(exist_ok=True)
  with open(MODEL_PATH, 'wb') as f:
      pickle.dump(models, f)
  logger.info(f"Saved models to {MODEL_PATH}")
  
  return models

def calculate_shap_contribs(models: Dict[str, Any], idx: int) -> list:
  # Simple SHAP-like proxy (feature importances) with plain names
  names = [
    "Pace forecast",
    "Degradation",
    "Tire life %",
    "Tyre temp risk",
    "Pressure risk",
    "Anomaly score",
    "Window forecast",
    "Fusion pace",
    "Fusion life",
  ]
  meta_feats = np.column_stack([
    models["lap_pred"],
    models["degr_pred"],
    models["life_pred"],
    models["thermo"][:, 0],
    models["thermo"][:, 1],
    models["anomaly"],
    models["seq_out"][:, -1],
    models["fusion_out"][:, 0],
    models["fusion_out"][:, 1],
  ])
  
  # Sample-based contributions using pred_contribs for variation per lap
  booster = models["meta"].get_booster()
  import xgboost as xgb
  dmat = xgb.DMatrix(meta_feats[idx:idx+1, :])
  contribs = booster.predict(dmat, pred_contribs=True)[0][:-1]  # drop bias term
  
  shap_list = []
  for i, name in enumerate(names):
    shap_list.append({"feature": name, "importance": float(contribs[i])})
    
  # Normalize to positive scale for bars
  max_imp = max(abs(c["importance"]) for c in shap_list) or 1.0
  for c in shap_list:
    c["importance"] = abs(c["importance"]) / max_imp
    
  return shap_list

def make_decision(models: Dict[str, Any], idx: int = 0, pit_cooldown_laps: int = 6, max_stops: int = 3, driver_filter: Optional[str] = None, team_filter: Optional[str] = None, track_data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
  # Ensure idx is within bounds
  count = models.get("count", 1)
  idx = idx % count

  meta_feats = np.column_stack([
    models["lap_pred"],
    models["degr_pred"],
    models["life_pred"],
    models["thermo"][:, 0],
    models["thermo"][:, 1],
    models["anomaly"],
    models["seq_out"][:, -1],
    models["fusion_out"][:, 0],
    models["fusion_out"][:, 1],
  ])

  prob = float(models["meta"].predict_proba(meta_feats)[idx, 1])
  cost = float(models["cost"].predict(meta_feats)[idx])
  rule = int(models["rules"].predict(meta_feats)[idx])

  # Pit logic with cooldown and max stops
  pit_flags = models.get("pit_flags")
  last_pit = -999
  pit_count = 0
  if pit_flags is not None:
    for i, f in enumerate(pit_flags[:idx + 1]):
      if f:
        last_pit = i
        pit_count += 1

  # DE-NORMALIZATION FOR UI
  # Tire Life: Model 0.0-1.0 -> 0-100%
  raw_life = float(models["life_pred"][idx])
  tire_life_pct = min(100.0, max(0.0, raw_life * 100.0))
  
  # Temps: Model roughly 0.0-1.0 -> 80-120 C
  raw_temp_risk = float(models["thermo"][idx, 0])
  display_temp = 90.0 + (raw_temp_risk * 30.0)
  
  # Pressure: Model risk 0.0-1.0 -> 20-25 psi
  raw_press_risk = float(models["thermo"][idx, 1])
  display_pressure = 22.0 + (raw_press_risk * 3.0)

  # ==========================================
  # LEVEL 2: AI ENHANCEMENT (TRACK CONTEXT)
  # ==========================================
  track_warnings = []
  
  if track_data:
      # 1. Degradation Adjustment
      # Baseline rating is 5.0. Higher rating = faster deg = lower life.
      deg_rating = track_data.get('tire_wear', {}).get('degradation_rating', 5.0)
      
      # Formula: Each 1.0 rating above 5.0 reduces life by 10%
      # Example: Qatar (10.0) -> (10.0 - 5.0) * 0.1 = 0.5 reduction -> 50% life
      deg_factor = 1.0 - ((deg_rating - 5.0) * 0.1)
      deg_factor = max(0.3, min(1.5, deg_factor)) # Clamp between 0.3x and 1.5x
      
      original_life = tire_life_pct
      tire_life_pct = tire_life_pct * deg_factor
      
      if deg_rating > 7.0:
          track_warnings.append(f"High Degradation Track ({deg_rating}/10)")
      
      # 2. Stint Limit Enforcement
      # Check if track has mandatory stint limits (e.g. Qatar)
      strategy_info = track_data.get('strategy', {})
      mandatory_stops = strategy_info.get('mandatory_pit_stops', 0)
      
      # Simple heuristic: If mandatory stops > 1, force pit earlier
      if mandatory_stops > 1 and tire_life_pct < 40.0:
          prob = 0.95 # Force pit probability up
          track_warnings.append(f"Mandatory {mandatory_stops}-stop strategy")
          
      # 3. Weather / Temp Adjustment
      # If typical track temp is high, increase temp display
      typical_temp = track_data.get('weather_typical', {}).get('track_temp_c_avg', 35)
      if typical_temp > 45:
          display_temp += 5.0
          track_warnings.append("High Track Temp")

  # LOGIC REFINEMENT
  # 1. Raise threshold to 0.8 (was 0.6) to avoid paranoia
  # 2. Force STAY OUT if tires are healthy (> 60%)
  call = "PIT NOW" if (prob > 0.8 or rule == 1) else "STAY OUT"
  
  if tire_life_pct > 60.0:
      call = "STAY OUT"

  anomaly = bool(models["anomaly"][idx] > 1.5)

  if pit_count >= max_stops and not anomaly:
    call = "STAY OUT"
  if (idx - last_pit) < pit_cooldown_laps and not anomaly and last_pit > -999:
    call = "STAY OUT"

  window = "Next 1-3 laps" if call == "PIT NOW" else "Safe window"

  decision = {
    "decision": {
      "call": call,
      "confidence": round(prob * 100, 1),
      "window": window,
      "cost_of_error_seconds": round(abs(cost), 2),
    },
    "context": {
      "tire_life_pct": round(tire_life_pct, 1),
      "temp_forecast": round(display_temp, 1),
      "pressure_forecast": round(display_pressure, 2),
      "anomaly_flag": anomaly,
      "track_warnings": track_warnings
    },
    "forecasts": {
      "lap_time_pred": round(float(models["lap_pred"][idx]), 3),
      "degradation": round(float(models["degr_pred"][idx]), 4),
      "rival_delta": round(float(models["y_true"][idx] - models["rival"][idx]), 3) if models.get("rival") is not None else 0.0,
    },
    "explain": calculate_shap_contribs(models, idx),
    "meta": {
      "lap_index": idx,
      "total": models.get("count", 0),
      "driver": driver_filter or models.get("driver", "N/A"),
      "team": team_filter or models.get("team", "N/A"),
      "pit_count": pit_count,
      "last_pit_lap": last_pit if last_pit >= 0 else None,
      "track_context": track_data.get("track_name") if track_data else "Generic"
    }
  }
  return decision

def export_decision_json(path: Path):
  models = train_stub()
  decision = make_decision(models, idx=0)
  path.parent.mkdir(parents=True, exist_ok=True)
  path.write_text(json.dumps(decision, indent=2))
  print(f"[ok] wrote {path}")


if __name__ == "__main__":
  export_decision_json(Path("artifacts/decision.json"))
