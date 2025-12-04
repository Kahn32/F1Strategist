from pathlib import Path
from pipeline import export_decision_json


def main():
  export_decision_json(Path("artifacts/decision.json"))


if __name__ == "__main__":
  main()
