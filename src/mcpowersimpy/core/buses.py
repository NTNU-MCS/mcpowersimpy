from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class DCBus:
    name: str
    nominal_v: float
    # logs computed each step:
    p_residual_w: float = 0.0
    _p_sum_w: float = 0.0

    def reset_accumulators(self) -> None:
        self._p_sum_w = 0.0

    def add_injection(self, p_w: float) -> None:
        self._p_sum_w += float(p_w)

    def finalize(self) -> None:
        # For now: residual is simply net sum of injections.
        # In a closed system (sources + loads + losses), residual should be near 0.
        self.p_residual_w = self._p_sum_w
