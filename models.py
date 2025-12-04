import torch
import torch.nn as nn
import torch.nn.functional as F
import numpy as np
from sklearn.linear_model import BayesianRidge
from sklearn.ensemble import RandomForestClassifier
from xgboost import XGBClassifier


class TCN(nn.Module):
  def __init__(self, input_dim, hidden=64, layers=4, kernel=3, dropout=0.1):
    super().__init__()
    net = []
    for i in range(layers):
      dil = 2 ** i
      in_ch = input_dim if i == 0 else hidden
      net += [
        nn.Conv1d(in_ch, hidden, kernel, padding=(kernel - 1) * dil, dilation=dil),
        nn.ReLU(),
        nn.Dropout(dropout),
      ]
    self.net = nn.Sequential(*net)
    self.head = nn.Linear(hidden, 1)
    self.degr = nn.Linear(hidden, 1)

  def forward(self, x):
    # x: (B, T, F)
    y = self.net(x.transpose(1, 2))[:, :, -1]
    return self.head(y).squeeze(-1), self.degr(y).squeeze(-1)


class BiLSTM(nn.Module):
  def __init__(self, input_dim, hidden=64, layers=1):
    super().__init__()
    self.lstm = nn.LSTM(input_dim, hidden, num_layers=layers, batch_first=True, bidirectional=True)
    self.head = nn.Linear(hidden * 2, 1)

  def forward(self, x):
    out, _ = self.lstm(x)
    ctx = out[:, -1, :]
    life = torch.sigmoid(self.head(ctx)).squeeze(-1)
    return life, ctx


class GRU(nn.Module):
  def __init__(self, input_dim, hidden=64):
    super().__init__()
    self.gru = nn.GRU(input_dim, hidden, batch_first=True)
    self.head = nn.Linear(hidden, 2)  # temp, pressure

  def forward(self, x):
    out, _ = self.gru(x)
    y = self.head(out[:, -1, :])
    return y  # (B,2)


class DAE(nn.Module):
  def __init__(self, input_dim, bottleneck=16):
    super().__init__()
    self.enc = nn.Sequential(
      nn.Linear(input_dim, 64),
      nn.ReLU(),
      nn.Linear(64, bottleneck),
      nn.ReLU(),
    )
    self.dec = nn.Sequential(
      nn.Linear(bottleneck, 64),
      nn.ReLU(),
      nn.Linear(64, input_dim),
    )

  def forward(self, x):
    z = self.enc(x)
    recon = self.dec(z)
    return recon


class Seq2SeqTransformer(nn.Module):
  def __init__(self, input_dim, d_model=64, nhead=4, num_layers=2):
    super().__init__()
    self.input_proj = nn.Linear(input_dim, d_model)
    encoder_layer = nn.TransformerEncoderLayer(d_model, nhead, dim_feedforward=128, batch_first=True)
    decoder_layer = nn.TransformerDecoderLayer(d_model, nhead, dim_feedforward=128, batch_first=True)
    self.enc = nn.TransformerEncoder(encoder_layer, num_layers=num_layers)
    self.dec = nn.TransformerDecoder(decoder_layer, num_layers=num_layers)
    self.out = nn.Linear(d_model, 1)

  def forward(self, src, tgt):
    src_e = self.enc(self.input_proj(src))
    tgt_e = self.dec(self.input_proj(tgt), src_e)
    return self.out(tgt_e).squeeze(-1)


class HybridTemporalFusion(nn.Module):
  """Custom lightweight fusion block mixing attention + gating for extra signal."""
  def __init__(self, input_dim, d_model=64):
    super().__init__()
    self.proj = nn.Linear(input_dim, d_model)
    self.attn = nn.MultiheadAttention(d_model, num_heads=4, batch_first=True)
    self.gate = nn.Linear(d_model, d_model)
    self.head = nn.Linear(d_model, 2)

  def forward(self, x):
    h = self.proj(x)
    attn_out, _ = self.attn(h, h, h)
    gated = torch.sigmoid(self.gate(h)) * attn_out
    pooled = gated.mean(dim=1)
    return self.head(pooled)  # e.g., extra features (fused pace/life)


def make_meta_classifier():
  return XGBClassifier(
    n_estimators=120,
    learning_rate=0.08,
    max_depth=4,
    subsample=0.9,
    colsample_bytree=0.9,
    objective='binary:logistic',
    reg_lambda=1.0,
  )


def make_cost_model():
  return BayesianRidge()


def make_rule_ensemble():
  return RandomForestClassifier(n_estimators=50, max_depth=4)
