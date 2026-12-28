# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A person's claim on a public pension program: the agent that pays its benefit.

:class:`PublicPensionClaim` is the generic claim, for any program a country pack lists
(``Country.public_pensions``, a :class:`~life_model.public_pension.PublicPension`). The program decides the
numbers; the claim holds the person's choices (the claim age, a statement estimate) and pays the benefit monthly
from the month the person reaches the claim age. U.S. Social Security's claim is its own agent,
:class:`~life_model.countries.us.agents.social_security.SocialSecurity`, with the same interface.
"""

from typing import Any, ClassVar

from ..cross_border.withholding import withhold_from_payment
from ..ledger import FlowKind
from ..model import LifeModelAgent
from ..public_pension import get_public_pension

__all__ = ["PublicPensionClaim"]


class PublicPensionClaim(LifeModelAgent):
    """``owner``'s claim on ``program`` (a program name or a :class:`~life_model.public_pension.PublicPension`).

    From ``claim_period`` (the month the owner's exact age reaches ``claim_age``), while the owner lives and the
    program finds them eligible (asked once, in the first month of benefits), it pays
    ``max(program.payable_benefit(claim), survivor_floor) + program.spousal(claim)`` a month into the owner's
    bank (nothing in a month the owner lives outside the program's country unless it pays abroad,
    ``payable_abroad``),
    booked as a public pension benefit (``IncomeType.SS_BENEFIT``) at its gross, under the program's name
    (``IncomeEntry.source``) with the claim as its ``origin``, in the program's currency, sourced in its
    country; the program's country's tax system withholds from it what it withholds from a payment abroad
    (``TaxSystem.payment_withholding``). ``statement_estimate`` is the program's own estimate of the monthly
    benefit, for programs that use it.
    """

    # Income, booked before the premiums (0) whose income tests may read it.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"pre_step": -1}

    def __init__(self, owner: Any, program: Any, *, claim_age: float, statement_estimate: float | None = None):
        super().__init__(owner.model)
        self.person = owner
        self.pension = get_public_pension(program)
        #: The program's name.
        self.program: str = self.pension.program
        earliest, latest = self.pension.claim_range(owner)
        if not earliest <= claim_age <= latest:
            raise ValueError(f"{self.pension.name} can be claimed from age {earliest} to {latest}, not {claim_age}")
        self.claim_age = claim_age
        self.statement_estimate = statement_estimate
        #: The monthly floor a survivor benefit sets (the deceased spouse's, at a death).
        self.survivor_floor = 0.0
        #: Whether the program found the owner eligible (decided in the first month of benefits).
        self.eligible: bool | None = None
        owner.public_pension_claims[self.program] = self

    def __repr__(self) -> str:
        return f"PublicPensionClaim({self.program!r}, id={self.unique_id})"

    @property
    def currency(self) -> str:
        """The currency the benefit is paid in (the program's)."""
        return self.pension.currency

    @property
    def claim_period(self) -> tuple[int, int]:
        """``(year, month)`` of the first benefit."""
        return self.person.get_period_at_age(self.claim_age)

    @property
    def is_claiming(self) -> bool:
        """Whether benefits are due this month (from the claim period)."""
        return (self.model.year, self.model.month) >= self.claim_period

    def claim(self, age: float | None = None) -> None:
        """Claim at ``age`` (default: now, at the owner's exact age), no earlier than the program allows."""
        earliest, _ = self.pension.claim_range(self.person)
        self.claim_age = max(self.person.age_years_fractional if age is None else age, earliest)

    def monthly_benefit(self) -> float:
        """This month's benefit: the program's, floored at the survivor benefit, plus the spousal benefit."""
        pension = self.pension
        own = getattr(pension, "payable_benefit", pension.benefit)(self)
        return max(own, self.survivor_floor) + pension.spousal(self)

    def pre_step(self):
        person = self.person
        if person.is_deceased or not self.is_claiming:
            return
        if self.eligible is None:
            self.eligible = bool(self.pension.eligible(person, self.model.year))
        if not self.eligible:
            return
        abroad = getattr(self.pension, "payable_abroad", None)
        living_abroad = abroad is not None and person.residence.country != self.pension.country
        if living_abroad and not abroad(person, self.model.year):
            return
        benefit = self.monthly_benefit()
        if benefit <= 0:
            return
        pension = self.pension
        person.income.add_social_security(
            benefit, origin=self, currency=pension.currency, source_country=pension.country, source=pension.program
        )
        person.receive_cash(benefit, source=pension.name, kind=FlowKind.BENEFIT, currency=pension.currency)
        withhold_from_payment(self, person, benefit, "public_pension", pension.country, pension.currency)
