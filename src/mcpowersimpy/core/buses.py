from __future__ import annotations
from dataclasses import dataclass, field

from mcpowersimpy.core.per_unit import PUBase


@dataclass
class DCBus:
    name: str
    nominal_v: float
    base: PUBase

    # computed each step:
    p_residual_w: float = 0.0
    p_residual_pu: float = 0.0
    v_pu: float = 1.0

    _p_sum_w: float = 0.0

    def reset_accumulators(self) -> None:
        self._p_sum_w = 0.0

    def add_injection(self, p_w: float) -> None:
        self._p_sum_w += float(p_w)

    def finalize(self) -> None:
        self.p_residual_w = self._p_sum_w
        self.p_residual_pu = self.base.p_to_pu(self.p_residual_w)
        #self.v_pu = self.base.v_to_pu(self.nominal_v)
