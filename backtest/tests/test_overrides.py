import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backtest.run import apply_overrides, parse_set  # noqa: E402


def test_parse_and_apply_overrides():
    ov = parse_set(["ecr_weight=0.3", "adp_anchor.strength=0.6", "value_model=vor", "kdst_earliest_round=10", "flag=true"])
    assert ov == {"ecr_weight": 0.3, "adp_anchor": {"strength": 0.6}, "value_model": "vor", "kdst_earliest_round": 10, "flag": True}
    cfg = {"ecr_weight": 0.0, "adp_anchor": {"rounds": 3, "strength": 0.5, "window": 24}, "value_model": "dropoff"}
    apply_overrides(cfg, ov)
    assert cfg["adp_anchor"] == {"rounds": 3, "strength": 0.6, "window": 24}
    assert cfg["ecr_weight"] == 0.3 and cfg["value_model"] == "vor" and cfg["kdst_earliest_round"] == 10
