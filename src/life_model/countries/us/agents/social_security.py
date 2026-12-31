# Copyright 2023 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

# The Social Security Administration uses a complex formula to calculate your
# Social Security benefits. Here's a simplified version of how it works:

# Calculate Your Average Indexed Monthly Earnings (AIME): The Social Security
# Administration takes your 35 highest-earning years (adjusted for inflation),
# adds them up, and then divides by the total number of months in those years
# to get your AIME.

# Apply the Bend Point Formula: The Social Security Administration then applies
# a formula to your AIME to calculate your Primary Insurance Amount (PIA). As
# of 2021, the formula is:

# 90% of the first $996 of your AIME, plus
# 32% of your AIME over $996 and up to $6,002, plus
# 15% of your AIME over $6,002
# The dollar amounts in the formula (known as "bend points") are adjusted each
# year for inflation.

# Adjust for Early or Late Retirement: If you start taking benefits before your
# full retirement age (which depends on your birth year), your monthly benefit
# will be reduced. If you delay taking benefits past your full retirement age,
# your monthly benefit will be increased.

# Cost-of-Living Adjustments (COLAs): Once you start receiving benefits, they
# will be adjusted each year for inflation based on the Consumer Price Index for
# Urban Wage Earners and Clerical Workers (CPI-W).

# The Social Security Administration has a more detailed explanation of how
# benefits are calculated.

# https://www.ssa.gov/oact/cola/piaformula.html
# https://www.ssa.gov/oact/cola/Benefits.html
# https://www.ssa.gov/oact/cola/latestCOLA.html
# https://www.ssa.gov/OACT/COLA/awiseries.html

# The program as a public pension (its record, eligibility and claim range) is
# countries/us/social_security.py, which also has the taxation of benefits (IRC §86, re-exported here as
# taxable_social_security).


import math
from collections.abc import Iterable
from typing import TYPE_CHECKING, ClassVar, NamedTuple

from ....config.financial_config import resolve_financial_config as _fin
from ....ledger import FlowKind
from ....model import Event, LifeModelAgent, snap_money
from ....people.country_profile import CountryProfile
from ....people.person import Person
from ....public_pension import CoveredYear
from ....tax.income import IncomeType
from ..ages import attained_period
from ..income_rules import (
    ledger_benefit_test_income,
    ledger_fica_wages,
    ledger_self_employment_income,
    ledger_social_security_benefits,
)
from ..profile import us_profile
from ..social_security import US_SOCIAL_SECURITY, taxable_social_security

if TYPE_CHECKING:
    from ....config.financial_config import FinancialConfig
    from ....economy import EconomyModel


def _realized_rate(economy: "EconomyModel | None", name: str, year: int, fallback: float) -> float:
    """The economy's realized ``name`` rate for ``year`` when that year has been simulated
    (start year through the current year) or its rate is given (``economy.earlier_years``), else the configured long-run
    ``fallback``.

    Projecting with only realized rates keeps a stochastic economy from being sampled ahead of the
    simulation (which would peek at future outcomes and reorder the shared random stream).
    """
    if economy is not None and economy.is_known(name, year):
        return economy.rate(name, year)
    return fallback


def get_avg_wage_index(
    year: int, config: "FinancialConfig | None" = None, *, economy: "EconomyModel | None" = None
) -> float:
    """Compute the average wage index for a given year

    Args:
        year: The year to compute the average wage index for
        config: Per-model config. Defaults to the packaged defaults.
        economy: The model's economy. Years after the published table grow by its realized wage
            growth; without it (or for unrealized years) by the configured long-run increase.

    Returns:
        The average wage index for the given year

    Raises:
        ValueError: If the year is before 1951
    """
    if year < 1951:
        raise ValueError("Average wage index is not available before 1951")

    ss_config = _fin(config).social_security
    last_year = ss_config.last_avg_wage_index_year

    if year <= last_year:
        # Years in this range are in the table
        return ss_config.avg_wage_index[year]
    else:
        # Years after this range are projected
        last_index = ss_config.avg_wage_index[last_year]
        for projected_year in range(last_year + 1, year + 1):
            growth = _realized_rate(economy, "wage_growth", projected_year, ss_config.last_avg_wage_index_increase)
            last_index *= 1 + growth / 100.0
        return last_index


def get_cost_of_living_adj(
    year: int, config: "FinancialConfig | None" = None, *, economy: "EconomyModel | None" = None
) -> float:
    """Get the cost of living adjustment for a given year

    Args:
        year: The year to get the cost of living adjustment for
        config: Per-model config. Defaults to the packaged defaults.
        economy: The model's economy. Years after the published table use its realized inflation
            (the COLA tracks CPI-W); without it (or for unrealized years) the long-run assumption.

    Returns:
        The cost of living adjustment for the given year

    Raises:
        ValueError: If the year is before 1975
    """
    if year < 1975:
        raise ValueError("Cost of living adjustment is not available before 1975")

    ss_config = _fin(config).social_security
    last_year = ss_config.last_cost_of_living_adj_year

    if year <= last_year:
        # Years in this range are in the table
        return ss_config.cost_of_living_adj[year]
    else:
        # Years after this range follow realized inflation, else the long-run assumption.
        return _realized_rate(economy, "inflation", year, ss_config.long_run_cost_of_living_adj)


def get_bend_points(
    year: int, config: "FinancialConfig | None" = None, *, economy: "EconomyModel | None" = None
) -> tuple[float, float]:
    """Get the bend points for a given year

    Args:
        year: The year to get the bend points for
        config: Per-model config. Defaults to the packaged defaults.
        economy: The model's economy. When given, bend points after the published table follow the
            statutory rule, the amounts of 1979 (the table's first year) scaled with the average wage index two years
            earlier (projected with the economy's realized wage growth); otherwise the configured long-run increase
            applies. Both are rounded to the dollar.

    Returns:
        A tuple containing the bend points for the given year

    Raises:
        ValueError: If the year is before 1979
    """
    if year < 1979:
        raise ValueError("Bend points are not available before 1979")

    ss_config = _fin(config).social_security
    last_year = ss_config.last_bend_points_year

    if year <= last_year:
        # Years in this range are in the table
        bend_point_data = ss_config.bend_points[year]
        return (float(bend_point_data[0]), float(bend_point_data[1]))
    else:
        if economy is not None:
            # 42 U.S.C. 415(a)(1)(B): bend points scale with AWI(year - 2), from the unrounded amounts of 1979.
            from_year = min(ss_config.bend_points)
            factor = get_avg_wage_index(year - 2, config, economy=economy) / get_avg_wage_index(
                from_year - 2, config, economy=economy
            )
        else:
            # Without an economy, grow the last published bend points by the configured long-run
            # increase. A 0% increase freezes them at the last published year.
            from_year = last_year
            factor = (1 + ss_config.long_run_bend_point_increase / 100.0) ** (year - last_year)
        first, second = ss_config.bend_points[from_year]
        # To the nearest dollar, 50 cents up (415(a)(1)(B)(iii)).
        return (float(math.floor(first * factor + 0.5)), float(math.floor(second * factor + 0.5)))


def get_qc_earnings_for_year(
    year: int, config: "FinancialConfig | None" = None, *, economy: "EconomyModel | None" = None
) -> int:
    """Compute the number of credits earned for a given year

    Args:
        year: The year to compute the number of credits earned for
        config: Per-model config. Defaults to the packaged defaults.

    Returns:
        The number of credits earned for the given year

    Raises:
        ValueError: If the year is before 1978
    """
    if year < 1978:
        raise ValueError("QC earnings are not available before 1978")

    ss_config = _fin(config).social_security
    credit_amt_1978 = ss_config.qc_credit_amount_1978
    avg_wage_idx_1976 = ss_config.qc_avg_wage_index_1976

    # Calculate previous year's QC amount (rounded to nearest 10 dollars)
    prev_year_amount = credit_amt_1978 * get_avg_wage_index(year - 3, config, economy=economy) / avg_wage_idx_1976
    prev_year_amount = int(round(prev_year_amount / 10.0) * 10.0)

    # Calculate current year's QC amount (rounded to nearest 10 dollars)
    curr_year_amount = credit_amt_1978 * get_avg_wage_index(year - 2, config, economy=economy) / avg_wage_idx_1976
    curr_year_amount = int(round(curr_year_amount / 10.0) * 10.0)

    # Pick the larger of the two
    return max(prev_year_amount, curr_year_amount)


def get_credits_for_year(
    year: int, earnings: float, config: "FinancialConfig | None" = None, *, economy: "EconomyModel | None" = None
) -> int:
    """Compute the number of credits earned for a given year"""
    qc_earnings = get_qc_earnings_for_year(year, config, economy=economy)
    ss_config = _fin(config).social_security
    max_credits = ss_config.max_credits_per_year
    return max(0, min(max_credits, int(earnings / qc_earnings)))


def get_credits_by_year(
    history: "Iterable[CoveredYear]",
    config: "FinancialConfig | None" = None,
    *,
    economy: "EconomyModel | None" = None,
) -> dict[int, int]:
    """The credits earned in each year of ``history``, in order: on the year's earnings together, when it has several
    entries"""
    earnings: dict[int, float] = {}
    for entry in history:
        earnings[entry.year] = earnings.get(entry.year, 0.0) + entry.amount
    return {year: get_credits_for_year(year, earnings[year], config, economy=economy) for year in sorted(earnings)}


def _next_month(period: tuple[int, int]) -> tuple[int, int]:
    """The ``(year, month)`` after ``period``."""
    year, month = period
    return (year + 1, 1) if month == 12 else (year, month + 1)


