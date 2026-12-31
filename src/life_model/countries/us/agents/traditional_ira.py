# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

from functools import partial
from typing import ClassVar

from ....account.basis import opening_basis
from ....account.required import YearlyMinimum
from ....charity.donation import DonationType
from ....jurisdiction import Jurisdiction
from ....ledger import FlowKind
from ....parts import PartAttribute
from ....people.person import Person
from ....tax.income import IncomeEntry, IncomeType
from ..accounts import IRA_CATCH_UP_AGE, US_TRADITIONAL_IRA, ira_contribution_limit
from ..income_rules import UNTAXED_DISTRIBUTIONS, add_deduction
from ..person_rules import withdraw_from_traditional_iras
from ..profile import us_profile
from .base import TaxAdvantagedAccount

# The IRA limit is a U.S. account rule (``countries.us.accounts.US_IRA_LIMIT``); re-exported here under the legacy names.
__all__ = ["IRA_CATCH_UP_AGE", "TraditionalIRA", "ira_basis_ratio", "ira_contribution_limit", "ira_taxable_capacity"]


class Form8606Basis:
    """The nondeductible contributions in one traditional IRA. A distribution from any of the owner's IRAs recovers a
    share of all of them (:func:`ira_basis_ratio`), so unlike other basis it does not follow this account's withdrawals."""

    def __init__(self, amount: float):
        #: Nondeductible contributions not yet recovered (line 14).
        self.amount = amount
        #: The basis at the start of each year (line 2) and what distributions and conversions recovered (line 13).
        self.at_year_start: dict[int, float] = {}
        self.recovered: dict[int, float] = {}

    def start_year(self, year: int) -> None:
        """Keep the basis ``year`` starts with."""
        self.at_year_start[year] = self.amount

    def so_far(self, year: int) -> dict[str, float]:
        """What Form 8606 needs of ``year`` so far, when it is not what the basis says now."""
        start, recovered = self.at_year_start.get(year, self.amount), self.recovered.get(year, 0.0)
        figures = {"basis_at_year_start": start} if start != self.amount else {}
        return {**figures, "basis_recovered": recovered} if recovered else figures

    def resume(self, year: int, *, basis_at_year_start: float | None = None, basis_recovered: float = 0.0) -> None:
        """Go on with ``year`` from :meth:`so_far`'s figures."""
        self.at_year_start[year] = self.amount if basis_at_year_start is None else basis_at_year_start
        if basis_recovered:
            self.recovered[year] = basis_recovered

    def contribute(self, amount: float) -> None:
        """Add a contribution the return did not let the owner deduct."""
        self.amount += amount

    def recover(self, amount: float, year: int) -> None:
        """Take up to ``amount`` out as the tax-free part of ``year``'s distributions and conversions."""
        amount = min(self.amount, amount)
        self.amount -= amount
        self.recovered[year] = self.recovered.get(year, 0.0) + amount


class TraditionalIRA(TaxAdvantagedAccount):
    STATS_OWNED = frozenset({"stat_required_min_distrib", "stat_traditional_ira_balance"})
    BALANCE_STAT = "stat_traditional_ira_balance"

    kind = US_TRADITIONAL_IRA
    limit_group = US_TRADITIONAL_IRA.rules.room.limit_group  # "ira": one IRA limit shared across Roth and Traditional
    # A twelfth of the year's RMD (set at the year start from the prior year-end balance) in each
    # month's pre_step (same ordering as Job401kAccount); growth stays in step.
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"pre_step": -10, "step": -10}

    #: The year's required minimum distribution.
    rmd_for_year = PartAttribute("minimum", "amount")
    #: Form 8606 line 14 (nondeductible contributions not yet recovered); by year, lines 2 and 13.
    nondeductible_basis = PartAttribute("form_8606", "amount")
    basis_at_year_start = PartAttribute("form_8606", "at_year_start")
    basis_recovered = PartAttribute("form_8606", "recovered")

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
        nondeductible_basis = opening_basis(balance, nondeductible_basis, "nondeductible_basis")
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
        #: The owner's nondeductible contributions to this IRA (Form 8606).
        self.form_8606 = Form8606Basis(nondeductible_basis)
        self.stat_required_min_distrib = 0
        #: The year's required minimum distribution; the year's other distributions count toward it. The total of
        #: the owner's traditional IRAs can come from any of them (Treas. Reg. §1.408-8(e)), whoever holds them after
        #: the owner's death.
        iras = self.model.registries.traditional_iras
        self.minimum = YearlyMinimum(self, combined_with=lambda: [ira.minimum for ira in iras.get_all_items()])
        iras.register(person, self)

    def year_so_far(self) -> dict:
        """The year's contributions, required minimum and nondeductible basis (Form 8606)."""
        from ..tax.returned_contributions import moved_so_far

        moved = moved_so_far(self)
        figures = {**super().year_so_far(), **self.minimum.so_far(), **self.form_8606.so_far(self.model.year)}
        return {**figures, **({"by_month": moved} if moved else {})}

    def resume_year(self, figures) -> None:
        own, basis, minimum = {}, {}, {}
        figures = dict(figures)
        by_month = figures.pop("by_month", None)
        self.moved_before = {} if by_month is None else by_month.figures()
        for name, value in figures.items():
            into = own if name in self.YEAR_FIGURES else basis if name.startswith("basis_") else minimum
            into[name] = value
        super().resume_year(own)
        self.form_8606.resume(self.model.year, **basis)
        self.minimum.resume(**minimum)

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
        self.form_8606.start_year(self.model.year)
        # The year's RMD from the balance at the start of the year (the prior year-end balance).
        self.minimum.start_year(self.balance)
        # Qualified charitable distributions are made now, with the year's donations, and count toward
        # the RMD (IRC §408(d)(8)); the rest of the RMD is paid in monthly twelfths.
        self.minimum.reduce(self._make_qualified_charitable_distributions())

    def pre_step(self):
        """Take this month's share of the year's required minimum distribution."""
        self.minimum.pay_month()

    def pay_required_withdrawal(self, amount: float) -> float:
        """Distribute up to ``amount`` as the year's required minimum (ordinary income, no FICA, never penalized)."""
        rmd = self.distribute(amount, source="rmd", penalize=False)
        if rmd > 0:
            self.person.deposit_into_bank_account(
                rmd, kind=FlowKind.RMD, from_account=self, cause=f"{self.model.year} required minimum distribution"
            )
        return rmd

    def on_year_end(self):
        super().on_year_end()
        self.minimum.close_year()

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
            self.minimum.count(withdrawn)
        nontaxable = withdrawn * ratio
        if nontaxable > 0:
            _reduce_ira_basis(self.person, nontaxable)
            self.person.income.add_memo(UNTAXED_DISTRIBUTIONS, nontaxable)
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
    basis = sum(ira.nondeductible_basis for ira in iras)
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
        ira.form_8606.recover(amount * ira.nondeductible_basis / total, year)


def ira_taxable_capacity(person: Person) -> float:
    """How much taxable income draining the owner's traditional IRAs would produce (value less basis)."""
    return max(0.0, sum(ira.balance for ira in person.traditional_iras) * (1 - ira_basis_ratio(person)))
