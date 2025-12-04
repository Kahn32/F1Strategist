import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim
import pickle
import logging
from pathlib import Path
import copy

# Import existing models
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from models import (
    TCN, BiLSTM, GRU, DAE, Seq2SeqTransformer, HybridTemporalFusion,
    make_meta_classifier, make_cost_model, make_rule_ensemble
)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Paths
BASE_MODEL_PATH = Path("artifacts/base_model_2024.pkl")
DRIVER_DATA_DIR = Path("data/drivers")
OUTPUT_DIR = Path("artifacts/drivers")
OUTPUT_DIR.mkdir(exist_ok=True)

# Fine-tuning hyperparameters
FINETUNE_EPOCHS = 30  # Fewer epochs for fine-tuning
BATCH_SIZE = 16  # Smaller batches for limited data
LR = 0.0001  # Lower learning rate for fine-tuning

def clone_model(model):
    """Create a deep copy of a PyTorch model"""
    return copy.deepcopy(model)

def finetune_driver(driver_code, base_models, driver_data_path):
    """Fine-tune base model for a specific driver"""
    logger.info(f"Fine-tuning for {driver_code}...")
    
    # Load driver-specific data
    with open(driver_data_path, "rb") as f:
        data = pickle.load(f)
    
    X = torch.tensor(data["X"], dtype=torch.float32)
    y = torch.tensor(data["y"], dtype=torch.float32)
    stint_laps = data["stint_lap"]
    
    driver_team = data.get("team", "Unknown")
    num_samples = len(X)
    
    logger.info(f"  Team: {driver_team}, Samples: {num_samples}")
    
    if num_samples < 50:
        logger.warning(f"  Skipping {driver_code}: insufficient data ({num_samples} samples)")
        return None
    
    device = torch.device('cpu')
    
    # Clone base models
    tcn = clone_model(base_models["tcn"]).to(device)
    bilstm = clone_model(base_models["bilstm"]).to(device)
    gru = clone_model(base_models["gru"]).to(device)
    dae = clone_model(base_models["dae"]).to(device)
    seq = clone_model(base_models["seq"]).to(device)
    fusion = clone_model(base_models["fusion"]).to(device)
    
    # Optimizer with lower learning rate
    all_params = (
        list(tcn.parameters()) +
        list(bilstm.parameters()) +
        list(gru.parameters()) +
        list(dae.parameters()) +
        list(seq.parameters()) +
        list(fusion.parameters())
    )
    
    optimizer = optim.Adam(all_params, lr=LR)
    criterion = nn.MSELoss()
    
    # Fine-tuning loop
    num_batches = len(X) // BATCH_SIZE + (1 if len(X) % BATCH_SIZE else 0)
    
    for epoch in range(FINETUNE_EPOCHS):
        epoch_loss = 0.0
        
        for batch_idx in range(num_batches):
            start_idx = batch_idx * BATCH_SIZE
            end_idx = min(start_idx + BATCH_SIZE, len(X))
            
            batch_X = X[start_idx:end_idx].to(device)
            batch_y = y[start_idx:end_idx].to(device)
            batch_stint_laps = stint_laps[start_idx:end_idx]
            
            optimizer.zero_grad()

            # Forward passes
            lap_pred, degr_pred = tcn(batch_X)
            life_pred, _ = bilstm(batch_X)
            thermo = gru(batch_X)
            recon = dae(batch_X[:, -1, :])
            seq_out = seq(batch_X, batch_X[:, :5, :])
            fusion_out = fusion(batch_X)
            
            # Realistic targets
            stint_lap_tensor = torch.tensor(batch_stint_laps, dtype=torch.float32, device=device)
            target_life = torch.clamp(1.0 - (stint_lap_tensor / 30.0), 0.0, 1.0).unsqueeze(1)
            target_degr = (stint_lap_tensor * 0.01).unsqueeze(1)
            
            current_temp = batch_X[:, -1, 2]
            current_press = batch_X[:, -1, 3]
            target_temp_risk = torch.clamp((current_temp - 90) / 30.0, 0.0, 1.0).unsqueeze(1)
            target_press_risk = torch.clamp((current_press - 20) / 5.0, 0.0, 1.0).unsqueeze(1)
            target_thermo = torch.cat([target_temp_risk, target_press_risk], dim=1)
            
            # Combined loss
            loss = criterion(lap_pred, batch_y.unsqueeze(1) if batch_y.ndim==1 else batch_y) + \
                   criterion(life_pred, target_life) + \
                   criterion(degr_pred, target_degr) + \
                   criterion(thermo, target_thermo) + \
                   criterion(recon, batch_X[:, -1, :])
                   
            loss.backward()
            optimizer.step()
            epoch_loss += loss.item()
        
        avg_loss = epoch_loss / num_batches
        if (epoch + 1) % 10 == 0:
            logger.info(f"  Epoch {epoch+1}/{FINETUNE_EPOCHS} - Loss: {avg_loss:.4f}")
    
    # Extract features for meta-learner
    with torch.no_grad():
        lap_pred, degr_pred = tcn(X.to(device))
        life_pred, ctx = bilstm(X.to(device))
        thermo = gru(X.to(device))
        recon = dae(X[:, -1, :].to(device))
        seq_out = seq(X.to(device), X[:, :5, :].to(device))
        fusion_out = fusion(X.to(device))
    
    meta_feats = np.column_stack([
        lap_pred.cpu().numpy(),
        degr_pred.cpu().numpy(),
        life_pred.cpu().numpy(),
        thermo[:, 0].cpu().numpy(),
        thermo[:, 1].cpu().numpy(),
        np.linalg.norm((X[:, -1, :].numpy() - recon.cpu().numpy()), axis=1),
        seq_out[:, -1].cpu().numpy(),
        fusion_out[:, 0].cpu().numpy(),
        fusion_out[:, 1].cpu().numpy(),
    ])
    
    meta_labels = data["pit"].astype(int)
    rival = data["rival"]
    
    # Train meta models
    meta_clf = make_meta_classifier()
    meta_clf.fit(meta_feats, meta_labels)
    
    cost_model = make_cost_model()
    cost_model.fit(meta_feats, y.numpy() - rival)
    
    rule_model = make_rule_ensemble()
    rule_model.fit(meta_feats, meta_labels)
    
    # Save driver-specific model
    driver_model = {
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
        "anomaly": np.linalg.norm((X[:, -1, :].numpy() - recon.cpu().numpy()), axis=1),
        "seq_out": seq_out.cpu().numpy(),
        "fusion_out": fusion_out.cpu().numpy(),
        "y_true": y.numpy(),
        "rival": rival,
        "count": len(y),
        "pit_flags": data["pit"],
        "driver": driver_code,
        "team": driver_team,
    }
    
    output_path = OUTPUT_DIR / f"model_{driver_code}_2024.pkl"
    with open(output_path, 'wb') as f:
        pickle.dump(driver_model, f)
    
    logger.info(f"  Saved to {output_path}")
    return driver_code

def main():
    logger.info("Loading base model...")
    with open(BASE_MODEL_PATH, "rb") as f:
        base_models = pickle.load(f)
    
    # Find all driver datasets
    driver_files = list(DRIVER_DATA_DIR.glob("*_2024.pkl"))
    logger.info(f"Found {len(driver_files)} driver datasets")
    
    successful = 0
    skipped = 0
    
    for driver_file in sorted(driver_files):
        driver_code = driver_file.stem.replace("_2024", "")
        
        try:
            result = finetune_driver(driver_code, base_models, driver_file)
            if result:
                successful += 1
            else:
                skipped += 1
        except Exception as e:
            logger.error(f"Error fine-tuning {driver_code}: {e}", exc_info=True)
            skipped += 1
    
    logger.info(f"\nFine-tuning complete: {successful} successful, {skipped} skipped")
    logger.info(f"Driver models saved to {OUTPUT_DIR}")

if __name__ == "__main__":
    main()
