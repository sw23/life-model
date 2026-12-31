# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The United States account kinds and their product rules.

Each U.S. account class is an assembler: ``Job401kAccount``, ``TraditionalIRA``, ``RothIRA``,
``HealthSavingsAccount``, ``Plan529`` and the two inherited accounts keep their constructors and carry ``kind``
(one of the :class:`~life_model.account.rules.AccountKind`\\ s below) and ``rules``. Their limits, required minimum
distributions and successors come from these rules; their penalties from the U.S. treatment
(:mod:`life_model.countries.us.treatment`). The kind codes are the spec's ``kind`` literals. Each kind's
``account_class`` (``"pension"`` for the 401(k), the IRAs and the inherited accounts, ``"education"`` for the
529 plan; the HSA has none) is what another country's treaty can recognize as deferred.

The functions here are the old ``life_model.countries.us.accounts`` and the IRA limit of ``account.traditional_IRA``, which keep
re-exporting them under their legacy names.
"""

from typing import TYPE_CHECKING

from ...account.rules import (
    HEIRS_INCOME,
    INHERITED,
    ROLLOVER,
    AccountKind,
    AccountRules,
    AnnualAndLifetime,
    AnnualLimit,
    CatchUp,
    PayrollContribution,
    RequiredWithdrawals,
    Successor,
)
from ...config.financial_config import resolve_financial_config as _fin
from .joint_life_table import YEARS_YOUNGER, joint_life_expectancy

if TYPE_CHECKING:
    from ...config.financial_config import FinancialConfig

__all__ = [
    "INHERITED_ACCOUNT_YEARS",
    "INHERITED_PRETAX_YEARS",
    "IRA_CATCH_UP_AGE",
    "US_401K",
    "US_401K_ELECTIVE_LIMIT",
    "US_529",
    "US_529_ROOM",
    "US_ACCOUNT_KINDS",
    "US_HSA",
    "US_HSA_LIMIT",
    "US_INHERITED_PRETAX",
    "US_INHERITED_ROTH",
    "US_IRA_LIMIT",
    "US_RMD",
    "US_ROTH_IRA",
    "US_TRADITIONAL_IRA",
    "died_with_minimums_due",
    "federal_retirement_age",
    "get_rmd_distribution_periods",
    "ira_contribution_limit",
    "job_401k_annual_additions_limit",
    "job_401k_catch_up_limit",
    "job_401k_contrib_limit",
    "regular_401k_deferrals",
    "required_min_distrib",
    "required_rmd_for_year",
    "rmd_start_age",
]


# --------------------------------------------------------------------------------------------------
# The limit functions (re-exported by ``life_model.countries.us.accounts``)
# --------------------------------------------------------------------------------------------------


def job_401k_contrib_limit(age: int, config: "FinancialConfig | None" = None) -> int:
    """Get 401k contribution limit based on age"""
    return _fin(config).get_job_401k_contrib_limit(age)


def job_401k_annual_additions_limit(config: "FinancialConfig | None" = None) -> int:
    """Get the 415(c) overall annual-additions limit (employee + employer, per plan)."""
    return _fin(config).get_job_401k_annual_additions_limit()


def job_401k_catch_up_limit(age: int, config: "FinancialConfig | None" = None) -> int:
    """The year's 414(v) catch-up limit for someone who reaches ``age`` (0 under 50)."""
    fin = _fin(config)
    return fin.get_job_401k_contrib_limit(age) - fin.retirement.job_401k_contrib_limit.base


def regular_401k_deferrals(deferred: float, catch_up: float) -> float:
    """The least of a year's elective deferrals with one employer that counts toward the 415(c) limit: all but the
    ``catch_up`` the owner may have. A deferral is a catch-up contribution, which 415(c) leaves out (IRC §414(v)(3)(A)),
    when it is above the 402(g) limit or when the year's additions would pass 415(c) with it (26 CFR
    1.414(v)-1(b)(1)(i))."""
    return max(0.0, deferred - catch_up)


def federal_retirement_age(config: "FinancialConfig | None" = None) -> float:
    """Get federal retirement age"""
    return _fin(config).retirement.federal_retirement_age


def get_rmd_distribution_periods(config: "FinancialConfig | None" = None) -> list:
    """Get RMD distribution periods from configuration.

    The Uniform Lifetime Table (IRS Pub. 590-B Appendix B) lives in the config
    (``retirement.rmd_distribution_periods``); this returns the applicable table.
    """
    return _fin(config).retirement.rmd_distribution_periods


