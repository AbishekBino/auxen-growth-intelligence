from dataclasses import dataclass

import yaml

from .config import ROOT

GATES_PATH = ROOT / "config" / "gates.yaml"
EXPECTED = {
    "comparison_min_n", "alert_min_n", "rfm_min_clients", "ltv_min_clients",
    "forecast_min_months", "yoy_min_months", "ml_min_leads", "ml_min_wins",
}


@dataclass(frozen=True)
class GateResult:
    passed: bool
    message: str


def load_gates() -> dict[str, int]:
    with open(GATES_PATH, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if set(data) != EXPECTED:
        raise ValueError(
            f"config/gates.yaml keys are wrong. Missing: {sorted(EXPECTED - set(data))}; "
            f"unexpected: {sorted(set(data) - EXPECTED)}"
        )
    return {k: int(v) for k, v in data.items()}


def gate_check(name: str, observed: int) -> GateResult:
    gates = load_gates()
    if name not in gates:
        raise KeyError(f"Unknown gate '{name}'. Known gates: {sorted(gates)}")
    need = gates[name]
    if observed >= need:
        return GateResult(True, f"gate '{name}' passed: {observed} >= {need}")
    return GateResult(False, f"insufficient data: '{name}' needs at least {need}, have {observed}")