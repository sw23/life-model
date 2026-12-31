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
from ..compensation import hopes_for_compensation
from ..income_rules import CHARITABLE_DISTRIBUTION_SOURCE, UNTAXED_DISTRIBUTIONS, add_deduction
from ..ira_year import QCD_AGE, Form8606, IRADistribution, in_dollars, own_iras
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
        #: Those the account was opened with.
        self.opened_with = amount
        #: The basis at the start of each year (line 2) and what distributions and conversions recovered (line 13).
        self.at_year_start: dict[int, float] = {}
        self.recovered: dict[int, float] = {}

    def start_year(self, year: int) -> None:
        """Keep the basis ``year`` starts with."""
        self.at_year_start[year] = self.amount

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
        deducted_after_70_half: float = 0.0,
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
            deducted_after_70_half: The owner's IRA contributions deducted for years in which they were 70½ or older, less
                what has offset qualified charitable distributions already (IRC §408(d)(8)(A); line 1 of the QCD Adjustment
                Worksheet, Pub. 590-B): as much of their next such distributions is taxed. It is the owner's, whichever
                of their IRAs says it.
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
        if deducted_after_70_half < 0:
            raise ValueError("deducted_after_70_half must be non-negative")
        if deducted_after_70_half:
            us_profile(person).deducted_after_70_half += deducted_after_70_half
        #: The owner's nondeductible contributions to this IRA (Form 8606).
        self.form_8606 = Form8606Basis(nondeductible_basis)
        self.stat_required_min_distrib = 0
        #: The year's required minimum distribution; the year's other distributions count toward it. The total of
        #: the owner's traditional IRAs can come from any of them (Treas. Reg. §1.408-8(e)), whoever holds them after
        #: the owner's death.
        iras = self.model.registries.traditional_iras
        self.minimum = YearlyMinimum(self, combined_with=lambda: [ira.minimum for ira in iras.get_all_items()])
        iras.register(person, self)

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
        before = self.contributions_ytd
        actual = super().contribute(amount, **kwargs)
        deducted = actual
        if self.model.multi_currency:
            # What came from an account in another currency arrived converted.
            deducted = in_dollars(self.model, self.contributions_ytd - before, self.currency)
        add_deduction(self.person.income, deducted, source="ira_deduction")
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
    QCD_MIN_AGE = QCD_AGE

    def _make_qualified_charitable_distributions(self) -> float:
        """Pay this year's QCD donations of the owner from this IRA (up to the year's per-person limit
        across their IRAs), in the year's first month. The owner must be 70½ at the distribution (exact
        age that month); a donor not yet 70½ gives in cash, and what goes to somebody who is no charity
        is cash too (§408(d)(8)(B)(i)). Returns the amount distributed to charity."""
        if self.person.is_deceased or self.person.age_years_fractional < self.QCD_MIN_AGE or self.balance <= 0:
            return 0.0
        limit = self.model.year_config.tax.federal.qcd_limit
        if limit is None:
            return 0.0
        record = us_profile(self.person)
        total = 0.0
        for donation in self.person.donations:
            if donation.donation_type != DonationType.QCD or not donation.qualified_charity:
                continue
            taken = donation.give_from(
                self, limit - record.charitable_distributions_ytd, cause="qualified charitable distribution"
            )
            if taken <= 0:
                continue
            record.charitable_distributions_ytd += taken
            # On Form 1040 line 4a (gross); what of it is on 4b (taxable), if anything, is the entry's amount.
            entry = IncomeEntry(
                IncomeType.PRETAX_DISTRIBUTION,
                0.0,
                gross=taken,
                source=CHARITABLE_DISTRIBUTION_SOURCE,
                month=self.model.month,
                currency=self.currency,
                source_country=self.jurisdiction.country,
                year=self.model.year,
            )
            self.person.income.append(entry)
            record.ira_year.gifts.append(entry)
            total += taken
        if total > 0:
            # As things stand now, until the year end.
            form = Form8606(self.person)
            form.finish()
            form.tax_gifts()
        return total

    def basis_ratio(self) -> float:
        """The pro-rata share of a distribution that returns basis as things stand now: the owner's basis over the value
        of all their traditional IRAs. The year's return figures it again at the year end
        (:class:`~life_model.countries.us.ira_year.Form8606`)."""
        return ira_basis_ratio(self.person)

    def distribute(self, amount: float, *, source: str = "ira", penalize: bool = True) -> float:
        """Withdraw up to ``amount`` as a distribution: the pro-rata basis share is tax-free (it reduces
        the owner's basis across their IRAs); the rest is ordinary income on the owner's ledger, plus the
        U.S. treatment's additional tax (10% before 59.5) when ``penalize``. The share is this moment's
        (:meth:`basis_ratio`) until the year end. Returns the amount withdrawn (the caller moves and posts the cash)."""
        ratio = self.basis_ratio()
        withdrawn = self.withdraw(amount)
        if withdrawn <= 0:
            return 0.0
        if source != "rmd":
            self.minimum.count(withdrawn)
        untaxed = withdrawn * ratio
        treatment, year = self.treatment(), self.model.year
        IRADistribution(
            self.person,
            withdrawn,
            self.currency,
            source=source,
            memo=UNTAXED_DISTRIBUTIONS,
            origin=self,
            penalty_rate=treatment.penalty(1.0, self.person, year) if penalize else 0.0,
        ).book(untaxed)
        if penalize and withdrawn > untaxed:
            self.person.income.add_penalty(treatment.penalty(withdrawn - untaxed, self.person, year))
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
        pro rata to the Form 8606 basis.

        In ``tax_free_basis`` it takes the year's contributions back, while there is no pay for them and only an event that
        does not say what it does may bring some (:func:`~life_model.countries.us.compensation.hopes_for_compensation`).
        What the IRAs hold counts in ``tax_deferred`` alone."""
        from ....account.classes import ClassDraw, DrawSource, draw_rank, kind_penalty_rate

        if treatment_class == "tax_free_basis":
            if not any(ira.contributions_ytd > 0 for ira in accounts) or not hopes_for_compensation(person):
                return []
            from ..tax.returned_contributions import take_back_traditional

            return [ClassDraw((draw_rank(cls.kind), 0), partial(take_back_traditional, person), list, list)]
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
    iras, model = own_iras(person), person.model
    basis = sum(in_dollars(model, ira.nondeductible_basis, ira.currency) for ira in iras)
    if basis <= 0:
        return 0.0
    value = sum(in_dollars(model, ira.balance, ira.currency) for ira in iras)
    return min(1.0, basis / value) if value > 0 else 1.0


def ira_taxable_capacity(person: Person) -> float:
    """How much taxable income draining the owner's traditional IRAs would produce (value less basis)."""
    return max(0.0, sum(ira.balance for ira in person.traditional_iras) * (1 - ira_basis_ratio(person)))
