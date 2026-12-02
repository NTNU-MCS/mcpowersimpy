"""Measurement layer of the EEMS (WP5; D4.2 Sec. 3.2 latency and Sec. 3.3 sensor noise).

Signals are the committed-row channels plus the synthetic ``bus.<b>.demand_w`` (sum of the load
references at the bus, clipped at 0: the base demand read by the baseline strategies). A signal
gets the first latency rule and the first noise rule whose ``channels`` patterns match it.

Latency, updated every plant step with the new sample x_k:

- pure delay of n = round(delay_s / dt) steps: y_k = x_(k-n) (before n samples exist, the first
  sample is held);
- first-order lag with time constant tau (exact discretisation of tau dy/dt = x - y with x held
  over the step): y_k = y_(k-1) + (1 - exp(-dt / tau)) (x_k - y_(k-1)), y_0 = x_0.

Noise: zero-mean Gaussian e ~ N(0, sigma^2), drawn once per EEMS run for every noisy signal and
held until the next run; the measured value is y + e (sensor noise on the delayed reading).
``sigma_pu`` is converted with the S_base of the channel's bus. Channels whose name ends in
``soc`` or ``soh`` are clipped to [0, 1] after the noise. Generator per noise rule:
``numpy.random.default_rng([seed, crc32("eems.noise"), rule index])``, independent of the
stochastic load streams; draws per rule in sorted signal order.

Row channels are sampled after each commit, so the EEMS at step k reads the row of step k - 1
(one-step lag, as the PMS guards) delayed by n further steps. ``bus.<b>.demand_w`` is sampled at
the EEMS stage of each step. A signal without samples yet returns its raw value plus noise.
Without rules every call returns the raw value unchanged (bit-identical runs).
"""

from __future__ import annotations

import math
import zlib
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from fnmatch import fnmatchcase

import numpy as np

from mcpowersimpy.config.schema import ObservationSpec

_DISCRETE_METRICS = ("lc_state", "fc_state", "n_starts", "tap_index")


def is_discrete(name: str) -> bool:
    """States, flags, counters and codes: never a noise target."""
    if name in ("k", "t_s"):
        return True
    group = name.split(".", 1)[0]
    if group in ("pms", "solver"):
        return True
    metric = name.rsplit(".", 1)[-1]
    return metric.startswith("flag_") or metric in _DISCRETE_METRICS


@dataclass
class _Signal:
    name: str
    n_delay: int | None = None
    alpha: float | None = None
    sigma: float = 0.0
    noise_rule: int | None = None
    buf: deque[float] = field(default_factory=deque)
    y: float | None = None
    last: float | None = None
    e: float = 0.0


class Measurement:
    def __init__(
        self,
        spec: ObservationSpec,
        channels: Iterable[str],
        dt_s: float,
        seed: int,
        s_base_of: Callable[[str], float | None],
    ) -> None:
        self.spec = spec
        names = list(channels)
        numeric = [n for n in names if n not in ("k", "t_s")]
        self.signals: dict[str, _Signal] = {}
        errors: list[str] = []
        for i, rule in enumerate(spec.latency):
            hit = _match(rule.channels, numeric)
            if not hit:
                errors.append(f"observation.latency[{i}]: no channel matches {rule.channels}")
            for n in hit:
                sig = self.signals.setdefault(n, _Signal(n))
                if sig.n_delay is not None or sig.alpha is not None:
                    continue  # first matching rule wins
                if rule.kind == "delay":
                    assert rule.delay_s is not None
                    sig.n_delay = int(round(rule.delay_s / dt_s))
                    sig.buf = deque(maxlen=sig.n_delay + 1)
                else:
                    assert rule.tau_s is not None
                    sig.alpha = 1.0 - math.exp(-dt_s / rule.tau_s)
        self.rngs: list[np.random.Generator] = []
        for i, rule in enumerate(spec.noise):
            self.rngs.append(np.random.default_rng([seed, zlib.crc32(b"eems.noise"), i]))
            hit = _match(rule.channels, numeric)
            if not hit:
                errors.append(f"observation.noise[{i}]: no channel matches {rule.channels}")
            for n in hit:
                if is_discrete(n):
                    errors.append(f"observation.noise[{i}]: '{n}' is a discrete signal")
                    continue
                sig = self.signals.setdefault(n, _Signal(n))
                if sig.noise_rule is not None:
                    continue
                if rule.sigma is not None:
                    sigma = rule.sigma
                else:
                    s_base = s_base_of(n)
                    if s_base is None:
                        errors.append(
                            f"observation.noise[{i}]: sigma_pu needs a power channel, got '{n}'"
                        )
                        continue
                    sigma = float(rule.sigma_pu or 0.0) * s_base
                sig.sigma = sigma
                sig.noise_rule = i
        if errors:
            raise ValueError("supervisor.observation: " + "; ".join(errors))
        self.by_rule: dict[int, list[_Signal]] = {}
        for sig in sorted(self.signals.values(), key=lambda s: s.name):
            if sig.noise_rule is not None:
                self.by_rule.setdefault(sig.noise_rule, []).append(sig)

    @property
    def active(self) -> bool:
        return bool(self.signals)

    def channels(self) -> list[str]:
        """Signals with a rule (logged as ``meas.<signal>``)."""
        return sorted(self.signals)

    def update(self, name: str, x: float) -> None:
        """New sample of a signal (every plant step)."""
        sig = self.signals.get(name)
        if sig is None:
            return
        x = float(x)
        sig.last = x
        if sig.n_delay is not None:
            sig.buf.append(x)
        elif sig.alpha is not None:
            sig.y = x if sig.y is None else sig.y + sig.alpha * (x - sig.y)

    def update_row(self, row: dict[str, float]) -> None:
        for name, sig in self.signals.items():
            if name in row:
                self.update(name, row[name])

    def draw(self) -> None:
        """New noise samples (once per EEMS run)."""
        for i, sigs in self.by_rule.items():
            e = self.rngs[i].standard_normal(len(sigs))
            for sig, ei in zip(sigs, e, strict=True):
                sig.e = sig.sigma * float(ei)

    def latency_value(self, name: str, raw: float) -> float:
        sig = self.signals.get(name)
        if sig is None or sig.last is None:
            return raw
        if sig.n_delay is not None:
            return sig.buf[0]
        if sig.alpha is not None:
            assert sig.y is not None
            return sig.y
        return sig.last

    def measured(self, name: str, raw: float) -> float:
        """Measured value of a signal (raw when the signal has no rule)."""
        sig = self.signals.get(name)
        if sig is None:
            return raw
        v = self.latency_value(name, raw) + sig.e
        if name.endswith(("soc", "soh")):
            v = min(1.0, max(0.0, v))
        return v

    def logged(self) -> dict[str, float]:
        """``meas.<signal>`` values for the row (NaN before the first sample)."""
        out = {}
        for name, sig in self.signals.items():
            out[f"meas.{name}"] = math.nan if sig.last is None else self.measured(name, sig.last)
        return out


def _match(patterns: list[str], names: list[str]) -> list[str]:
    return [n for n in names if any(fnmatchcase(n, p) for p in patterns)]
