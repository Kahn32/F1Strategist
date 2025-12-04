from dataclasses import dataclass
from typing import List


@dataclass
class Settings:
  laps_window: int = 15
  horizon: int = 5
  seed: int = 42
  use_fastf1: bool = False  # off by default; we synthesize data for portability
  seasons: List[int] = None


settings = Settings(seasons=[2023])