# Property accessors for configuration values
def get_min_eligible_credits(config: "FinancialConfig | None" = None) -> int:
    """Get minimum eligible credits from configuration"""
    return _fin(config).social_security.min_eligible_credits


def get_max_credits_per_year(config: "FinancialConfig | None" = None) -> int:
    """Get maximum credits per year from configuration"""
    return _fin(config).social_security.max_credits_per_year


def get_max_years_of_income(config: "FinancialConfig | None" = None) -> int:
    """Get maximum years of income from configuration"""
    return _fin(config).social_security.max_years_of_income


def get_min_early_retirement_age(config: "FinancialConfig | None" = None) -> int:
    """Get minimum early retirement age from configuration"""
    return _fin(config).social_security.min_early_retirement_age


def get_normal_retirement_age(config: "FinancialConfig | None" = None) -> int:
    """Get normal retirement age from configuration"""
    return _fin(config).social_security.normal_retirement_age


def get_delayed_retirement_credit(config: "FinancialConfig | None" = None, birth_year: int | None = None) -> float:
    """The delayed retirement credit, percent a year: the one of ``birth_year`` when given (it is lower for births before
    1943), else the current one"""
    ss_config = _fin(config).social_security
    if birth_year is not None:
        for last_year, percent in ss_config.delayed_retirement_credit_through_birth_year:
            if birth_year <= last_year:
                return percent
    return ss_config.delayed_retirement_credit


def get_max_delayed_retirement_credit_age(config: "FinancialConfig | None" = None) -> int:
    """Get maximum delayed retirement credit age from configuration"""
    return _fin(config).social_security.max_delayed_retirement_credit_age


class Income(CoveredYear):
    """One year of the Social Security coverage record (covered earnings, capped at the wage base)."""

    def __init__(self, year: int, amount: float):
        """Create an income record for a given year

        Args:
            year: The year of the income record
            amount: The amount of income for the given year
        """
        self.year = year
        self.amount = amount

    def _repr_html_(self):
        return f"<p>{self.year}: ${self.amount}</p>"

    def get_credits(self, config: "FinancialConfig | None" = None, economy: "EconomyModel | None" = None) -> int:
        """Compute the number of credits earned for a given year"""
        return get_credits_for_year(self.year, self.amount, config, economy=economy)

    def get_indexed_amount(
        self,
        person_age_60_year: int,
        config: "FinancialConfig | None" = None,
        economy: "EconomyModel | None" = None,
    ) -> float:
        """Compute the indexed amount for a given year

        Args:
            person_age_60_year: The year in which the person attains age 60 (the day before the birthday)
            config: Per-model config. Defaults to the packaged defaults.

        Returns:
            The indexed amount for the given year, to the nearer cent (20 CFR 404.211(d)(3))
        """
        if self.year >= person_age_60_year:
            return self.amount
        else:
            awi_at_60 = get_avg_wage_index(person_age_60_year, config, economy=economy)
            return round(self.amount * awi_at_60 / get_avg_wage_index(self.year, config, economy=economy), 2)


def full_retirement_age(birth_year: int, config: "FinancialConfig | None" = None) -> float:
    """Full (normal) retirement age in years for a birth year (SSA's table: 65 through 1937, rising two
    months a year to 66 for 1943-54, then to 67 for 1960 and later)."""
    table = _fin(config).social_security.full_retirement_age_by_birth_year
    years, months = 65, 0
    for first_year, row_years, row_months in table:
        if birth_year >= first_year:
            years, months = row_years, row_months
    return years + months / 12


def spousal_reduction_factor(months_early: int) -> float:
    """The factor on a spousal benefit started ``months_early`` months before full retirement age:
    25/36 of 1% a month for the first 36 months, 5/12 of 1% beyond (42 U.S.C. 402(q)(1))."""
    months_early = max(0, months_early)
    reduction = min(months_early, 36) * (25 / 36) + max(0, months_early - 36) * (5 / 12)
    return 1 - reduction / 100


def earnings_test_exempt_amounts(
    year: int, config: "FinancialConfig | None" = None, *, economy: "EconomyModel | None" = None
) -> tuple[float, float]:
    """The retirement earnings test's annual ``(lower, higher)`` exempt amounts for ``year``: the
    published table, then the statutory formula (base monthly amount x AWI(year - 2) / AWI(base year),
    rounded to $10, never below the prior year's, x 12)."""
    cfg = _fin(config).social_security.earnings_test
    table = cfg.exempt_amounts
    if year in table:
        lower, higher = table[year]
        return float(lower), float(higher)
    last = max(table)
    if year < min(table):
        lower, higher = table[min(table)]
        return float(lower), float(higher)
    prior_lower, prior_higher = (amount / 12 for amount in table[last])
    for projected in range(last + 1, year + 1):
        awi = get_avg_wage_index(projected - 2, config, economy=economy)
        lower = cfg.lower_base_monthly * awi / get_avg_wage_index(cfg.lower_base_awi_year, config)
        higher = cfg.higher_base_monthly * awi / get_avg_wage_index(cfg.higher_base_awi_year, config)
        prior_lower = max(prior_lower, round(lower / 10) * 10)
        prior_higher = max(prior_higher, round(higher / 10) * 10)
    return prior_lower * 12, prior_higher * 12


class PiaBasis(NamedTuple):
    """What a primary insurance amount is figured on (42 U.S.C. 414(a), 415(b))."""

    #: The year of eligibility: its bend points, earnings indexed to two years before it, and COLAs from it on. The year the
    #: worker turns 62, or for a death before that the year of the death.
    eligibility_year: int
    #: The credits that make the worker fully insured.
    credits: int
    #: The highest years averaged.
    years: int
    #: ``(year, month)`` of the worker's death, for a survivor's benefit.
    died: tuple[int, int] | None = None


#: Before any month of a run: the month of insured status of somebody whose record does not show it.
_ALWAYS: tuple[int, int] = (0, 1)
#: After any month of a run: the claim period of somebody who does not claim on their own record.
_NEVER: tuple[int, int] = (9999, 12)


class Entitlement(NamedTuple):
    """When a claim's own benefit starts."""

    #: The month claimed for (:attr:`SocialSecurity.claim_period`).
    claimed: tuple[int, int]
    #: The first month of the benefit: the one claimed for, or the first one in which the worker is fully insured.
    start: tuple[int, int]
    #: The first month in which the worker is fully insured.
    insured: tuple[int, int]


def _to_the_dime(amount: float) -> float:
    """``amount`` cut down to a multiple of 10 cents, as a primary insurance amount is, and again after each cost-of-living
    adjustment (42 U.S.C. 415(a)(1)(A), (i)(2)(A)(ii)). An amount that is one but for binary floating point stays."""
    return math.floor(round(amount * 10, 6)) / 10


def _to_the_dollar(amount: float) -> float:
    """``amount`` cut down to a whole dollar, as average monthly earnings and every monthly benefit are (42 U.S.C. 415(e)(2),
    (g); 20 CFR 404.211(f)(3), 404.304(f)). An amount that is one but for binary floating point stays."""
    return float(math.floor(round(amount, 6)))


def _average_monthly(indexed_earnings: Iterable[float], years: int) -> float:
    """The average a month of the highest ``years`` years of ``indexed_earnings``, cut down to the dollar."""
    return _to_the_dollar(sum(sorted(indexed_earnings, reverse=True)[:years]) / (years * 12))


