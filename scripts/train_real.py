import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim
import pickle
import logging
from pathlib import Path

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
DATA_PATH = Path("data/processed_data_2024.pkl")
MODEL_OUTPUT = Path("artifacts/base_model_2024.pkl")
MODEL_OUTPUT.parent.mkdir(exist_ok=True)

# Hyperparameters
EPOCHS = 5
BATCH_SIZE = 32
LR = 0.001

def main():
    logger.info("Loading data...")
    with open(DATA_PATH, "rb") as f:
        data = pickle.load(f)
    
    X = torch.tensor(data["X"], dtype=torch.float32)
    y = torch.tensor(data["y"], dtype=torch.float32)
    rival = data["rival"]
    pit_flags = data["pit"]
    stint_laps = data["stint_lap"]  # NEW: Real stint lap numbers
    
    logger.info("Initializing models...")
    device = torch.device('cpu')
    input_dim = X.shape[2]
    
    tcn = TCN(input_dim=input_dim).to(device)
    bilstm = BiLSTM(input_dim=input_dim).to(device)
    gru = GRU(input_dim=input_dim).to(device)
    dae = DAE(input_dim=input_dim).to(device)
    seq = Seq2SeqTransformer(input_dim=input_dim).to(device)
    fusion = HybridTemporalFusion(input_dim=input_dim).to(device)
    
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
    
    logger.info(f"Training deep models (Epochs: {EPOCHS})...")
    num_batches = len(X) // BATCH_SIZE + (1 if len(X) % BATCH_SIZE else 0)
    
    for epoch in range(EPOCHS):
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
            
            # REALISTIC TIRE LIFE TARGETS
            # Use actual stint lap from data
            # Life starts at 1.0 (100%) and drops to 0.0 at ~30 laps
            stint_lap_tensor = torch.tensor(batch_stint_laps, dtype=torch.float32, device=device)
            target_life = torch.clamp(1.0 - (stint_lap_tensor / 30.0), 0.0, 1.0).unsqueeze(1)
            
            # Degradation increases with stint lap
            target_degr = (stint_lap_tensor * 0.01).unsqueeze(1)
            
            # Temperature risk based on input temps
            current_temp = batch_X[:, -1, 2]
            current_press = batch_X[:, -1, 3]
            target_temp_risk = torch.clamp((current_temp - 90) / 30.0, 0.0, 1.0).unsqueeze(1)
            target_press_risk = torch.clamp((current_press - 20) / 5.0, 0.0, 1.0).unsqueeze(1)
            target_thermo = torch.cat([target_temp_risk, target_press_risk], dim=1)
            
            # Combined loss with realistic targets
            loss = criterion(lap_pred, batch_y.unsqueeze(1) if batch_y.ndim==1 else batch_y) + \
                   criterion(life_pred, target_life) + \
                   criterion(degr_pred, target_degr) + \
                   criterion(thermo, target_thermo) + \
                   criterion(recon, batch_X[:, -1, :])
                   
            loss.backward()
            optimizer.step()
            epoch_loss += loss.item()
        
        avg_loss = epoch_loss / num_batches
        logger.info(f"Epoch {epoch+1}/{EPOCHS} - Loss: {avg_loss:.4f}")
    
    logger.info("Extracting features for meta-learner...")
    with torch.no_grad():
        lap_pred, degr_pred = tcn(X.to(device))
        life_pred, ctx = bilstm(X.to(device))
        thermo = gru(X.to(device))
        recon = dae(X[:, -1, :].to(device))
        seq_out = seq(X.to(device), X[:, :5, :].to(device))
        fusion_out = fusion(X.to(device))
    
    # Build meta features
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
    
    # Meta labels: pit if tire life < 30%
    meta_labels = pit_flags.astype(int)
    
    logger.info("Training XGBoost and Cost models...")
    meta_clf = make_meta_classifier()
    meta_clf.fit(meta_feats, meta_labels)
    
    cost_model = make_cost_model()
    cost_model.fit(meta_feats, y.numpy() - rival)
    
    rule_model = make_rule_ensemble()
    rule_model.fit(meta_feats, meta_labels)
    
    # Save everything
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
        "anomaly": np.linalg.norm((X[:, -1, :].numpy() - recon.cpu().numpy()), axis=1),
        "seq_out": seq_out.cpu().numpy(),
        "fusion_out": fusion_out.cpu().numpy(),
        "y_true": y.numpy(),
        "rival": rival,
        "count": len(y),
        "pit_flags": pit_flags,
        "driver": "MULTI",
        "team": "MULTI",
    }
    
    with open(MODEL_OUTPUT, 'wb') as f:
        pickle.dump(models, f)
    
    logger.info(f"Trained models saved to {MODEL_OUTPUT}")

if __name__ == "__main__":
    main()