def _distribution_period(age: int, periods: list) -> float:
    """The Uniform Lifetime divisor for ``age``, clamped into the table's range."""
    # Map integer ages to their distribution period (the table is contiguous by year).
    period_by_age = {int(row[0]): row[1] for row in periods}
    table_start = min(period_by_age)
    table_end = max(period_by_age)
    # Clamp the (possibly fractional) age into the table's range to avoid IndexErrors.
    lookup_age = int(age)
    if lookup_age < table_start:
        lookup_age = table_start
    elif lookup_age > table_end:
        lookup_age = table_end
    return period_by_age[lookup_age]


def _rmd_divisor(age: int, spouse_age: "int | None", periods: list) -> float:
    """The Uniform Lifetime divisor for ``age``, or, when the sole beneficiary is a spouse of ``spouse_age`` (None:
    they are not) more than ten years younger, their joint life expectancy (Treas. Reg. §1.401(a)(9)-5(c))."""
    if spouse_age is not None and int(age) - spouse_age > YEARS_YOUNGER:
        return joint_life_expectancy(age, spouse_age)
    return _distribution_period(age, periods)


def required_min_distrib(
    age: int,
    balance: float,
    config: "FinancialConfig | None" = None,
    start_age: "int | None" = None,
    spouse_age: "int | None" = None,
) -> float:
    """Calculate the required minimum distribution (RMD) for the year.

    Args:
        age: The account owner's age this year.
        balance: The pre-tax retirement balance subject to RMDs.
        config: Per-model config. Defaults to the packaged defaults.
        start_age: The age at which RMDs begin. When ``None``, RMDs begin at the first age in the
            distribution-period table. Callers should pass the SECURE 2.0 start
            age via :func:`rmd_start_age`.
        spouse_age: The age this year of the owner's spouse, when they are the account's sole beneficiary: more
            than ten years younger, their joint life expectancy replaces the Uniform Lifetime Table's period.

    Returns:
        The RMD amount, or 0 before the start age.
    """
    periods = get_rmd_distribution_periods(config)
    if start_age is None:
        start_age = min(int(row[0]) for row in periods)
    if age < start_age:
        return 0
    return balance / _rmd_divisor(age, spouse_age, periods)


def rmd_start_age(birth_year: int, config: "FinancialConfig | None" = None, year: "int | None" = None) -> int:
    """Age at which required minimum distributions begin (SECURE 2.0).

    The base start age is the year-indexed ``rmd_start_age`` parameter (73 under SECURE 2.0, and 72 for 2022,
    the year those born in 1950 reached it); people born in 1960 or later start at 75.

    Args:
        birth_year: The account owner's birth year.
        config: Per-model config. Defaults to the packaged defaults.
        year: The simulated year, used to look up the year-indexed base start age.
    """
    if birth_year >= 1960:
        return 75
    fin = _fin(config)
    if year is not None:
        return fin.tax_year(year).rmd_start_age
    return 73


def required_rmd_for_year(person, balance: float) -> float:
    """The year's required minimum distribution from ``balance`` (the account's balance at the start
    of the year, i.e. the prior December 31 balance) for ``person``: zero before the year in which
    they reach their RMD start age (by birth year), else ``balance`` over the divisor for the age
    they reach this year (:data:`US_RMD`). A spouse is taken to be the account's beneficiary."""
    spouse = person.spouse
    if spouse is not None and spouse.is_deceased:
        spouse = None
    return US_RMD.amount(person, balance, person.model.year, spouse=spouse)


#: The U.S. required minimum distribution (IRC §401(a)(9)): from the SECURE 2.0 start age by birth year, the balance
#: at the start of the year over the Uniform Lifetime Table period for the age reached this year, or over the joint
#: life expectancy with a spouse more than ten years younger who is the account's sole beneficiary.
US_RMD = RequiredWithdrawals(
    start_age=lambda person, year: rmd_start_age(person.birth_year, config=person.model.config, year=year),
    divisor=lambda person, year, age: _distribution_period(age, get_rmd_distribution_periods(person.model.config)),
    spouse_divisor=lambda person, spouse, year, age: _rmd_divisor(
        age, spouse.age_in(year), get_rmd_distribution_periods(person.model.config)
    ),
)


def died_with_minimums_due(owner, year: int, month: int) -> bool:
    """Whether a death of ``owner`` in ``month`` of ``year`` leaves that year's required minimum due (Treas. Reg.
    §1.401(a)(9)-5(c)(1)): only from the required beginning date on, April 1 of the year after the one in which they
    reached the start age (§1.401(a)(9)-2(b)(1)), which was 70½ for those born before July 1949 ((b)(2)(ii)). An owner
    who dies before it owes no minimum at all, whatever they had already received (§1.401(a)(9)-2(a)(3)(ii)). A plan's
    later date for an employee who still works is not modeled."""

    if (owner.birth_year, owner.birth_month) < (1949, 7):
        reached = owner.birth_year + 70 + (owner.birth_month > 6)
        return (year, month) >= (reached + 1, 4)

    def reached_start_age_by(when: int) -> bool:
        return owner.age_in(when) >= US_RMD.start_age(owner, when)

    return reached_start_age_by(year - 1) and (month >= 4 or reached_start_age_by(year - 2))