class SurvivorBenefit:
    """A widow(er)'s benefit for the owner of ``claim`` on the record of a spouse who died this month, ``deceased``'s
    (42 U.S.C. 402(e)-(f); 20 CFR 404.335, 404.338).

    It is the deceased's primary insurance amount with its COLAs (:meth:`SocialSecurity.survivor_pia`), and the delayed credits the deceased had earned by
    their claim or death. It starts the month after the death (the model pays the deceased for the month of death), at
    60, or at the claim's ``survivor_claim_age``, whichever is last, without waiting for the survivor's own claim. A
    start before the survivor's full retirement age reduces it, and after an early claim by the deceased it is at most
    the larger of what they would be getting and 82.5% of the primary insurance amount."""

    def __init__(self, claim: "SocialSecurity", deceased: "SocialSecurity", death: tuple[int, int] | None = None):
        self.claim = claim
        self.deceased = deceased
        #: ``(year, month)`` of the death: this month, or one before the run.
        self.death_period: tuple[int, int] = death or (claim.model.year, claim.model.month)
        #: The last month of an ended marriage made before 60, given for one before the run.
        self.remarried_until: tuple[int, int] | None = None
        #: Benefits the deceased was overpaid, still to be withheld from this one (:meth:`SocialSecurity.settle_at_death`).
        self.withholding_due = 0.0
        # The deceased's PIA by year (it changes with COLAs only at year boundaries).
        self._pia_by_year: dict[int, float] = {}

    @property
    def start_period(self) -> tuple[int, int]:
        """``(year, month)`` of the first benefit."""
        claim = self.claim
        start = max(
            _next_month(self.death_period), claim._attained_period(claim.model.config.social_security.survivor_min_age)
        )
        for barred_through in (claim._barred_through, self.remarried_until):
            if barred_through is not None:
                # Not entitled while a marriage made before 60 lasts (42 U.S.C. 402(e)(1)(A), (q)(6)(A)(iii)).
                start = max(start, _next_month(barred_through))
        if claim.survivor_claim_age is not None:
            start = max(start, claim.person.get_period_at_age(claim.survivor_claim_age))
        return start

    @property
    def is_payable(self) -> bool:
        """Whether it is paid this month: started, and not ended by a remarriage before 60."""
        model = self.claim.model
        return (model.year, model.month) >= self.start_period and not self.claim.remarried_early

    @property
    def months_withheld(self) -> int:
        """The months the earnings test has charged (:attr:`SocialSecurity.months_charged`) that do not count as early
        now: from 62 on those before 62, and from the survivor's full retirement age on all of them before it (42 U.S.C.
        402(q)(1)(B)(ii), (7)(A); 20 CFR 404.412)."""
        claim, model = self.claim, self.claim.model
        now = (model.year, model.month)
        for end in (claim._attained_period(claim.survivor_full_retirement_age), claim._attained_period(62)):
            if now >= end:
                return claim.months_charged_in(self.start_period, end)
        return 0

    def reduction_factor(self) -> float:
        """The factor for starting before the survivor's full retirement age: 28.5% off at 60, in equal steps a month
        (42 U.S.C. 402(q)(1); 20 CFR 404.410(c))."""
        claim = self.claim
        config = claim.model.config.social_security
        fra_year, fra_month = claim._attained_period(claim.survivor_full_retirement_age)
        year, month = self.start_period
        months_early = (fra_year - year) * 12 + fra_month - month - self.months_withheld
        most = round((claim.survivor_full_retirement_age - config.survivor_min_age) * 12)
        return 1 - config.survivor_max_reduction_percent / 100 * max(0, months_early) / most

    def _amounts(self) -> tuple[float, float]:
        """This year's ``(amount, limit)`` before the reduction for age (:meth:`SocialSecurity.survivor_amounts`)."""
        year = self.claim.model.year
        pia = self._pia_by_year.get(year)
        if pia is None:
            pia = self._pia_by_year[year] = self.deceased.survivor_pia(
                year,
                self.death_period,
                self.claim._attained_period(self.claim.model.config.social_security.survivor_min_age),
            )
        return self.deceased.survivor_amounts(pia, self.death_period)

    def monthly_amount(self) -> float:
        """This month's benefit."""
        amount, limit = self._amounts()
        return _to_the_dollar(min(amount * self.reduction_factor(), limit))

    def is_due_at_62(self, period: tuple[int, int]) -> bool:
        """Whether the person would have been entitled to it in the month ``period`` at 62, on application: the deceased was
        insured, and the person's own benefit, if it had started, is less than the deceased's primary insurance amount (42
        U.S.C. 402(e)(1)(D), 416(b)(3)(A))."""
        claim = self.claim
        own = claim.own_benefit() if claim.is_entitled and claim.entitlement_period <= period else 0.0
        return self.death_period <= period and own < self._amounts()[0]


class LateSpouse:
    """The owner of the Social Security record of somebody who died before the run: what :class:`SocialSecurity` asks of
    a person who no longer earns, claims or files."""

    is_deceased = True
    spouse = None
    children: tuple = ()
    retirement_age = math.inf

    def __init__(self, survivor: Person, birth: tuple[int, int], birth_day: int | None, death: tuple[int, int]):
        self.model = survivor.model
        self.name = f"{survivor.name}'s late spouse"
        self.birth_year, self.birth_month = birth
        self.birth_day = birth_day
        self.death_period = death
        self.public_pension_claims: dict[str, SocialSecurity] = {}
        self._profiles = {"US": CountryProfile(self, "US")}  # type: ignore[arg-type]

    #: ``(year, month)`` of an age, as for the living.
    get_period_at_age = Person.get_period_at_age


