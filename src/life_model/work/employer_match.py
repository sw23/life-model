# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What an employer adds to a worker's plan (:class:`EmployerMatch`): the match formula, and when the money becomes the
worker's own. The plan's account holds it; the law's limits on the match are the plan's
(:class:`~life_model.work.employer_plan.EmployerPlan`)."""

from collections.abc import Sequence

__all__ = ["EmployerMatch"]


class EmployerMatch:
    """An employer's match on what the worker defers, and the part of it that has not vested."""

    def __init__(
        self,
        tiers: Sequence[tuple[float, float]] | None = None,
        *,
        legacy_percent: float = 0,
        true_up: bool = True,
        vesting_years: int = 0,
    ):
        """An employer match.

        Args:
            tiers: ``(match_percent, pay_percent)`` pairs over the worker's deferral rate: ``[(100, 3), (50, 2)]`` is
                "100% of the first 3% of pay deferred plus 50% of the next 2%". None: no match.
            legacy_percent: A deprecated formula, used without ``tiers``: this percent of the deferral, capped at this
                percent of pay.
            true_up: Whether December's match brings the year up to the formula on the year's totals.
            vesting_years: Years of service after which the match is the worker's (0: at once).
        """
        if vesting_years < 0:
            raise ValueError("match_vesting_years must be >= 0")
        self.tiers = None if tiers is None else tuple((float(rate), float(width)) for rate, width in tiers)
        if any(rate < 0 or width <= 0 for rate, width in self.tiers or ()):
            raise ValueError(f"match_tiers need a match percent >= 0 and a pay percent > 0 per tier, got {tiers}")
        self.legacy_percent = legacy_percent
        self.true_up = true_up
        self.vesting_years = vesting_years
        #: The match (with its growth) that has not vested.
        self.unvested = 0.0

    def on(self, deferred: float, pay: float) -> float:
        """The match on ``deferred`` out of ``pay``, before any legal limit."""
        if pay <= 0 or deferred <= 0:
            return 0.0
        if self.tiers is None:
            return min(deferred * (self.legacy_percent / 100), (self.legacy_percent / 100) * pay)
        deferral_percent = deferred / pay * 100
        match = 0.0
        start = 0.0
        for rate, width in self.tiers:
            covered = min(max(deferral_percent - start, 0.0), width)
            match += pay * (covered / 100) * (rate / 100)
            start += width
        return match

    def is_vested(self, service: float) -> bool:
        """Whether the match belongs to a worker with ``service`` years at the job."""
        return service >= self.vesting_years

    def paid(self, amount: float, service: float) -> None:
        """Record a match of ``amount`` paid (negative: taken back) at ``service`` years."""
        if not self.is_vested(service):
            self.unvested = max(0.0, self.unvested + amount)

    def vest(self, service: float) -> None:
        """Vest everything once the worker has served long enough."""
        if self.is_vested(service):
            self.unvested = 0.0

    def grow(self, rate: float) -> None:
        """Grow the unvested part with the account it is in, by ``rate`` (a fraction)."""
        self.unvested *= 1 + rate

    def limit_to(self, balance: float) -> None:
        """Keep the unvested part within ``balance``, the money it is part of."""
        self.unvested = min(self.unvested, balance)

    def forfeit(self) -> float:
        """Give up the unvested part (the job ended). Returns what it was."""
        forfeited, self.unvested = self.unvested, 0.0
        return forfeited