# --------------------------------------------------------------------------------------------------
# Contribution limits
# --------------------------------------------------------------------------------------------------


def _401k_limits(person, year):
    return person.model.config_for_year(year).retirement.job_401k_contrib_limit


#: The 402(g) elective-deferral limit, shared across every 401(k) of the owner (by the age reached by the end of the
#: year, IRC §414(v)): the base, plus the age-50 catch-up, or the SECURE 2.0 ages 60-63 catch-up when larger.
US_401K_ELECTIVE_LIMIT = AnnualLimit(
    base=lambda person, year, account: _401k_limits(person, year).base,
    catch_ups=(
        CatchUp(
            age=lambda person, year: _401k_limits(person, year).catch_up_age,
            amount=lambda person, year: _401k_limits(person, year).catch_up_amount,
        ),
        CatchUp(
            age=lambda person, year: max(
                _401k_limits(person, year).catch_up_age, _401k_limits(person, year).super_catch_up_ages[0]
            ),
            until_age=lambda person, year: _401k_limits(person, year).super_catch_up_ages[1],
            amount=lambda person, year: _401k_limits(person, year).super_catch_up_amount,
        ),
    ),
    limit_group="401k_elective",
)

#: Age (by the end of the year) from which the IRA catch-up applies (IRC §219(b)(5)(B)).
IRA_CATCH_UP_AGE = 50

#: The IRA limit, one limit shared by the owner's traditional and Roth IRAs: the year's base limit plus the age-50
#: catch-up (IRC §219(b)(5)(B), by the age reached by the end of the year; ``tax_years.limit_ira_catch_up``).
US_IRA_LIMIT = AnnualLimit(
    base=lambda person, year, account: person.model.year_config.retirement.ira.contribution_limit,
    catch_ups=(
        CatchUp(
            age=IRA_CATCH_UP_AGE, amount=lambda person, year: person.model.tax_params_for_year(year).limit_ira_catch_up
        ),
    ),
    limit_group="ira",
)


def ira_contribution_limit(person, year: int) -> float:
    """The year's IRA contribution limit for ``person``: the base limit plus the age-50 catch-up
    (IRC §219(b)(5)(B), by the age reached by the end of the year; ``tax_years.limit_ira_catch_up``)."""
    return US_IRA_LIMIT.limit(person, year)


def may_have_compensation(person) -> bool:
    """Whether ``person`` has had compensation this year, or a job still to pay some, or the spouse of a joint return has
    (IRC §219(b)(1)(B) and (c)). Without any, an IRA takes nothing; with some, the year end takes out what is over it
    (``tax/household.py``)."""
    from .income_rules import ledger_self_employment_income, ledger_wages
    from .profile import us_profile
    from .tax.federal import FilingStatus

    couple = [person]
    if us_profile(person).filing_status == FilingStatus.MARRIED_FILING_JOINTLY:
        spouse = person.spouse or getattr(person, "deceased_spouse_this_year", None)
        if spouse is not None:
            couple.append(spouse)
    return any(
        ledger_wages(p.income) > 0
        or ledger_self_employment_income(p.income) > 0
        or any(job.pay_months_left() for job in p.jobs)
        for p in couple
    )


def _hsa_base(person, year, account) -> float:
    hsa_config = person.model.year_config.accounts.hsa
    family = account is not None and account.hsa_type.value == "Family"
    return hsa_config.contribution_limit_family if family else hsa_config.contribution_limit


#: The HSA limit: the self-only or family limit for the year (by the account's coverage), plus the age-55 catch-up
#: (by the end of the year). Employer contributions count against it.
US_HSA_LIMIT = AnnualLimit(
    base=_hsa_base,
    catch_ups=(
        CatchUp(
            age=lambda person, year: person.model.year_config.accounts.hsa.catch_up_age,
            amount=lambda person, year: person.model.year_config.accounts.hsa.catch_up_amount,
        ),
    ),
)

#: The 529 plan's annual and lifetime limits (the configured defaults; a plan's own limits override them).
US_529_ROOM = AnnualAndLifetime(
    annual=lambda person, year: person.model.config.accounts.plan_529.annual_contribution_limit,
    lifetime=lambda person, year: person.model.config.accounts.plan_529.lifetime_contribution_limit,
)