class SocialSecurity(LifeModelAgent):
    """Social Security benefits: a monthly benefit from the month the person reaches
    ``withdrawal_start_age`` (exact age) and is fully insured, at the year's primary insurance amount (with COLAs).

    Optional refinements: the PIA from the SSA statement (``pia_override``), full retirement age by birth
    year (``fra_from_birth_year``), the spousal benefit (``spousal_benefit``) and the retirement earnings
    test (``earnings_test``).

    It is the person's claim on the U.S. public pension program
    (:class:`~life_model.countries.us.social_security.USSocialSecurity`, :attr:`pension`): registered in
    ``person.public_pension_claims["social_security"]``, with the claim interface (:attr:`claim_age`,
    :attr:`claim_period`, :meth:`claim`, :attr:`statement_estimate`, :attr:`survivor_floor`). Its earnings record
    is the program's coverage record (:attr:`record`, in the person's U.S. profile), which U.S. jobs write;
    ``income_history`` and ``earnings_history`` are views of it."""

    # The earnings test reads the year's earnings before the income ledger is cleared (20).
    STEP_PRIORITY: ClassVar[dict[str, int]] = {"pre_step": -1, "on_year_end": 15}
    #: The program this is a claim on, and its name.
    pension: ClassVar = US_SOCIAL_SECURITY
    program: ClassVar[str] = US_SOCIAL_SECURITY.program

    def __init__(
        self,
        owner: Person,
        claim_age: float | None = None,
        earnings_history: list[Income] | list[tuple[int, float]] | None = None,
        *,
        pia_override_monthly: float | None = None,
        fra_from_birth_year: bool = False,
        spousal_benefit: bool = False,
        earnings_test: bool = False,
        survivor_claim_age: float | None = None,
        statement_year: int | None = None,
    ):
        """Models Social Security benefits for a person

        Args:
            owner: The person for whom to model Social Security benefits
            claim_age: The age at which the person starts claiming benefits (the
                ``withdrawal_start_age`` attribute); ``math.inf`` for a claim to a widow(er)'s benefit only, without one
                on the person's own record (:meth:`claim` makes it later)
            earnings_history: The person's covered earnings by year
            pia_override_monthly: The monthly benefit at full retirement age from the SSA statement, in today's
                (the model start's, or ``statement_year``'s) dollars, instead of computing the PIA from ``income_history``
                (keyword-only). It is wage-indexed to the year the person turns 62 (the
                statement's "today's dollars" are wage-indexed), then gets the COLAs. The statement's
                estimate assumes work until full retirement age at the latest earnings; with an
                ``earnings_history`` too, the override is scaled by the ratio of the PIA recomputed from
                the earnings actually recorded (the history plus the simulated wages, zeros once retired)
                to the PIA of the statement's assumption (the history plus the latest year's earnings,
                wage-indexed, every year until full retirement age) -- SSA's own method of zero years.
                Without a history the override is used as is (it overstates an early retiree's benefit).
            statement_year: The year of the statement ``pia_override_monthly`` is from, in whose dollars it is (the model's
                first year by default). The statement's record is then the ``earnings_history`` of the years before it, and
                later years in it are what was earned since.
            fra_from_birth_year: Use the full retirement age of the person's birth year (66 and 6
                months for 1957, ...) instead of the configured ``normal_retirement_age``.
            spousal_benefit: Pay the spousal benefit: once both spouses have claimed and been married a year
                (:attr:`spousal_marriage_period`), half the spouse's PIA less this person's own PIA with its delayed
                credits (when positive), reduced for each month it starts before full retirement age (no delayed credits
                on the spouse's PIA). A remarried widow(er) is paid the larger of it and the widow(er)'s benefit.
            earnings_test: Withhold benefits before full retirement age when earnings exceed the year's
                exempt amount ($1 for $2; $1 for $3 in the year of FRA, counting earnings before
                that month). The excess is charged to the year's checks from the first on, and in the first year with a
                month of benefits and little or no work only to the months of work. It is withheld from the checks
                after the year's end (or after FRA), whole checks first; at full retirement age the reduction is
                recomputed without the months charged.
            survivor_claim_age: The age to start a widow(er)'s benefit at if a spouse dies (60 or later). By default
                it starts as soon as it can be paid, the month after the death or at 60, reduced for each month
                before full retirement age. The own benefit still starts at ``claim_age``; the larger is paid.

        Raises:
            ValueError: If the withdrawal start age is before the earliest age for early withdrawal, or
                ``survivor_claim_age`` before the earliest age for a widow(er)'s benefit
        """
        person, withdrawal_start_age, income_history = owner, claim_age, earnings_history
        super().__init__(person.model)
        self.person = person
        self.withdrawal_start_age = withdrawal_start_age or person.retirement_age
        self.pia_override = pia_override_monthly
        self.fra_from_birth_year = fra_from_birth_year
        self.spousal_benefit = spousal_benefit
        self.earnings_test = earnings_test
        self.survivor_claim_age = survivor_claim_age
        #: The year of the statement that the PIA override is from, in whose dollars it is.
        self.statement_year = self.model.start_year if statement_year is None else statement_year
        #: Benefits still to withhold under the earnings test.
        self.withholding_due = 0.0
        #: The ``(year, month)`` of each benefit the earnings test has charged excess earnings to, in full or in part.
        self.months_charged: list[tuple[int, int]] = []
        #: The same of each spousal benefit charged with the excess earnings of the spouse it is paid on.
        self.spousal_months_charged: list[tuple[int, int]] = []
        #: ``(year, month)`` the own benefit started in, when that is later than the claim and the record say.
        self.benefit_start: tuple[int, int] | None = None
        #: The first year with a month of benefits and little or no work, whose months without work are not charged.
        self.grace_year: int | None = None
        # The last year whose earnings test was made.
        self._tested_year: int | None = None
        # This year, by month: the earnings to date, the benefit before withholding, the spousal part of it, what a
        # spouse's excess earnings have taken of that part, and the months with a business.
        self._earnings_by_month: dict[int, float] = {}
        self._benefits_by_month: dict[int, float] = {}
        self._spousal_by_month: dict[int, float] = {}
        self._charged_by_month: dict[int, float] = {}
        self._self_employed_months: set[int] = set()
        self.stat_benefits_withheld = 0.0

        entries = []
        if income_history is not None and len(income_history):
            for income in income_history:
                if isinstance(income, Income):
                    entries.append(income)
                else:
                    entries.append(Income(income[0], income[1]))
        #: The coverage record (a fresh one, in the person's U.S. profile, starting from the statement's years).
        self.record = US_SOCIAL_SECURITY.attach(person, entries)
        #: The statement's earnings record when a PIA override comes with one: the override is then scaled
        #: for the years the run does not work before full retirement age (see ``pia_override_monthly``).
        self._statement_history: list[tuple[int, float]] | None = None
        if pia_override_monthly is not None and self.income_history:
            self._statement_history = [
                (income.year, income.amount)
                for income in self.income_history
                if statement_year is None or income.year < statement_year
            ]

        if self.withdrawal_start_age < get_min_early_retirement_age(self.model.config):
            raise ValueError("Withdrawal start age cannot be before early retirement age")

        survivor_min_age = self.model.config.social_security.survivor_min_age
        if survivor_claim_age is not None and survivor_claim_age < survivor_min_age:
            raise ValueError(f"A survivor's benefit cannot start before age {survivor_min_age}")

        #: The widow(er)'s benefits on the records of spouses who died (:meth:`add_survivor_benefit`).
        self.survivor_benefits: list[SurvivorBenefit] = []
        #: ``(year, month)`` of the wedding (:meth:`note_marriage`); None for a marriage at least a year old at the start.
        self.married_in: tuple[int, int] | None = None
        # Whether a widow(er)'s benefit in the month before the wedding makes a year of marriage unnecessary.
        self._widowed_before_marriage = False
        # The spouse the person had when last under the earliest age for a widow(er)'s benefit.
        self._early_spouse: Person | None = None
        # The last month so far in a marriage to them, which bars that benefit.
        self._barred_through: tuple[int, int] | None = None
        # The year's PIA, before the adjustment for the claim age (it changes only at year boundaries): {year: pia}.
        self._pia_by_year: dict[int, float] = {}
        # The own benefit's start, once it has started, and the last month claimed for in which it had not.
        self._entitled: Entitlement | None = None
        self._last_uninsured: tuple[int, int] | None = None

        # Register social security
        self.person.public_pension_claims[self.program] = self

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Withdrawal Start Age: {self.withdrawal_start_age}</li>"
        desc += f"<li>Years of Work: {len(self.income_history)}</li>"
        desc += "</ul>"
        return desc

    @property
    def income_history(self) -> list[Income]:
        """The coverage record's years (:attr:`record`'s entries: the statement's, then the simulated years)."""
        return self.record.entries

    @income_history.setter
    def income_history(self, value: list[Income]) -> None:
        self.record.entries = value

    @property
    def earnings_history(self) -> list[Income]:
        """The covered earnings by year (the constructor's ``earnings_history`` plus the simulated years): a view
        of the coverage record, the same list as :attr:`income_history`."""
        return self.record.entries

    def add_income_for_year(self, amount: float, year: int | None = None):
        """Add income to the person's income history

        Args:
            amount: The amount of income to add
            year: The year to add the income for. If not specified, the current year is used
        """
        # The record caps the year at its Social Security wage base, read from the same per-year config FICA
        # uses, so the payroll-tax base and the AIME base are one source (including inflation-projected
        # future years).
        self.record.add(amount, year or self.model.year)

    # The claim interface (``life_model.insurance.public_pension.PublicPensionClaim``'s names).

    @property
    def claim_age(self) -> float:
        """The age benefits start at (``withdrawal_start_age``)."""
        return self.withdrawal_start_age

    @claim_age.setter
    def claim_age(self, value: float) -> None:
        self.withdrawal_start_age = value

    @property
    def statement_estimate(self) -> float | None:
        """The program's statement estimate: the SSA statement's monthly benefit at full retirement age
        (``pia_override_monthly``)."""
        return self.pia_override

    @property
    def survivor_floor(self) -> float:
        """This month's widow(er)'s benefit (0 without one): the larger, after more than one death."""
        benefit = self._payable_survivor_benefit
        return 0.0 if benefit is None else benefit.monthly_amount()

    @property
    def _payable_survivor_benefit(self) -> SurvivorBenefit | None:
        """The widow(er)'s benefit paid this month (the first of the largest)."""
        payable = [b for b in self.survivor_benefits if b.is_payable]
        return max(payable, key=lambda b: b.monthly_amount(), default=None)

    def add_survivor_benefit(self, deceased: "SocialSecurity") -> None:
        """Entitle the person to a widow(er)'s benefit on the record of the spouse who died this month."""
        benefit = SurvivorBenefit(self, deceased)
        benefit.withholding_due, deceased.withholding_due = deceased.withholding_due, 0.0
        self.survivor_benefits.append(benefit)
        if benefit.withholding_due > 0:
            money = self.model.format_money(benefit.withholding_due)
            self.model.event_log.add(
                Event(
                    f"{money} of {deceased.person.name}'s Social Security benefits was overpaid: withheld from "
                    f"{self.person.name}'s benefit on the same record"
                )
            )

    def add_earlier_survivor_benefit(
        self, deceased: "LateSpouseClaim", remarried_until: tuple[int, int] | None = None
    ) -> None:
        """Entitle the person to a widow(er)'s benefit on the record of a spouse who died before the run."""
        benefit = SurvivorBenefit(self, deceased, deceased.person.death_period)
        benefit.withholding_due, benefit.remarried_until = deceased.withholding_due, remarried_until
        self.survivor_benefits.append(benefit)

    def note_marriage(self, month: tuple[int, int] | None) -> None:
        """The person marries in ``month``: this month, or one before the run (None: long before it)."""
        self.married_in = month
        if month is not None and month < self._attained_period(self.model.config.social_security.survivor_min_age):
            self._early_spouse = self.person.spouse
        self._widowed_before_marriage = month is not None and any(b.is_due_at_62(month) for b in self.survivor_benefits)

    @property
    def spousal_marriage_period(self) -> tuple[int, int]:
        """The first month the marriage lets a spousal benefit be paid for: that of the first anniversary (42 U.S.C.
        416(b), (f)); for somebody who could have had a widow(er)'s benefit the month before the wedding, the one after it
        (that of the wedding has been paid by then); or that of the birth of the couple's child (20 CFR 404.330(a)). A
        child born before the wedding is not known to be of both."""
        married = self.married_in
        if married is None:
            return _ALWAYS
        if self._widowed_before_marriage:
            return _next_month(married)
        person = self.person
        couple = [person] if person.spouse is None else [person, person.spouse]
        births = [(child.birth_year, child.birth_month or 12) for parent in couple for child in parent.children]
        return min([(married[0] + 1, married[1]), *(birth for birth in births if birth >= married)])

    @property
    def remarried_early(self) -> bool:
        """Whether the person is in a marriage made before 60, which bars a widow(er)'s benefit while it lasts
        (20 CFR 404.335(e))."""
        spouse = self.person.spouse
        return spouse is not None and spouse is self._early_spouse

    def ended_early_marriage(self, since: tuple[int, int]) -> tuple[int, int] | None:
        """``(year, month)`` that a marriage made before 60, after the death in ``since``, ended in, if one has."""
        barred = self._barred_through
        return barred if barred is not None and barred > since and not self.remarried_early else None

    def claim(self, age: float | None = None) -> None:
        """Claim at ``age`` (default: now, at the exact age), no earlier than the earliest retirement age; the
        year's benefit is recomputed."""
        earliest = float(get_min_early_retirement_age(self.model.config))
        self.withdrawal_start_age = max(self.person.age_years_fractional if age is None else age, earliest)
        self._pia_by_year.clear()

    @property
    def is_survivor_only(self) -> bool:
        """Whether the claim is only to a widow(er)'s benefit: that of somebody without a claim when the spouse died
        (``USSocialSecurity.survivor_claim``)."""
        return math.isinf(self.withdrawal_start_age)

    @property
    def withdrawal_start_year(self) -> int:
        """Returns the year in which the person starts withdrawing Social Security benefits"""
        return self.entitlement_period[0]

    @property
    def earliest_claim_period(self) -> tuple[int, int]:
        """``(year, month)`` of the first month benefits can be paid for: the first month the person is 62 throughout
        (20 CFR 404.311; an age is attained the day before the birthday, 20 CFR 404.2(c)(4)). That is the birth month
        of the year of 62 for a birthday on the 1st or 2nd, else the month after; without a day of birth
        (``Person.birth_day``) the month after."""
        year, month = self.person.get_period_at_age(get_min_early_retirement_age(self.model.config))
        if getattr(self.person, "birth_day", None) in (1, 2):
            return year, month
        return _next_month((year, month))

    @property
    def claim_period(self) -> tuple[int, int]:
        """``(year, month)`` claimed for: the month the person's exact age reaches
        ``withdrawal_start_age`` (January of that year for a whole-year age and a January birth), and no earlier than
        :attr:`earliest_claim_period` (a claim "at 62" starts in the first legal month). The own benefit starts then, or
        when the person is insured (:attr:`entitlement_period`). A claim to a widow(er)'s benefit only never gets there."""
        if self.is_survivor_only:
            return _NEVER
        return max(self.person.get_period_at_age(self.withdrawal_start_age), self.earliest_claim_period)

    @property
    def is_claiming(self) -> bool:
        """Whether the person has claimed (their own benefit also needs insured status, :attr:`is_entitled`)."""
        return (self.model.year, self.model.month) >= self.claim_period

    @property
    def insured_period(self) -> tuple[int, int] | None:
        """``(year, month)`` from which the record makes the person fully insured: the first month of the quarter of the
        40th credit, a year's credits going to its first quarters (42 U.S.C. 414(a); 20 CFR 404.143(b), 404.145). None
        while the record is short of it."""
        config, economy = self.model.config, self.model.economy
        needed = get_min_eligible_credits(config)
        for year, earned in get_credits_by_year(self.income_history, config, economy=economy).items():
            if earned >= needed:
                return year, max(1, 3 * needed - 2)
            needed -= earned
        return None

    @property
    def _entitlement(self) -> Entitlement | None:
        """When the own benefit starts, on the record so far; None while the person is not insured. A statement's benefit
        without a record, or a totalization agreement, insures without a date.

        A benefit cannot start before the person is insured (42 U.S.C. 402(a)(1)). When a run sees the last credit only
        after its quarter has begun, the benefit starts that month, and is reduced from that month: before full
        retirement age it is not paid for earlier ones (20 CFR 404.621(a)(3))."""
        claimed = self.claim_period
        if self._entitled is not None and self._entitled.claimed == claimed:
            return self._entitled
        insured = self.insured_period
        if self.pia_override is not None and not self._statement_history:
            insured = _ALWAYS
        elif insured is None:
            if not (self.model.multi_country and US_SOCIAL_SECURITY.eligible(self.person, self.model.year)):
                return None
            insured = _ALWAYS
        start = max(claimed, insured)
        if self._last_uninsured is not None:
            start = max(start, _next_month(self._last_uninsured))
        if self.benefit_start is not None:
            start = max(start, self.benefit_start)
        return Entitlement(claimed, start, insured)

    @property
    def late_start(self) -> tuple[int, int] | None:
        """``(year, month)`` the own benefit started in, if it has started and later than the claim and the record say."""
        entitlement = self._entitled
        if entitlement is None or entitlement.start == max(entitlement.claimed, entitlement.insured):
            return None
        return entitlement.start

    @property
    def entitlement_period(self) -> tuple[int, int]:
        """``(year, month)`` of the first own benefit: the month claimed for, or the first one in which the person is fully
        insured (the month claimed for while they are not)."""
        entitlement = self._entitlement
        return self.claim_period if entitlement is None else entitlement.start

    @property
    def is_entitled(self) -> bool:
        """Whether the person's own benefit has started: claimed, and fully insured."""
        if not self.is_claiming:
            return False
        entitlement = self._entitlement
        return entitlement is not None and (self.model.year, self.model.month) >= entitlement.start

    def get_indexed_income_history(self) -> list[float]:
        """Computes indexed earnings for a person"""
        index_year = self._retirement_basis.eligibility_year - 2
        return [x.get_indexed_amount(index_year, self.model.config, self.model.economy) for x in self.income_history]

    @property
    def _retirement_basis(self) -> PiaBasis:
        """The basis of the person's own benefit: the year they attain 62, 40 credits and the highest 35 years."""
        config = self.model.config
        return PiaBasis(self._attained_period(62)[0], get_min_eligible_credits(config), get_max_years_of_income(config))

    def _death_basis(self, period: tuple[int, int]) -> PiaBasis:
        """The basis after a death in ``period``, before 62: a credit for each year after that of age 21 and before the
        death (at least 6), and those years less 5 (at least 2) averaged, from the year of death (42 U.S.C. 414(a)(1),
        415(b)(2)-(3); 20 CFR 404.110, 404.211, 404.212)."""
        full = self._retirement_basis
        elapsed = period[0] - self._attained_period(21)[0] - 1
        return PiaBasis(period[0], min(max(6, elapsed), full.credits), min(max(2, elapsed - 5), full.years), period)

    def get_aime(
        self,
        history: "list[Income] | None" = None,
        basis: PiaBasis | None = None,
        through: int | None = None,
    ) -> float:
        """Computes Average Indexed Monthly Earnings (AIME) for a person (from ``history``, default the
        earnings record, up to the year ``through`` when given; on ``basis``, default the one of the person's own
        benefit)"""
        basis = basis or self._retirement_basis

        # Make sure the person has enough credits to be eligible (those of a year after ``through`` count too: a credit
        # insures from the quarter it is earned in), and that no quarter that begins after a death is one of coverage
        # (20 CFR 404.146(b)).
        history = self.income_history if history is None else history
        config = self.model.config
        credits = get_credits_by_year(history, config, economy=self.model.economy)
        if basis.died is not None and basis.died[0] in credits:
            year, month = basis.died
            credits[year] = min(credits[year], (month + 2) // 3)
        if sum(credits.values()) < basis.credits:
            return 0
        if through is not None:
            history = [x for x in history if x.year <= through]

        # Average the highest 35 values of the list
        index_year = basis.eligibility_year - 2
        indexed_earnings = [x.get_indexed_amount(index_year, config, self.model.economy) for x in history]
        return _average_monthly(indexed_earnings, basis.years)

    def _formula_pia(self, aime: float, year_of_age_62: int) -> float:
        """The PIA formula (the bend points of the year the person turns 62) on ``aime``, truncated to the dime."""
        bend_points = get_bend_points(year_of_age_62, self.model.config, economy=self.model.economy)
        pia = min(aime, bend_points[0]) * 0.9
        pia += min(max(0, aime - bend_points[0]), bend_points[1] - bend_points[0]) * 0.32
        pia += max(0, aime - bend_points[1]) * 0.15
        return _to_the_dime(pia)

    def statement_assumed_history(self) -> list[Income]:
        """The earnings record an SSA statement's estimate assumes: the statement's history plus, for every year from the
        statement's until the year before full retirement age, the latest year's earnings (wage-indexed, capped at each
        year's wage base). Empty without a statement history."""
        if not self._statement_history:
            return []
        record = self._statement_history
        config, economy = self.model.config, self.model.economy
        history = [Income(year, amount) for year, amount in record]
        last_year, last_amount = max(((year, amount) for year, amount in record if amount > 0), default=(None, 0.0))
        if last_year is None:
            return history
        fra_year = self._fra_period()[0]
        known = {year for year, _ in record}
        for year in range(max(self.statement_year, last_year + 1), fra_year):
            if year in known:
                continue
            amount = (
                last_amount
                * get_avg_wage_index(year, config, economy=economy)
                / get_avg_wage_index(last_year, config, economy=economy)
            )
            cap = self.model.config_for_year(year).tax.fica.social_security_max_income
            history.append(Income(year, min(amount, cap)))
        return history

    def override_scale(self, basis: PiaBasis | None = None, through: int | None = None) -> float:
        """The factor applied to the statement's PIA override for the years actually worked: the PIA from the
        recorded earnings (:meth:`get_aime` on ``basis`` and ``through``) over the PIA of the statement's
        assumed record (1.0 without a statement history)."""
        if not self._statement_history:
            return 1.0
        year_of_age_62 = self._retirement_basis.eligibility_year
        assumed = self._formula_pia(self.get_aime(self.statement_assumed_history()), year_of_age_62)
        if assumed <= 0:
            return 1.0
        year = year_of_age_62 if basis is None else basis.eligibility_year
        recorded = self._formula_pia(self.get_aime(basis=basis, through=through), year)
        if year != year_of_age_62:
            # The two are in the wages of different years: compare them in those of ``year``.
            config, economy = self.model.config, self.model.economy
            assumed *= get_avg_wage_index(year - 2, config, economy=economy)
            assumed /= get_avg_wage_index(year_of_age_62 - 2, config, economy=economy)
        return recorded / assumed

    def statement_benefit(self, year: int) -> float | None:
        """The statement's benefit (``pia_override_monthly``) in the dollars of ``year``: grown by the average wage index to
        the year the person turns 62, then by the cost-of-living adjustments. None without one."""
        given, given_in = self.pia_override, self.statement_year
        if given is None or year == given_in:
            return given
        config, economy = self.model.config, self.model.economy
        eligibility_year = self._retirement_basis.eligibility_year
        pia, first_cola_year = float(given), given_in
        if given_in < eligibility_year:
            pia *= get_avg_wage_index(min(year, eligibility_year) - 2, config, economy=economy)
            pia /= get_avg_wage_index(given_in - 2, config, economy=economy)
            first_cola_year = eligibility_year
            if year >= eligibility_year:
                pia = _to_the_dime(pia)
        for cola_year in range(first_cola_year, year):
            pia = _to_the_dime(pia * (1 + get_cost_of_living_adj(cola_year, config, economy=economy) / 100.0))
        return round(pia, 2)

    @property
    def normal_retirement_age(self) -> float:
        """Full retirement age: the birth year's (``fra_from_birth_year``; a person born on January 1st takes the
        previous year's, having attained every age on December 31st, SSA POMS RS 00615.003) or the configured one."""
        if self.fra_from_birth_year:
            return full_retirement_age(self._fra_birth_year, self.model.config)
        return get_normal_retirement_age(self.model.config)

    @property
    def survivor_full_retirement_age(self) -> float:
        """Full retirement age for a widow(er)'s benefit: the one for a birth two years earlier (42 U.S.C. 416(l): it goes
        by the year the person turns 60, not 62; 20 CFR 404.409(b)), or the configured one."""
        if self.fra_from_birth_year:
            return full_retirement_age(self._fra_birth_year - 2, self.model.config)
        return get_normal_retirement_age(self.model.config)

    @property
    def _fra_birth_year(self) -> int:
        """The birth year full retirement age goes by: the year before for a birth on January 1st."""
        person = self.person
        first_of_january = person.birth_month == 1 and getattr(person, "birth_day", None) == 1
        return person.birth_year - 1 if first_of_january else person.birth_year

    def _attained_period(self, age: float) -> tuple[int, int]:
        """``(year, month)`` the person attains ``age`` (20 CFR 404.2(c)(4))."""
        return attained_period(self.person, age)

    def _fra_period(self) -> tuple[int, int]:
        """``(year, month)`` the person reaches full retirement age."""
        return self._attained_period(self.normal_retirement_age)

    def get_early_delayed_pia(self, pia: float) -> float:
        """Computes the early or delayed PIA for a person

        Args:
            pia: The person's primary insurance amount

        Returns:
            PIA adjusted for early or delayed retirement
        """
        return pia * self.claim_adjustment()

    def claim_adjustment(self, period: tuple[int, int] | None = None) -> float:
        """The factor on the PIA for the claim age in the month ``period`` (default this month; at the earliest the first
        month of the benefit): the early reduction (less the months the earnings test charged, from full retirement age)
        or the delayed retirement credits (1.0 at full retirement age)."""
        # Apply early/delayed retirement credits
        # https://www.ssa.gov/oact/quickcalc/early_late.html
        fra = self._fra_period()
        start = self.entitlement_period
        period = max(period or (self.model.year, self.model.month), start)
        # Whole months between the first month of entitlement and full retirement age.
        months = (fra[0] - start[0]) * 12 + fra[1] - start[1]
        if months > 0:
            # Reduce for early withdrawal: the months from the first month of entitlement to full retirement age
            # (42 U.S.C. 402(q); 20 CFR 404.410).
            months_early = months
            if period >= fra:
                # Adjustment of the reduction factor at FRA: the months subject to deductions no longer count as
                # early, those charged in part too (42 U.S.C. 402(q)(7)(A); 20 CFR 404.412(a)(1)).
                months_early = max(0, months_early - self.months_withheld)
            reduction_pct = min(months_early, 36) * 0.01 * (5 / 9)
            reduction_pct += max(0, months_early - 36) * 0.01 * (5 / 12)
            return 1 - reduction_pct
        return self._delayed_credit_factor(start, period)

    def _delayed_credit_factor(self, end: tuple[int, int], period: tuple[int, int] | None = None) -> float:
        """The factor for going without a benefit until ``end``: a credit for each month before it in which the person was
        at full retirement age, under the maximum age and fully insured, at the rate of their birth year (42 U.S.C.
        402(w); 20 CFR 404.313).

        In the month ``period`` of a benefit that starts in ``end`` those of the year of ``end`` still wait: they count
        from the next January, or from the maximum age (402(w)(3); 404.313(c)(3)). Without a ``period`` all count."""
        config = self.model.config
        most = self._attained_period(get_max_delayed_retirement_credit_age(config))
        if period is not None and end < most and period < min(most, (end[0] + 1, 1)):
            end = (end[0], 1)
        entitlement = self._entitlement
        first = max(self._fra_period(), _ALWAYS if entitlement is None else entitlement.insured)
        last = min(end, most)
        months_delayed = max(0, (last[0] - first[0]) * 12 + last[1] - first[1])
        return 1 + months_delayed * (get_delayed_retirement_credit(config, self._fra_birth_year) / (100 * 12))

    def survivor_amounts(self, pia: float, period: tuple[int, int]) -> tuple[float, float]:
        """``(amount, limit)`` for a widow(er) of this person at a death in ``period``, from the year's ``pia``: the
        benefit at the widow(er)'s full retirement age before the limit, and the limit an early claim sets, the larger of
        this person's own benefit and 82.5% of the PIA (42 U.S.C. 402(e)(2)(C)-(D); 20 CFR 404.338). A claim planned for
        after the death counts for nothing: past full retirement age the credits run to the death."""
        start = self.entitlement_period
        if start > period or start >= self._fra_period():
            # All the credits count for a widow(er) at once, those of the year of the death too (20 CFR 404.313(e)(1)).
            # The increase is cut to the dime before a reduction is taken from the sum (20 CFR 404.313(b)(1)). The PIA is
            # a multiple of 10 cents, so cutting the sum does that.
            return _to_the_dime(pia * self._delayed_credit_factor(min(start, period))), math.inf
        least = self.model.config.social_security.survivor_limit_percent / 100
        return pia, pia * max(self.claim_adjustment(), least)

    def _totalized_pia(self, year_of_age_62: int, through: int) -> float:
        """The pro rata PIA of a person short of the minimum credits whom a totalization agreement insures
        (``USSocialSecurity.eligible``), on the U.S. earnings through the year ``through``, by 20 CFR 404.1918; 0 when
        not insured that way:

        1. the relative earnings position: each year with a U.S. quarter of coverage, its covered earnings over that
           year's national average wage (for the year before the year of 62 and later, the latest one published by
           then, the year two before it), summed, over the quarters of coverage, times 4;
        2. a theoretical record: that position times each computation base year's average wage, at most the year's
           wage base, from the year the person turns 22 to the year before full retirement age, and any other year
           with U.S. earnings, before the year of entitlement (the claim's);
        3. the theoretical PIA on it (indexed at 60, the highest benefit computation years, the bend points of the year
           of 62);
        4. times the U.S. quarters of coverage over the quarters of the benefit computation years (the coverage
           lifetime), truncated to the dime, and at most the PIA the U.S. record alone gives.

        The cap on a year with one to three quarters of coverage (404.1918(b)(3)) never binds since 1978: such a year's
        earnings are under four quarters' amount, far below a quarter of the wage base."""
        config, economy = self.model.config, self.model.economy
        history = [x for x in self.income_history if 1951 <= x.year <= through]
        credits = {x.year: x.get_credits(config, economy) for x in history}
        quarters = sum(credits.values())
        if quarters <= 0 or not US_SOCIAL_SECURITY.eligible(self.person, self.model.year):
            return 0.0
        published = year_of_age_62 - 2

        def average_wage(year: int) -> float:
            return get_avg_wage_index(year, config, economy=economy)

        position = (
            sum(x.amount / average_wage(min(x.year, published)) for x in history if credits[x.year] > 0) / quarters * 4
        )
        first = max(1951, self._attained_period(22)[0])
        entitlement = self.withdrawal_start_year
        last = min(entitlement, self._fra_period()[0]) - 1
        years = set(range(first, last + 1)) | {x.year for x in history if x.amount > 0 and x.year < entitlement}
        theoretical = [
            Income(
                year,
                min(
                    position * average_wage(year), self.model.config_for_year(year).tax.fica.social_security_max_income
                ),
            )
            for year in sorted(years)
        ]
        computation_years = max(2, year_of_age_62 - 1 - first + 1 - 5)

        def formula_pia(record: "list[Income]") -> float:
            indexed = [x.get_indexed_amount(published, config, economy) for x in record]
            return self._formula_pia(_average_monthly(indexed, computation_years), year_of_age_62)

        pro_rata = _to_the_dime(formula_pia(theoretical) * quarters / (4 * computation_years))
        return min(pro_rata, formula_pia(history))

    def primary_insurance_amount(self, current_year: int | None = None) -> float:
        """The unreduced PIA (the benefit at full retirement age) in ``current_year``, with COLAs: from
        the earnings record's AIME and the bend points of the year the person turns 62, or the
        statement's ``pia_override``."""
        return self._pia_on(self._retirement_basis, current_year or self.model.year)

    def survivor_pia(self, year: int, period: tuple[int, int], survivor_60: tuple[int, int]) -> float:
        """The PIA in ``year`` a widow(er)'s benefit is figured on, for a death in ``period`` (the month the survivor
        turns 60 is ``survivor_60``). After a death at 62 or later it is the person's own. After an earlier one it is
        figured on the year of the death or, when that gives more, as of the year the survivor turns 60 (the year the
        person would have turned 62, if sooner), by which wages may have outgrown prices (42 U.S.C. 402(e)(2)(B))."""
        if period >= self._attained_period(62):
            return self._pia_on(self._retirement_basis._replace(died=period), year, period[0])
        basis = self._death_basis(period)
        later = min(self._attained_period(62)[0], max(period[0], survivor_60[0]))
        pia = self._pia_on(basis, year, period[0])
        if period[0] < later <= year:
            pia = max(pia, self._pia_on(basis._replace(eligibility_year=later), year, period[0]))
        return pia

    def _pia_on(self, basis: PiaBasis, current_year: int, through: int | None = None) -> float:
        """The PIA in ``current_year`` on ``basis``, with COLAs, from the earnings of the years before it: those of the
        year of entitlement, or of any later year, count from the next January (42 U.S.C. 415(b)(2)(B)(ii), (f)(2)(D)(i);
        20 CFR 404.211(b)(2)). ``through`` is the last year for a survivor: the year of the death counts at once
        (415(f)(2)(D)(ii))."""
        through = current_year - 1 if through is None else through
        eligibility_year = basis.eligibility_year
        config, economy = self.model.config, self.model.economy
        if self.pia_override is not None:
            pia = float(self.pia_override)
            first_cola_year = self.statement_year
            if self.statement_year < eligibility_year:
                # The statement's "today's dollars" are wage-indexed: grow them with the wage index to the
                # eligibility year, then COLAs.
                pia *= get_avg_wage_index(eligibility_year - 2, config, economy=economy) / get_avg_wage_index(
                    self.statement_year - 2, config, economy=economy
                )
                pia = _to_the_dime(pia)
                first_cola_year = eligibility_year
            if self._statement_history:
                # The estimate assumed work until full retirement age: scale it for the years not worked.
                pia = _to_the_dime(pia * self.override_scale(basis, through))
        else:
            aime = self.get_aime(basis=basis, through=through)
            pia = self._formula_pia(aime, eligibility_year)
            if aime == 0 and self.model.multi_country:
                pia = self._totalized_pia(eligibility_year, through)
            first_cola_year = eligibility_year
        for cola_year in range(first_cola_year, current_year):
            pia = _to_the_dime(pia * (1 + get_cost_of_living_adj(cola_year, config, economy=economy) / 100.0))
        return pia

    def get_pia(self, current_year: int | None = None, month: int | None = None) -> float:
        """Computes Primary Insurance Amount (PIA) for a person
            Note: PIA is a monthly amount, so should be multiplied by 12 to get annual amount

        Args:
            current_year: The year (default this one)
            month: The month of it (default this one): the delayed credits can change within the first year

        Returns:
            The person's PIA, adjusted for the claiming age (early reduction or delayed credits), in whole dollars
        """
        year = current_year or self.model.year
        # Apply early/delayed retirement credits
        pia = self.primary_insurance_amount(year) * self.claim_adjustment((year, month or self.model.month))
        return _to_the_dollar(pia)

    def spousal_amount(self) -> float:
        """This month's spousal benefit as paid, on top of the person's own: a widow(er) who remarried is paid it only as
        far as it is more than what their widow(er)'s benefit adds to their own (42 U.S.C. 402(k)(3)(B); 20 CFR
        404.407(b))."""
        excess = self._spousal_excess()
        if excess <= 0:
            return 0.0
        own = self.own_benefit() if self.is_entitled else 0.0
        return max(0.0, excess - max(0.0, self.survivor_floor - own))

    def _spousal_excess(self) -> float:
        """This month's spousal benefit over the person's own benefit, whatever a widow(er)'s benefit adds (0 unless
        ``spousal_benefit``, both spouses are claiming and the marriage is old enough,
        :attr:`spousal_marriage_period`)."""
        spouse = self.person.spouse
        if not self.spousal_benefit or spouse is None or spouse.is_deceased:
            return 0.0
        worker = spouse.social_security
        if worker is None or not worker.is_entitled or not self.is_claiming:
            return 0.0
        marriage = self.spousal_marriage_period
        if (self.model.year, self.model.month) < marriage:
            return 0.0
        percent = self.model.config.social_security.spousal_benefit_percent
        own = self._pia_of_the_year() if self.is_entitled else 0.0
        half = _to_the_dime(percent / 100 * worker._pia_of_the_year())
        if half <= own:
            return 0.0
        # The person's own benefit is taken off with its delayed credits, but before a reduction for age (42 U.S.C.
        # 402(k)(3)(A), (w)(1); 20 CFR 404.407(a)).
        excess = half - _to_the_dime(own * max(1.0, self.claim_adjustment()))
        # Reduced for the months before full retirement age from the first one of this benefit on (402(q)(1), (6)).
        start = max(self.claim_period, worker.entitlement_period, marriage)
        fra = self._fra_period()
        months_early = max(0, (fra[0] * 12 + fra[1]) - (start[0] * 12 + start[1]))
        if (self.model.year, self.model.month) >= fra:
            # As in ``claim_adjustment``, and the months charged with the worker's excess earnings.
            months_early -= self.months_charged_in(start, fra, spousal=True)
        return _to_the_dollar(max(0.0, excess) * spousal_reduction_factor(months_early))

    def _pia_of_the_year(self) -> float:
        """This year's PIA, computed once it is not 0 (a run's last credit can come within a year)."""
        year = self.model.year
        pia = self._pia_by_year.get(year)
        if pia is None:
            pia = self.primary_insurance_amount(year)
            if pia > 0:
                self._pia_by_year[year] = pia
        return pia

    def own_benefit(self) -> float:
        """This month's own benefit: the year's PIA adjusted for the claim age, in whole dollars."""
        return _to_the_dollar(self.get_early_delayed_pia(self._pia_of_the_year()))

    def monthly_benefit(self) -> float:
        """This month's benefit: the own one once it has started or a larger survivor benefit, plus what a spousal
        benefit adds to them (:meth:`spousal_amount`). Each is in whole dollars (42 U.S.C. 415(g)). The law takes a Medicare Part B premium off first; here the
        premium is a bill of its own, so what is left after it can differ by up to a dollar."""
        own = self.own_benefit() if self.is_entitled else 0.0
        return max(own, self.survivor_floor) + self.spousal_amount()

    def _note_entitlement(self) -> None:
        """Fix the start of the own benefit in the month it starts, or note that it has not."""
        if not self.is_claiming:
            return
        if self.is_entitled:
            self._entitled = self._entitlement
        else:
            self._last_uninsured = (self.model.year, self.model.month)

    def pre_step(self):
        # Pay the month's benefit once benefits have started: the gross benefit is deposited as cash
        # and recorded on the income ledger. How much of the year's benefits is taxable depends on
        # the whole return's provisional income (spouse's income, gains, RSU vests, the year-end
        # withdrawal), so the tax unit computes the taxable portion at settlement
        # (TaxUnit.taxable_social_security); nothing here depends on which other income has
        # already been booked.
        if self.person.is_deceased:
            # Benefits stop at death (a surviving spouse's claim takes over: USSocialSecurity.grant_survivor).
            return
        if self.person.age_years_fractional < self.model.config.social_security.survivor_min_age:
            self._early_spouse = self.person.spouse
        if self.remarried_early:
            self._barred_through = (self.model.year, self.model.month)
        self._make_earnings_tests(year_end=False)
        self._note_entitlement()
        if self.is_claiming or any(b.is_payable for b in self.survivor_benefits):
            benefit = self.monthly_benefit()
            self._benefits_by_month[self.model.month] = benefit
            self._spousal_by_month[self.model.month] = self.spousal_amount()
            if self.withholding_due > 0:
                withheld = min(benefit, self.withholding_due)
                self.withholding_due = snap_money(max(0.0, self.withholding_due - withheld))
                self.stat_benefits_withheld = snap_money(self.stat_benefits_withheld + withheld)
                benefit -= withheld
            benefit -= self._withhold_for_deceased(benefit)
            if benefit <= 0:
                return
            # A U.S. program: benefits are in dollars and U.S.-source.
            self.person.income.add_social_security(benefit, currency="USD", source_country="US")
            self.person.receive_cash(benefit, source="Social Security", kind=FlowKind.BENEFIT, currency="USD")
            received = self.person.in_reporting(benefit, "USD")
            self.person.stat_ss_income = snap_money(self.person.stat_ss_income + received)

    def _withhold_for_deceased(self, benefit: float) -> float:
        """What is withheld from this month's ``benefit`` for the overpaid benefits of the late spouse: up to all that
        their record adds to the person's own benefit (20 CFR 404.502(b)(3))."""
        survivor = self._payable_survivor_benefit
        if survivor is None or survivor.withholding_due <= 0:
            return 0.0
        own = self.own_benefit() if self.is_entitled else 0.0
        withheld = min(benefit, max(0.0, survivor.monthly_amount() - own), survivor.withholding_due)
        survivor.withholding_due = snap_money(survivor.withholding_due - withheld)
        self.stat_benefits_withheld = snap_money(self.stat_benefits_withheld + withheld)
        return withheld

    def settle_at_death(self) -> None:
        """Make the earnings test of the year the person dies in, with the whole year's exempt amount (42 U.S.C.
        403(f)(3)), unless they had reached full retirement age. What is then still to be withheld from them
        (:attr:`withholding_due`) is recovered from the benefits the surviving spouse is paid on the same record, or
        without a spouse from the estate's cash (42 U.S.C. 404(a)(1)(A); 20 CFR 404.502(b)). What the cash does not cover
        is written off."""
        year, person = self.model.year, self.person
        if self._tested_year != year and (year, self.model.month) < self._fra_period():
            self._tested_year = year
            self._note_earnings()
            self.charge_excess_earnings()
        if self.withholding_due <= 0 or (person.spouse is not None and not person.spouse.is_deceased):
            return
        due, self.withholding_due = self.withholding_due, 0.0
        unpaid = person.deduct_from_bank_accounts(
            due,
            kind=FlowKind.BENEFIT_REPAID,
            sink="Social Security",
            cause="benefits overpaid before the death",
            currency="USD",
        )
        repaid = snap_money(due - unpaid)
        if repaid > 0:
            # The year's benefits are those received less those repaid, at least nothing (IRC §86(d)(2)(A)).
            off = min(repaid, max(0.0, ledger_social_security_benefits(person.income)))
            person.income.repay_social_security(off, currency="USD", source_country="US")
            person.stat_ss_income = snap_money(person.stat_ss_income - off)
            money = self.model.format_money(repaid)
            self.model.event_log.add(Event(f"{person.name}'s estate repaid {money} of Social Security benefits"))

    def step(self):
        """Record the year's earnings so far for the earnings test."""
        self._note_earnings()

    def _note_earnings(self) -> None:
        """Record the year's earnings so far (wages and self-employment)."""
        if self.earnings_test:
            ledger, month = self.person.income, self.model.month
            self._earnings_by_month[month] = ledger_fica_wages(ledger) + ledger_self_employment_income(ledger)
            if any(job.self_employed and job._booked_this_month() is not None for job in self.person.jobs):
                self._self_employed_months.add(month)

    def on_year_start(self):
        self._earnings_by_month = {}
        self._benefits_by_month = {}
        self._spousal_by_month = {}
        self._charged_by_month = {}
        self._self_employed_months = set()

    def year_so_far(self) -> dict:
        """The year's benefits by month, before any withholding, where the earnings test can still go by them and they are not
        what was received, and the spousal part of them."""
        year = self.model.year
        benefits = {
            month: amount
            for month, amount in self._benefits_by_month.items()
            if amount and self.earnings_test and (year, month) < self._fra_period()
        }
        received = self._received_by_month()
        if all(abs(amount - received.get(month, 0.0)) < 0.005 for month, amount in benefits.items()):
            benefits = {}
        spousal = {month: amount for month, amount in self._spousal_by_month.items() if amount}
        return {**({"benefits": benefits} if benefits else {}), **({"spousal_benefits": spousal} if spousal else {})}

    def _received_by_month(self) -> dict[int, float]:
        """What the person's income has of Social Security benefits this year, by month."""
        received: dict[int, float] = {}
        for entry in self.person.income.entries:
            if entry.income_type is IncomeType.SS_BENEFIT and entry.source == "social_security" and entry.month:
                received[entry.month] = received.get(entry.month, 0.0) + entry.gross
        return received

    def resume_year(self, figures) -> None:
        """Take over the year's benefits; its earnings by month are those of the person's income."""
        self._benefits_by_month = dict(figures.get("benefits", self._received_by_month()))
        self._spousal_by_month = dict(figures.get("spousal_benefits", {}))
        income = self.person.income
        if self.earnings_test and income.entries:
            for month in range(self.model.first_month_of_year, self.model.month):
                so_far = income.through(month)
                self._earnings_by_month[month] = ledger_fica_wages(so_far) + ledger_self_employment_income(so_far)
            business = IncomeType.SELF_EMPLOYMENT
            self._self_employed_months = {e.month for e in income.entries if e.income_type is business and e.month}

    @property
    def months_withheld(self) -> int:
        """The months of the own benefit before full retirement age that the earnings test has charged, in full or in
        part, which stop counting as early at that age."""
        return self.months_charged_in(self.entitlement_period, self._fra_period())

    def months_charged_in(self, start: tuple[int, int], end: tuple[int, int], spousal: bool = False) -> int:
        """How many of :attr:`months_charged`, and for the ``spousal`` benefit of :attr:`spousal_months_charged`, are from
        ``start`` to before ``end`` (``(year, month)``)."""
        charged = {*self.months_charged, *(self.spousal_months_charged if spousal else ())}
        return sum(start <= period < end for period in charged)

    def _is_work_month(self, month: int, exempt: float) -> bool:
        """Whether the person worked in ``month`` of this year by the monthly test: for wages over a twelfth of the
        year's ``exempt`` amount, or in a business of their own whatever it made (20 CFR 404.435(a)(7), (c)-(e))."""
        earned = self._earnings_by_month.get(month, 0.0) - self._earnings_by_month.get(month - 1, 0.0)
        return month in self._self_employed_months or earned > exempt / 12 + 0.005

    def charge_excess_earnings(self) -> None:
        """The year's earnings test, at the year's end or, in the year of full retirement age, on reaching it: charge the
        excess earnings to the year's benefits before that age, from the first on, and withhold as much from the next
        checks (42 U.S.C. 403(b), (f); 20 CFR 404.415, 404.430, 404.434). They are charged to the person's benefits and
        the spousal benefit paid on their record together (404.415(b), 404.434(b)(1)).

        In the first year with a month of benefits and little or no work (the grace year), the months without work are
        not charged (20 CFR 404.435). The run's own years are looked at, not those before it."""
        if not self.earnings_test:
            return
        year, fra = self.model.year, self._fra_period()
        benefits = {m: amount for m, amount in self._benefits_by_month.items() if amount > 0 and (year, m) < fra}
        if not benefits:
            return
        cfg = self.model.config.social_security.earnings_test
        lower, higher = earnings_test_exempt_amounts(year, self.model.config, economy=self.model.economy)
        exempt, ratio = lower, cfg.lower_withholding_ratio
        if year == fra[0]:
            exempt, ratio = higher, cfg.higher_withholding_ratio
        at_work = {m: amount for m, amount in benefits.items() if self._is_work_month(m, exempt)}
        if self.grace_year is None and len(at_work) < len(benefits):
            self.grace_year = year
        if self.grace_year == year:
            benefits = at_work
        # The earnings to the end of the year, or to the month before full retirement age.
        earnings = self._earnings_by_month[max(m for m in self._earnings_by_month if (year, m) < fra)]
        excess = _to_the_dollar(max(0.0, earnings - exempt) / ratio)  # (f)(3)
        withheld = shared = 0.0
        spouse = self._spouse_on_this_record()
        for month, benefit in sorted(benefits.items()):
            if excess <= 0:
                break
            own = benefit - self._charged_by_month.get(month, 0.0)
            theirs = 0.0 if spouse is None else spouse._spousal_by_month.get(month, 0.0)
            if own + theirs <= 0:
                continue
            own_part, their_part = self._charge_month(own, theirs, min(excess, own + theirs))
            excess -= own + theirs
            withheld += own_part
            self.months_charged.append((year, month))
            if spouse is not None and theirs > 0:
                shared += their_part
                spouse._charged_by_month[month] = their_part
                spouse.spousal_months_charged.append((year, month))
        if withheld > 0:
            self.withholding_due += withheld
            self.model.event_log.add(
                Event(
                    f"{self.person.name}'s {year} earnings exceed the Social Security earnings test: "
                    f"{self.model.format_money(withheld)} of benefits "
                    + ("overpaid" if self.person.is_deceased else "withheld from the next checks")
                )
            )
        if spouse is not None and shared > 0:
            spouse.withholding_due += shared
            self.model.event_log.add(
                Event(
                    f"{self.person.name}'s {year} earnings exceed the Social Security earnings test: "
                    f"{self.model.format_money(shared)} of {spouse.person.name}'s spousal benefit withheld from the next checks"
                )
            )

    def _spouse_on_this_record(self) -> "SocialSecurity | None":
        """The claim of a living spouse who was paid a spousal benefit this year."""
        spouse = self.person.spouse
        claim = None if spouse is None or spouse.is_deceased else spouse.social_security
        return claim if claim is not None and any(claim._spousal_by_month.values()) else None

    def _charge_month(self, own: float, spousal: float, charge: float) -> tuple[float, float]:
        """What a ``charge`` of excess earnings takes of a month's benefits, the person's ``own`` and the ``spousal`` one on
        their record. What is left is paid in the proportion of the full benefits, a primary insurance amount and the
        spouse's percentage of it, each at most what is payable without the charge, in whole dollars (20 CFR 404.439,
        404.440)."""
        left = own + spousal - charge
        if spousal <= 0 or left <= 0:
            return own - left, spousal
        percent = self.model.config.social_security.spousal_benefit_percent
        to_spouse = min(spousal, max(left - own, left * percent / (100 + percent)))
        return own - _to_the_dollar(left - to_spouse), spousal - _to_the_dollar(to_spouse)

    def _make_earnings_tests(self, year_end: bool) -> None:
        """Make the year's earnings test if it is due, at the year's end or in the month of full retirement age, and the
        spouse's if theirs is: the withholding can fall on both, so it must not depend on whose turn comes first. The one
        a spousal benefit is paid on goes first (20 CFR 404.434(b)(3))."""
        year, month = self.model.year, self.model.month
        spouse = self.person.spouse
        claims = [
            claim for claim in (self, spouse.social_security if spouse is not None else None) if claim is not None
        ]
        for claim in sorted(claims, key=lambda claim: any(claim._spousal_by_month.values())):
            fra = claim._fra_period()
            if claim._tested_year != year and (year < fra[0] if year_end else (year, month) == fra):
                claim._tested_year = year
                claim.charge_excess_earnings()

    def on_year_end(self):
        self._make_earnings_tests(year_end=True)

    def _taxable_benefit_portion(self, annual_benefit: float) -> float:
        """Taxable portion of ``annual_benefit`` on this person's own ledger (IRS Pub. 915).

        A single-person view for inspection: provisional income is this person's own non-Social
        Security income (ordinary + preferential + tax-exempt interest) plus half the benefit, at
        the person's filing status. The engine taxes benefits at settlement from the whole tax
        unit's income instead (see :meth:`TaxUnit.taxable_social_security`).
        """
        return taxable_social_security(
            annual_benefit,
            ledger_benefit_test_income(self.person.income),
            us_profile(self.person).filing_status,
            self.model.config,
        )

    @property
    def html_report(self) -> str:
        """Returns a detailed report of the person's social security benefits"""
        desc = "<ul>"
        desc += f"<li>Withdrawal Start Age: {self.withdrawal_start_age}</li>"
        desc += f"<li>Years of Work: {len(self.income_history)}</li>"
        desc += "<li><ul>"
        desc += "".join(f"<li>{x._repr_html_()}</li>" for x in self.income_history)
        desc += "</ul></li>"
        desc += f"<li>AIME: {self.get_aime()}</li>"
        desc += f"<li>PIA: {self.get_pia()}</li>"
        desc += "</ul>"
        return desc


class LateSpouseClaim(SocialSecurity):
    """The Social Security claim of a :class:`LateSpouse`, which only a widow(er)'s benefit reads. The dollars of its
    ``pia_override_monthly`` are those of the year of the death, unless it has a ``statement_year``. It is no agent of the model: nothing steps or reports it."""

    def __init__(self, owner: LateSpouse, claim_age: float | None = None, **terms):
        super().__init__(owner, math.inf if claim_age is None else claim_age, **terms)  # type: ignore[arg-type]
        if terms.get("statement_year") is None:
            self.statement_year = owner.death_period[0]
        self.remove()
