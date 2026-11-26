from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PUBase:
    """Per-unit base values."""

    s_base_va: float
    v_base_v: float

    @property
    def i_base_a(self) -> float:
        return self.s_base_va / self.v_base_v

    def p_to_pu(self, p_w: float) -> float:
        return p_w / self.s_base_va

    def v_to_pu(self, v_v: float) -> float:
        return v_v / self.v_base_v

    def i_to_pu(self, i_a: float) -> float:
        return i_a / self.i_base_a

    # Inverses (useful later)
    def p_from_pu(self, p_pu: float) -> float:
        return p_pu * self.s_base_va

    def v_from_pu(self, v_pu: float) -> float:
        return v_pu * self.v_base_v

    def i_from_pu(self, i_pu: float) -> float:
        return i_pu * self.i_base_a