# --------------------------------------------------------------------------------------------------
# The kinds
# --------------------------------------------------------------------------------------------------

#: The years after the death by whose end a non-spouse heir's inherited account is empty (the SECURE Act 10-year rule,
#: IRC §401(a)(9)(H)(i)).
INHERITED_ACCOUNT_YEARS = 10
INHERITED_PRETAX_YEARS = INHERITED_ACCOUNT_YEARS

#: Retirement money: a spouse rolls it over, anyone else inherits it under the 10-year rule. For a Roth IRA the owner
#: counts as having died before the required beginning date (Treas. Reg. §1.408-8(b)(1)(ii)), so nothing is due before
#: the tenth year.
_RETIREMENT_SUCCESSOR = Successor(spouse=ROLLOVER, others=INHERITED, distribution_years=INHERITED_ACCOUNT_YEARS)
_USD = ("USD",)


def _hsa_payroll_part(job):
    """The part of ``job``'s pay that books a planned HSA contribution through payroll (the job's U.S. payroll
    benefits)."""
    from .payroll_deductions import benefits_part

    return benefits_part(job)


#: A 401(k) plan through payroll sets the account's deferral percent per bucket (the employer plan defers it).
US_401K_PAYROLL = PayrollContribution(elective=True, buckets=("pretax", "roth", "after_tax"))
#: An HSA plan through payroll is a §125 deferral, booked with the job's other pre-tax benefits.
US_HSA_PAYROLL = PayrollContribution(part=_hsa_payroll_part)

# The draw ranks order the kinds within a waterfall class: in tax_deferred the 401(k) (its pre-tax bucket, then its
# after-tax bucket), the traditional IRA, then the HSA; in tax_free_earnings the 401(k)'s Roth bucket, then the Roth
# IRA. Kinds of other countries without a rank are drawn after them. The inherited accounts come before all of them,
# whichever member of the household holds them (``drawn_first``): they never carry a penalty, and they are emptied in ten
# years while the household's own accounts can go on deferring.
US_401K = AccountKind(
    "401k",
    "US",
    AccountRules(
        room=US_401K_ELECTIVE_LIMIT,
        required_withdrawals=US_RMD,
        successor=_RETIREMENT_SUCCESSOR,
        currencies=_USD,
        accepts_rollovers=True,
    ),
    name="401(k)",
    account_class="pension",
    draw_rank=10,
    payroll=US_401K_PAYROLL,
)
US_TRADITIONAL_IRA = AccountKind(
    "traditional_ira",
    "US",
    AccountRules(
        room=US_IRA_LIMIT,
        required_withdrawals=US_RMD,
        successor=_RETIREMENT_SUCCESSOR,
        currencies=_USD,
        accepts_rollovers=True,
    ),
    name="Traditional IRA",
    account_class="pension",
    draw_rank=20,
)
US_ROTH_IRA = AccountKind(
    "roth_ira",
    "US",
    AccountRules(room=US_IRA_LIMIT, successor=_RETIREMENT_SUCCESSOR, currencies=_USD),
    name="Roth IRA",
    account_class="pension",
    draw_rank=40,
)
US_HSA = AccountKind(
    "hsa",
    "US",
    # At the death a spouse takes the HSA over (IRC §223(f)(8)(A)); for anyone else it ends (§223(f)(8)(B)).
    AccountRules(room=US_HSA_LIMIT, successor=Successor(spouse=ROLLOVER, others=HEIRS_INCOME), currencies=_USD),
    name="HSA",
    draw_rank=30,
    payroll=US_HSA_PAYROLL,
)
US_529 = AccountKind(
    "529", "US", AccountRules(room=US_529_ROOM, currencies=_USD), name="529 plan", account_class="education"
)
US_INHERITED_PRETAX = AccountKind(
    "inherited_pretax",
    "US",
    AccountRules(currencies=_USD),
    name="Inherited pre-tax",
    account_class="pension",
    draw_rank=5,
    drawn_first=True,
)
US_INHERITED_ROTH = AccountKind(
    "inherited_roth",
    "US",
    AccountRules(currencies=_USD),
    name="Inherited Roth",
    account_class="pension",
    draw_rank=5,
    drawn_first=True,
)

#: Every U.S. kind with its own rules, in spec order (``Country.account_kinds``).
US_ACCOUNT_KINDS = (US_401K, US_TRADITIONAL_IRA, US_ROTH_IRA, US_HSA, US_529, US_INHERITED_PRETAX, US_INHERITED_ROTH)
