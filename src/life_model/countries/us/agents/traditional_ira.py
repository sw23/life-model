# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

from functools import partial
from typing import ClassVar

from ....charity.donation import DonationType
from ....jurisdiction import Jurisdiction
from ....ledger import FlowKind
from ....model import Event, EventKind, snap_money
from ....people.person import Person
from ....tax.income import IncomeEntry, IncomeType
from ..accounts import IRA_CATCH_UP_AGE, US_TRADITIONAL_IRA, ira_contribution_limit
from ..income_rules import add_deduction
from ..person_rules import withdraw_from_traditional_iras
from ..profile import us_profile
from .base import TaxAdvantagedAccount, TaxTreatment

# The IRA limit is a U.S. account rule (``countries.us.accounts.US_IRA_LIMIT``); re-exported here under the legacy names.
__all__ = ["IRA_CATCH_UP_AGE", "TraditionalIRA", "ira_basis_ratio", "ira_contribution_limit", "ira_taxable_capacity"]


class TraditionalIRA(TaxAdvantagedAccount):
    STATS_OWNED = frozenset({"stat_required_min_distrib", "stat_traditional_ira_balance"})
    BALANCE_STAT = "stat_traditional_ira_balance"

    kind = US_TRADITIONAL_IRA
    tax_treatment = TaxTreatment.PRETAX
    is_rmd_eligible = True
    limit_group = US_TRADITIONAL_IRA.rules.room.limit_group  # "ira": one IRA limit shared across Roth and Traditional
    # A twelfth of the year's RMD (set at the year start from the prior year-end balance) in each
    # month's pre_step (same ordering as Job401kAccount); growth stays in step.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"pre_step": -10, "step": -10}

    def __init__(
        self,
        owner: Person,
        *,
        balance: float = 0,
        growth_pct: float | None = None,
        contribution_limit_annual: float | None = None,
        nondeductible_basis: float = 0.0,
        allocation: "dict[str, float] | None" = None,
        expense_ratio_pct: float = 0.0,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Models a Traditional IRA account for a person.

        Contributions are pre-tax (deductible, phased out at settlement for a covered worker); the
        account is subject to required minimum distributions. Distributions are ordinary income except
        the share that returns Form 8606 basis: the pro-rata rule (IRC §72, §408(d)(2)) applies the
        ratio of the owner's basis to the value of all their traditional IRAs to each distribution and
        Roth conversion. Contribution/withdraw/growth and the annual-limit reset are inherited from
        :class:`TaxAdvantagedAccount`.

        Args:
            owner: The person to which this IRA belongs.
            balance: Current balance in the IRA
            growth_pct: Expected annual growth rate percentage.
                Defers to the economy's equity return when None.
            contribution_limit_annual: Override for the annual contribution limit. Uses the year's IRA limit plus the age-50 catch-up when None.
                The limit is shared across all of a person's IRAs.
            nondeductible_basis: Form 8606 basis (nondeductible contributions not yet recovered, line
                14 of the last filed 8606). The year's nondeductible contributions (the deduction
                phase-out) are added at settlement; distributions recover it pro rata.
            allocation: Target allocation in percent by asset class, rebalanced yearly.
            expense_ratio_pct: Fund expense ratio (percent a year).
        """
        person = owner
        growth_rate = growth_pct
        contribution_limit = contribution_limit_annual
        if nondeductible_basis < 0 or nondeductible_basis > balance + 1e-9:
            raise ValueError("nondeductible_basis must be between 0 and the balance")
        super().__init__(
            person,
            balance,
            growth_rate,
            allocation=allocation,
            expense_ratio_pct=expense_ratio_pct,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        self._contribution_limit_override = contribution_limit
        #: Form 8606 line 14: nondeductible contributions not yet recovered.
        self.nondeductible_basis = nondeductible_basis
        #: Basis at the start of each year and basis recovered by distributions and conversions, by year
        #: (Form 8606 lines 2 and 13; the reconciliation reads them).
        self.basis_at_year_start: dict[int, float] = {}
        self.basis_recovered: dict[int, float] = {}
        self.stat_required_min_distrib = 0
        # This year's required minimum distribution (set at the year start; paid in twelfths).
        self.rmd_for_year = 0.0
        # The year's RMDs by recipient (an account can change hands mid-year), for the event log.
        self._rmd_by_person: dict = {}
        # This year's required minimum taken, and the other distributions (which count toward it).
        self._rmd_taken_ytd = 0.0
        self._other_distributions_ytd = 0.0
        # Whether the rest of this year's minimum was taken before its twelfths (take_remaining_rmd).
        self._rmd_taken_early = False
        self.model.registries.traditional_iras.register(person, self)

    def employer_plan(self, job):
        """The plan through which a self-employed ``job`` contributes to this IRA: a SEP
        (:class:`USSelfEmployedPlan <life_model.countries.us.employer_plans.USSelfEmployedPlan>`)."""
        from ..employer_plans import USSelfEmployedPlan

        return USSelfEmployedPlan(self, job)

    def contribute(self, amount: float, **kwargs) -> float:
        """Contribute pre-tax dollars, recording an above-the-line deduction for the amount.

        At settlement the tax unit phases the deduction out for an owner (or spouse) covered by a
        workplace plan (IRC §219(g)); the nondeductible part becomes ``nondeductible_basis``.
        """
        actual = super().contribute(amount, **kwargs)
        add_deduction(self.person.income, actual, source="ira_deduction")
        return actual

    def on_year_start(self):
        self.basis_at_year_start[self.model.year] = self.nondeductible_basis
        self._rmd_taken_ytd = 0.0
        self._other_distributions_ytd = 0.0
        self._rmd_taken_early = False
        # The year's RMD from the balance at the start of the year (the prior year-end balance).
        required = self.rules.required_withdrawals.amount(self.person, self.balance, self.model.year)
        # Qualified charitable distributions are made now, with the year's donations, and count toward
        # the RMD (IRC §408(d)(8)); the rest of the RMD is paid in monthly twelfths.
        qcd = self._make_qualified_charitable_distributions()
        self.rmd_for_year = max(0.0, required - qcd)

    def pre_step(self):
        """Take this month's share of the year's required minimum distribution (ordinary income, no
        FICA, never penalized). The year's other distributions from the account count toward the minimum: once
        there are any, or once the rest of the minimum was taken early (:meth:`take_remaining_rmd`), a month takes at
        most what the minimum still lacks."""
        if self.rmd_for_year <= 0:
            return
        due = self.rmd_for_year / 12
        if self._other_distributions_ytd > 0 or self._rmd_taken_early:
            due = min(due, self.rmd_remaining())
            if due < 0.005:
                return
        self._pay_rmd(due)

    def rmd_remaining(self) -> float:
        """What the year's required minimum distribution still lacks (its twelfths so far and the year's other
        distributions count toward it; 0 when none is due)."""
        if self.rmd_for_year <= 0:
            return 0.0
        return max(0.0, self.rmd_for_year - self._rmd_taken_ytd - self._other_distributions_ytd)

    def take_remaining_rmd(self) -> float:
        """Distribute now what the year's required minimum distribution still lacks, as the distribution itself
        (ordinary income to the bank, never penalized), and pay no more twelfths this year. A conversion calls it first:
        a required distribution cannot be converted, and the year's first distributions are its required one
        (Treas. Reg. §1.408A-4 Q&A-6, §1.402(c)-2 Q&A-7). Returns the amount distributed."""
        remaining = self.rmd_remaining()
        if remaining < 0.005:
            return 0.0
        self._rmd_taken_early = True
        return self._pay_rmd(remaining)

    def _pay_rmd(self, amount: float) -> float:
        rmd = self.distribute(amount, source="rmd", penalize=False)
        self._rmd_taken_ytd += rmd
        if rmd > 0:
            self.person.deposit_into_bank_account(
                rmd, kind=FlowKind.RMD, from_account=self, cause=f"{self.model.year} required minimum distribution"
            )
            self.stat_required_min_distrib = snap_money(self.stat_required_min_distrib + rmd)
            self._rmd_by_person[self.person] = self._rmd_by_person.get(self.person, 0.0) + rmd
        return rmd

    def on_year_end(self):
        super().on_year_end()
        # One RMD event per recipient a year (with the year's total).
        for person, amount in self._rmd_by_person.items():
            self.model.event_log.add(Event(EventKind.RMD, person=person, amount=amount, account=self))
        self._rmd_by_person = {}

    #: Exact age from which a distribution may be a qualified charitable distribution (IRC §408(d)(8)(B)(ii)).
    QCD_MIN_AGE = 70.5

    def _make_qualified_charitable_distributions(self) -> float:
        """Pay this year's QCD donations of the owner from this IRA (up to the year's per-person limit
        across their IRAs), in the year's first month. The owner must be 70½ at the distribution (exact
        age that month); a donor not yet 70½ gives in cash. Returns the amount distributed to charity."""
        if self.person.is_deceased or self.person.age_years_fractional < self.QCD_MIN_AGE or self.balance <= 0:
            return 0.0
        limit = self.model.year_config.tax.federal.qcd_limit
        if limit is None:
            return 0.0
        record = us_profile(self.person)
        total = 0.0
        for donation in self.person.donations:
            if donation.donation_type != DonationType.QCD:
                continue
            taken = donation.give_from(
                self, limit - record.charitable_distributions_ytd, cause="qualified charitable distribution"
            )
            if taken <= 0:
                continue
            record.charitable_distributions_ytd += taken
            # On Form 1040 line 4a (gross) but not 4b (taxable): a zero-amount entry carrying the gross.
            self.person.income.append(
                IncomeEntry(
                    IncomeType.PRETAX_DISTRIBUTION,
                    0.0,
                    gross=taken,
                    source="qcd",
                    month=self.model.month,
                    currency=self.currency,
                    source_country=self.jurisdiction.country,
                    year=self.model.year,
                )
            )
            total += taken
        return total

    def basis_ratio(self) -> float:
        """The pro-rata share of a distribution that returns basis now: the owner's basis over the value
        of all their traditional IRAs (Form 8606 lines 6-10, read at the distribution rather than at the
        year end, a simplification)."""
        return ira_basis_ratio(self.person)

    def distribute(self, amount: float, *, source: str = "ira", penalize: bool = True) -> float:
        """Withdraw up to ``amount`` as a distribution: the pro-rata basis share is tax-free (it reduces
        the owner's basis across their IRAs); the rest is ordinary income on the owner's ledger, plus the
        U.S. treatment's additional tax (10% before 59.5) when ``penalize``. Returns the amount withdrawn (the
        caller moves and posts the cash)."""
        ratio = self.basis_ratio()
        withdrawn = self.withdraw(amount)
        if withdrawn <= 0:
            return 0.0
        if source != "rmd":
            self._other_distributions_ytd += withdrawn
        nontaxable = withdrawn * ratio
        if nontaxable > 0:
            _reduce_ira_basis(self.person, nontaxable)
        taxable = withdrawn - nontaxable
        if taxable > 0:
            self.person.income.add(IncomeType.PRETAX_DISTRIBUTION, taxable, source=source, origin=self)
            if penalize:
                self.person.income.add_penalty(self.treatment().penalty(taxable, self.person, self.model.year))
        return withdrawn

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Balance: ${self.balance:,.2f}</li>"
        desc += f"<li>Growth Rate: {self.growth_rate}%</li>"
        desc += f"<li>Contribution Limit: ${self.annual_contribution_limit():,.2f}</li>"
        desc += f"<li>Contributions This Year: ${self.contributions_ytd:,.2f}</li>"
        desc += "</ul>"
        return desc

    @classmethod
    def waterfall_draws(cls, person: Person, accounts: list, treatment_class: str) -> list:
        """The household waterfall's step in ``tax_deferred`` for ``person``'s traditional IRAs (``accounts``): taxable
        pro rata to the Form 8606 basis."""
        from ....account.classes import ClassDraw, DrawSource, draw_rank, kind_penalty_rate

        if treatment_class != "tax_deferred":
            return []
        year = person.model.year

        def sources() -> list:
            penalty = kind_penalty_rate(type(accounts[0]).kind, person, year)
            return [DrawSource(sum(a.balance for a in accounts), 1.0 - ira_basis_ratio(person), penalty)]

        return [
            ClassDraw(
                (draw_rank(cls.kind), 0),
                partial(withdraw_from_traditional_iras, person),
                lambda: accounts,
                lambda: [source.balance for source in sources()],
                sources,
                lambda: [(a.balance, a.currency) for a in accounts],
            )
        ]


def ira_basis_ratio(person: Person) -> float:
    """The owner's Form 8606 basis over the value of all their traditional IRAs (0 without basis)."""
    iras = person.traditional_iras
    basis = sum(getattr(ira, "nondeductible_basis", 0.0) for ira in iras)
    if basis <= 0:
        return 0.0
    value = sum(ira.balance for ira in iras)
    return min(1.0, basis / value) if value > 0 else 1.0


def _reduce_ira_basis(person: Person, amount: float) -> None:
    """Recover ``amount`` of basis across the owner's IRAs, in proportion to each one's basis."""
    iras = [ira for ira in person.traditional_iras if ira.nondeductible_basis > 0]
    total = sum(ira.nondeductible_basis for ira in iras)
    if total <= 0:
        return
    year = person.model.year
    for ira in iras:
        recovered = min(ira.nondeductible_basis, amount * ira.nondeductible_basis / total)
        ira.nondeductible_basis -= recovered
        ira.basis_recovered[year] = ira.basis_recovered.get(year, 0.0) + recovered


def ira_taxable_capacity(person: Person) -> float:
    """How much taxable income draining the owner's traditional IRAs would produce (value less basis)."""
    return max(0.0, sum(ira.balance for ira in person.traditional_iras) * (1 - ira_basis_ratio(person)))
