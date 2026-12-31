# Copyright 2023 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""State income tax.

Two code paths coexist:

* The scalar path — :func:`state_income_tax` / :func:`get_state_tax_rate` — applies the
  ``DEFAULT`` flat rate to the federal taxable-income base (income less the federal deductions). It is
  the path every ``DEFAULT`` resident uses.
* The pack path — :func:`state_income_tax_for_unit` — resolves a per-state
  :class:`~life_model.countries.us.config.StateTaxPack` and computes a real state taxable-income base
  (exempting retirement distributions and/or Social Security where the state does) before applying
  the pack's flat rate or brackets.

The states are the U.S. tax system's region packs: :mod:`life_model.countries.us.regions` wraps
this module for the U.S. return and owns the federal filing-status keys a pack's tables are read by
(``STATE_STATUS_KEYS``, importable here as ``_STATUS_KEYS``); the Treasury-interest exemption is
:func:`life_model.countries.us.income_rules.state_exempt_interest`.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ....config.financial_config import resolve_financial_config as _fin
from ....tax.brackets import apply_brackets, bracket_slices
from ....tax.income import IncomeType
from ..income_rules import (
    NET_INVESTMENT_TYPES,
    RETIREMENT_INCOME_TYPES,
    STATE_EXEMPT_TYPES,
    state_exempt_interest,
)
from ..regions import STATE_STATUS_KEYS as _STATUS_KEYS  # noqa: F401 - the legacy name
from ..regions import status_keys as _us_status_keys

if TYPE_CHECKING:
    from ....config.financial_config import FinancialConfig
    from ..config import StateFilerAge, StateRetirementExclusion, StateTaxPack
    from .federal import FilingStatus


def get_state_tax_rate(config: "FinancialConfig | None" = None) -> float:
    """Get the configured DEFAULT flat state tax rate."""
    return _fin(config).tax.state.tax_rate


def state_income_tax(income: float, config: "FinancialConfig | None" = None) -> float:
    """Calculate state income taxes due at the DEFAULT flat rate.

    Args:
        income (float): Income subject to state income taxes (the federal taxable-income base).
        config (FinancialConfig, optional): Per-model config. Defaults to the packaged defaults.

    Returns:
        total_tax: Amount of tax due based on the taxable income.
    """
    return income * get_state_tax_rate(config) / 100


#: The pack table keys a federal filing status reads (the U.S. pack's rule).
_status_keys = _us_status_keys


def _bracket_rows(pack: "StateTaxPack", filing_status: "FilingStatus"):
    """The bracket rows for ``filing_status`` (head of household and separate returns fall back to
    ``single``, a qualifying surviving spouse to the pack's ``surviving_spouse_files_as``)."""
    brackets = pack.brackets or {}
    for key in _status_keys(filing_status, pack):
        if key in brackets:
            return brackets[key]
    return brackets["single"]


def _state_standard_deduction(pack: "StateTaxPack", filing_status: "FilingStatus") -> float:
    sd = pack.standard_deduction
    for key in _status_keys(filing_status, pack):
        value = getattr(sd, key)
        if value is not None:
            return value
    return sd.single


def _filers(filing_status: "FilingStatus") -> int:
    """People a state personal exemption / credit counts on the return (both spouses on a joint return)."""
    return 2 if filing_status.name == "MARRIED_FILING_JOINTLY" else 1


@dataclass(frozen=True)
class StateTaxDetail:
    """How a unit's state income tax was computed (one return's state lines).

    ``method`` is ``"flat_agi"`` for the ``DEFAULT`` flat rate on the federal taxable-income base,
    ``"flat"`` or ``"brackets"`` for a state pack, ``"part_year"`` for a year with more than one state of
    residence (each state's share in ``parts``).
    """

    #: Resolved state code (``DEFAULT`` for the flat-rate default state).
    state: str
    method: str
    #: Income entering the state computation before subtractions and the state deduction, with the federal deductions
    #: the state does not allow added back.
    income: float
    #: Income the state excludes (Treasury and municipal interest, exempt retirement income,
    #: Social Security, capital gains where untaxed).
    subtractions: float
    #: The state standard deduction, exemptions and deduction of payroll tax (0 on the ``DEFAULT`` path, whose base is already
    #: post-deduction).
    deduction: float
    #: The state taxable income the rate or brackets apply to.
    taxable_income: float
    #: Flat rate (percent) when the state uses one, else None.
    flat_rate: float | None
    #: The state bracket segments reached (``(lower, upper, rate_percent, amount, tax)``).
    brackets: tuple[tuple[float, float, float, float, float], ...]
    tax: float
    #: Personal and dependent exemptions included in ``deduction``.
    exemptions: float = 0.0
    #: Nonrefundable state credits (personal / dependent exemption credits) subtracted in ``tax``.
    credits: float = 0.0
    #: A part-year return: each state of residence's share.
    parts: "tuple[StateTaxDetail, ...]" = ()


def state_income_tax_for_unit(
    totals_by_type: "dict[IncomeType, float]",
    filing_status: "FilingStatus",
    state: str | None,
    legacy_agi_base: float,
    config: "FinancialConfig | None" = None,
) -> float:
    """Compute state income tax for a tax unit resolving the resident's state pack.

    ``DEFAULT`` residents use the federal taxable-income base with the flat rate. Real state packs
    build a state taxable-income base from the income ledger totals: ordinary
    income minus exempt retirement income (when ``not retirement_income_taxable``) minus the
    Social Security taxable portion (when ``not ss_taxable``) minus the state standard deduction,
    then the flat rate or brackets. See :func:`state_income_tax_detail` for the breakdown.

    Args:
        totals_by_type: Ordinary-taxable amount per income type for the unit
            (see :meth:`~life_model.tax.income.IncomeLedger.totals_by_type`).
        filing_status: Filing status of the unit.
        state: The resident's state code (``None`` → the config default state).
        legacy_agi_base: The federal taxable-income base (income less the federal deductions) used for
            the ``DEFAULT`` flat-rate path.
        config: Per-model config. Defaults to the packaged defaults.
    """
    return state_income_tax_detail(totals_by_type, filing_status, state, legacy_agi_base, config).tax


@dataclass(frozen=True)
class StateMember:
    """One member of the return, for a state's age and retirement rules."""

    #: The age at the last birthday by the end of the year, or by the death of somebody who died in it.
    age: int
    #: Pre-tax distributions and pensions.
    retirement_income: float = 0.0
    birth_year: int | None = None
    #: The member's own part of the return's ``totals_by_type``.
    income: "Mapping[IncomeType, float]" = field(default_factory=dict)
    #: The part of ``retirement_income`` distributed before 59 1/2, by the kinds of a pack's
    #: ``early_distributions_taxed`` (:func:`~life_model.countries.us.income_rules.early_distributions`).
    early_distributions: "Mapping[str, float]" = field(default_factory=dict)
    #: The part of ``retirement_income`` from an HSA (``hsa``) and from accounts inherited from someone other than a
    #: spouse (``inherited``): :func:`~life_model.countries.us.income_rules.special_distributions`.
    special_distributions: "Mapping[str, float]" = field(default_factory=dict)
    #: The federal deductions and exclusions a state may not allow, already out of ``income``, by the kinds of a pack's
    #: ``federal_deductions_disallowed``
    #: (:func:`~life_model.countries.us.income_rules.federal_deductions_by_month`), and under ``main_home_gain`` the taxed
    #: gain on a main home that is in ``income``, for a pack without ``main_home_gain_taxable``.
    federal_deductions: "Mapping[str, float]" = field(default_factory=dict)
    #: Social Security, Medicare and self-employment tax for the year.
    payroll_tax: float = 0.0
    #: The age by then with a birthday on January 1 counted for the year before (None: ``age``), for the packs with
    #: ``age_attained_day_before_birthday``.
    attained_age: int | None = None
    #: Born on a January 1, for the rules with ``january_1_as_year_before``.
    born_january_1: bool = False
    #: The Social Security received in the year, taxed or not.
    social_security: float = 0.0
    #: The part of ``retirement_income`` from employers' pensions and 401(k)s
    #: (:func:`~life_model.countries.us.income_rules.employer_plan_income`).
    employer_plan_income: float = 0.0


@dataclass(frozen=True)
class StateSpouse:
    """The spouse of a separate return, for a state that measures a limit on the income of both."""

    #: Their age and birth; the other figures are not filled in.
    member: StateMember
    #: Their federal AGI without the taxable Social Security in it.
    income: float
    #: The code of the state they file in.
    state: str


@dataclass(frozen=True)
class StateHousehold:
    """What a state's exemptions, credits and exclusions read about the return besides its income."""

    federal_agi: float = 0.0
    #: Children under 17 (the federal child tax credit's) and other dependents (older children, relatives).
    children: int = 0
    other_dependents: int = 0
    members: tuple[StateMember, ...] = ()
    #: The return's federal deduction for seniors (IRC 151(d)(5)(C)).
    federal_senior_deduction: float = 0.0
    #: On a separate return, a function that figures the spouse (None without one). Only a rule with
    #: ``separate_spouses_share`` calls it.
    separate_spouse: "Callable[[], StateSpouse | None] | None" = None

    @property
    def federal_deductions(self) -> dict[str, float]:
        """The members' ``federal_deductions`` together."""
        total: dict[str, float] = {}
        for member in self.members:
            for kind, amount in member.federal_deductions.items():
                total[kind] = total.get(kind, 0.0) + amount
        return total

    @property
    def dependents(self) -> int:
        return self.children + self.other_dependents


def _hsa(member: StateMember) -> float:
    return member.special_distributions.get("hsa", 0.0)


def _not_retirement(pack: "StateTaxPack", member: StateMember) -> float:
    """The member's distributions that the state does not treat as retirement income: from an HSA, those before 59 1/2
    and those from an inherited account, by the pack."""
    amount = _hsa(member) + sum(member.early_distributions.get(kind, 0.0) for kind in pack.early_distributions_taxed)
    if not pack.inherited_is_retirement_income:
        amount += member.special_distributions.get("inherited", 0.0)
    return amount


def _investment_loss_offset(
    totals_by_type: "Mapping[IncomeType, float]", pack: "StateTaxPack", federal_deductions: "Mapping[str, float]"
) -> float:
    """The part of a disallowed net capital loss that the pack still sets against interest and dividends."""
    income = totals_by_type.get(IncomeType.INTEREST, 0.0) + totals_by_type.get(IncomeType.QUALIFIED_DIVIDEND, 0.0)
    limit = min(pack.capital_loss_against_interest_and_dividends, federal_deductions.get("capital_loss", 0.0))
    return max(0.0, min(limit, income))


def _state_base(
    totals_by_type: "Mapping[IncomeType, float]",
    pack: "StateTaxPack",
    federal_deductions: "Mapping[str, float]",
    not_retirement: float = 0.0,
    hsa: float = 0.0,
) -> tuple[float, float]:
    """``(income, base)``: the income entering the state computation, with the ``federal_deductions`` the pack does not
    allow added back, and what is left after the pack's subtractions (before the retirement exclusion and the
    deduction). ``not_retirement`` is the part of the distributions that is not retirement income to the state
    (:func:`_not_retirement`), and ``hsa`` the part of that from an HSA."""
    treasury = state_exempt_interest(totals_by_type)
    ordinary = sum(totals_by_type.values())
    if pack.federal_deductions_disallowed:
        ordinary += sum(federal_deductions.get(kind, 0.0) for kind in pack.federal_deductions_disallowed)
        ordinary -= _investment_loss_offset(totals_by_type, pack, federal_deductions)
    base = ordinary - treasury
    if not pack.municipal_interest_taxable:
        base -= totals_by_type.get(IncomeType.TAX_EXEMPT_INTEREST, 0.0)
    if not pack.retirement_income_taxable:
        for retirement_type in RETIREMENT_INCOME_TYPES:
            base -= totals_by_type.get(retirement_type, 0.0)
        base += not_retirement
    if not pack.hsa_distributions_taxable:
        base -= hsa
    if not pack.ss_taxable:
        base -= totals_by_type.get(IncomeType.SS_BENEFIT, 0.0)
    if not pack.capital_gains_taxable:
        for gain_type in (IncomeType.SHORT_TERM_CAPITAL_GAIN, IncomeType.LONG_TERM_CAPITAL_GAIN):
            base -= totals_by_type.get(gain_type, 0.0)
    if not pack.main_home_gain_taxable:
        base -= federal_deductions.get("main_home_gain", 0.0)
    if pack.long_term_gain_exclusion:
        base -= pack.long_term_gain_exclusion * max(0.0, totals_by_type.get(IncomeType.LONG_TERM_CAPITAL_GAIN, 0.0))
    return ordinary, base


def _limit_income(
    pack: "StateTaxPack",
    household: StateHousehold,
    state_income: float,
    totals_by_type: "Mapping[IncomeType, float]",
) -> float:
    """The income the pack's limits, bands and phase-outs read (``income_limits_on``)."""
    if pack.income_limits_on == "state_income":
        return max(0.0, state_income)
    if pack.income_limits_on == "federal_agi_less_social_security":
        return household.federal_agi - totals_by_type.get(IncomeType.SS_BENEFIT, 0.0)
    return household.federal_agi


def _status_value(pack: "StateTaxPack", table: "dict[str, Any] | None", filing_status: "FilingStatus"):
    """``table``'s value for ``filing_status``, by the keys ``pack`` reads it with."""
    if not table:
        return None
    for key in _status_keys(filing_status, pack):
        if key in table:
            return table[key]
    return table.get("single")


def _older_filer(household: StateHousehold) -> StateMember:
    """The member born first, also when they died in the year at a lower age than the other's."""
    return min(household.members, key=lambda m: (-m.age if m.birth_year is None else m.birth_year, -m.age))


def _age(pack: "StateTaxPack", member: StateMember) -> int:
    """``member``'s age as the state counts it."""
    if pack.age_attained_day_before_birthday and member.attained_age is not None:
        return member.attained_age
    return member.age


def _seniors(pack: "StateTaxPack", household: StateHousehold, filers: int) -> int:
    """The filers of 65 or over."""
    return sum(1 for member in household.members[:filers] if _age(pack, member) >= 65)


def _is_eligible(pack: "StateTaxPack", rule: "StateFilerAge", member: StateMember) -> bool:
    """Whether ``member``'s age and birth year fit ``rule``."""
    age = _age(pack, member)
    if age < rule.min_age or (rule.max_age is not None and age > rule.max_age):
        return False
    born = member.birth_year
    if born is None:
        return True
    if rule.january_1_as_year_before and member.born_january_1:
        born -= 1
    return (rule.born_from is None or born >= rule.born_from) and (
        rule.born_through is None or born <= rule.born_through
    )


def _phased_out(
    pack: "StateTaxPack",
    rule: "StateRetirementExclusion",
    household: StateHousehold,
    filing_status: "FilingStatus",
    state: str,
    excluded: float,
    limit_income: float,
) -> float:
    """What the phase-out of ``rule`` leaves of the ``excluded`` amount on a return in ``state``."""
    start = _status_value(pack, rule.phaseout_start, filing_status)
    if start is None:
        return excluded
    spouses = 1
    if rule.separate_spouses_share and household.separate_spouse is not None:
        spouse = household.separate_spouse()
        if spouse is not None:
            limit_income += spouse.income
            spouses += spouse.state == state and _is_eligible(pack, rule, spouse.member)
    return max(0.0, spouses * excluded - max(0.0, limit_income - start)) / spouses


def _share_by_income(rows: "list[list[float]]", income: float) -> float:
    for income_max, share in rows:
        if income <= income_max:
            return share
    return 0.0


def _retirement_exclusion(
    pack: "StateTaxPack",
    household: StateHousehold,
    filing_status: "FilingStatus",
    state: str,
    base: float,
    totals_by_type: "Mapping[IncomeType, float]",
) -> float:
    """The pack's partial retirement exclusion (or age deduction) for the return in ``state``; ``base`` is the state's
    income before it."""
    rules = pack.retirement_exclusion
    if rules is None or not household.members:
        return 0.0
    if not isinstance(rules, list):
        rules = [rules]
    limit_income = _limit_income(pack, household, base, totals_by_type)
    total = 0.0
    for rule in rules:
        if rule.income_limit is not None and limit_income > rule.income_limit:
            continue
        amount = rule.amount
        if rule.amount_by_status is not None:
            amount = _status_value(pack, rule.amount_by_status, filing_status) or 0.0
        if rule.older_filer:
            eligible = list(household.members) if _is_eligible(pack, rule, _older_filer(household)) else []
        else:
            eligible = [m for m in household.members if _is_eligible(pack, rule, m)]
        if not eligible:
            continue
        rows = _status_value(pack, rule.share_by_income, filing_status)
        share = 1.0 if rows is None else _share_by_income(rows, limit_income)
        incomes = [share * max(0.0, m.retirement_income - _not_retirement(pack, m)) for m in eligible]
        if rule.employer_plans_only:
            incomes = [share * max(0.0, m.employer_plan_income) for m in eligible]
        if rule.applies_to == "any":
            excluded = amount * len(eligible)
        elif rule.per_return:
            excluded = min(amount, sum(incomes))
        else:
            received = [m.social_security if rule.less_social_security else 0.0 for m in eligible]
            excluded = sum(min(max(0.0, amount - ss), income) for income, ss in zip(incomes, received, strict=True))
        earned = totals_by_type.get(IncomeType.WAGES, 0.0) + totals_by_type.get(IncomeType.SELF_EMPLOYMENT, 0.0)
        if rule.other_income_earned_limit is not None and earned <= rule.other_income_earned_limit:
            unused = max(0.0, min(amount, share * limit_income) - excluded)
            others = sum(
                _state_base(m.income, pack, m.federal_deductions, _not_retirement(pack, m), _hsa(m))[1]
                for m in household.members
                if m not in eligible
            )
            excluded += min(unused, max(0.0, base - others - excluded))
        total += _phased_out(pack, rule, household, filing_status, state, excluded, limit_income)
    return min(max(base, 0.0), total)


def _senior_deduction(
    pack: "StateTaxPack",
    household: StateHousehold,
    filing_status: "FilingStatus",
    base: float,
    totals_by_type: "Mapping[IncomeType, float]",
    retirement_exclusion: float,
    exemptions: float,
) -> float:
    """What the pack's deduction for an older filer adds to the ``retirement_exclusion`` taken; ``base`` is the income
    left after it."""
    if not pack.senior_deduction or not household.members:
        return 0.0
    older = _older_filer(household)
    rule = next((rule for rule in pack.senior_deduction if _is_eligible(pack, rule, older)), None)
    if rule is None:
        return 0.0
    amount = (_status_value(pack, rule.amount_by_status, filing_status) or 0.0) - retirement_exclusion
    if "exemptions" in rule.reduced_by:
        amount -= exemptions
    if "social_security" in rule.reduced_by:
        amount -= totals_by_type.get(IncomeType.SS_BENEFIT, 0.0)
    income = base
    if rule.income == "investment":
        income = min(base, sum(totals_by_type.get(kind, 0.0) for kind in NET_INVESTMENT_TYPES))
    return max(0.0, min(amount, income))


def _exemptions(
    pack: "StateTaxPack", household: StateHousehold, filing_status: "FilingStatus", limit_income: float
) -> float:
    filers = _filers(filing_status)
    personal, dependent = pack.personal_exemption, pack.dependent_exemption
    bands = _status_value(pack, pack.exemption_by_agi, filing_status)
    if bands:
        amount = 0.0
        for agi_max, value in bands:
            if limit_income <= agi_max:
                amount = value
                break
        personal = dependent = amount
    seniors = _seniors(pack, household, filers)
    senior = pack.additional_exemption_65
    if isinstance(senior, dict):
        senior = _status_value(pack, senior, filing_status) or 0.0
    total = personal * filers + dependent * household.dependents + senior * seniors
    rows = _status_value(pack, pack.child_deduction, filing_status)
    if rows and household.children:
        for low, high, amount in rows:
            if low <= limit_income <= high:
                total += amount * household.children
                break
    return total


def _credits(
    pack: "StateTaxPack", household: StateHousehold, filing_status: "FilingStatus", limit_income: float
) -> float:
    filers = _filers(filing_status)
    seniors = _seniors(pack, household, filers)
    other = pack.other_dependent_credit if pack.other_dependent_credit is not None else pack.dependent_credit
    personal = filers
    if filing_status.name == "QUALIFYING_SURVIVING_SPOUSE":
        personal = pack.surviving_spouse_personal_credits
    items = [pack.personal_credit] * personal + [pack.senior_credit] * seniors
    items += [pack.dependent_credit] * household.children + [other] * household.other_dependents
    rule = pack.credit_phaseout
    if rule is not None:
        start = _status_value(pack, rule.start, filing_status)
        if start is not None and limit_income > start:
            step = (
                rule.step_separate
                if filing_status.name == "MARRIED_FILING_SEPARATELY" and rule.step_separate
                else rule.step
            )
            steps = -(-(limit_income - start) // step)
            items = [max(0.0, item - rule.per_step * steps) for item in items]
    return sum(items)


def _separate_investment_income(
    pack: "StateTaxPack",
    household: StateHousehold,
    filing_status: "FilingStatus",
    base: float,
    totals_by_type: "Mapping[IncomeType, float]",
) -> float:
    """The part of ``base`` that a separate filer's deductions do not reach (0 where the pack has no such rule)."""
    if pack.separate_exemptions_cover_investments or filing_status.name != "MARRIED_FILING_SEPARATELY":
        return 0.0
    income = sum(totals_by_type.get(kind, 0.0) for kind in NET_INVESTMENT_TYPES if kind not in STATE_EXEMPT_TYPES)
    income -= _investment_loss_offset(totals_by_type, pack, household.federal_deductions)
    return max(0.0, min(base, income))


def _short_term_gain_extra(
    pack: "StateTaxPack", totals_by_type: "Mapping[IncomeType, float]", base: float, taxable: float
) -> float:
    """The tax on net short-term gains above the pack's rates. What the return's deductions took of ``base``, leaving
    ``taxable``, came off the other income first, then these gains, then long-term gains."""
    if not pack.short_term_gain_extra_rate:
        return 0.0
    gain = max(0.0, totals_by_type.get(IncomeType.SHORT_TERM_CAPITAL_GAIN, 0.0))
    other = base - gain - max(0.0, totals_by_type.get(IncomeType.LONG_TERM_CAPITAL_GAIN, 0.0))
    left = max(0.0, gain - max(0.0, base - taxable - max(0.0, other)))
    return min(left, taxable) * pack.short_term_gain_extra_rate / 100


def _bracket_tax(base: float, rows, pack: "StateTaxPack") -> tuple[float, tuple]:
    """Tax on ``base``: marginal accumulation, or a schedule with a base tax per row (``bracket_base_tax``)."""
    if pack.bracket_base_tax is None:
        return apply_brackets(base, rows), tuple(bracket_slices(base, rows))
    tax = 0.0
    for index, (low, high, rate) in enumerate(rows):
        start = low - 1 if low > 0 else 0
        if base > start:
            tax = (
                pack.bracket_base_tax[index] + (min(base, high) - start) * rate / 100
                if rate
                else pack.bracket_base_tax[index]
            )
    slices = tuple(bracket_slices(base, rows))
    return tax, slices


def state_income_tax_detail(
    totals_by_type: "dict[IncomeType, float]",
    filing_status: "FilingStatus",
    state: str | None,
    legacy_agi_base: float,
    config: "FinancialConfig | None" = None,
    *,
    household: StateHousehold | None = None,
    year: int | None = None,
) -> StateTaxDetail:
    """:func:`state_income_tax_for_unit` with every intermediate line (the one computation of it).

    ``household`` (federal AGI, dependents, members' ages and incomes) feeds the pack's exemptions,
    credits and retirement exclusions. ``year`` picks a year-keyed pack's entry (a year view of the config has
    already resolved it). An unknown state raises :class:`~life_model.countries.us.config.UnknownStateError`.
    """
    state_config = _fin(config).tax.state
    from ..config import DEFAULT_STATE_KEY

    household = household or StateHousehold()
    resolved = state_config.resolve_state_code(state)
    pack = state_config.get_pack(state, year)

    # Interest no state may tax (US Treasuries) never enters a state base; nor does municipal interest (outside the
    # federal base, and treated as in-state) unless the pack taxes it.
    treasury = state_exempt_interest(totals_by_type)
    if resolved == DEFAULT_STATE_KEY:
        # ``DEFAULT`` flat rate applied to the federal taxable-income base, less Treasury interest.
        taxable = max(legacy_agi_base - treasury, 0.0)
        rate = pack.flat_rate or 0.0
        return StateTaxDetail(
            state=resolved,
            method="flat_agi",
            income=legacy_agi_base,
            subtractions=treasury,
            deduction=0.0,
            taxable_income=taxable,
            flat_rate=rate,
            brackets=(),
            tax=taxable * rate / 100,
        )

    ordinary, base = _state_base(
        totals_by_type,
        pack,
        household.federal_deductions,
        sum(_not_retirement(pack, m) for m in household.members),
        sum(_hsa(m) for m in household.members),
    )
    limit_income = _limit_income(pack, household, base, totals_by_type)
    exemptions = _exemptions(pack, household, filing_status, limit_income)
    excluded = _retirement_exclusion(pack, household, filing_status, resolved, base, totals_by_type)
    base -= excluded
    base -= _senior_deduction(pack, household, filing_status, base, totals_by_type, excluded, exemptions)
    if pack.federal_senior_deduction:
        base -= min(max(0.0, base), household.federal_senior_deduction)
    subtractions = ordinary - base
    deduction = _state_standard_deduction(pack, filing_status) + exemptions
    if pack.payroll_tax_deduction:
        deduction += sum(min(pack.payroll_tax_deduction, m.payroll_tax) for m in household.members)
    before, beyond_reach = base, _separate_investment_income(pack, household, filing_status, base, totals_by_type)
    base = max(base - beyond_reach - deduction, 0.0) + beyond_reach
    short_term_extra = _short_term_gain_extra(pack, totals_by_type, before, base)
    credits_available = _credits(pack, household, filing_status, limit_income)

    if pack.brackets is not None:
        rows = _bracket_rows(pack, filing_status)
        gross, slices = _bracket_tax(base, rows, pack)
        gross += short_term_extra
        credits = min(gross, credits_available)
        return StateTaxDetail(
            state=resolved,
            method="brackets",
            income=ordinary,
            subtractions=subtractions,
            deduction=deduction,
            taxable_income=base,
            flat_rate=None,
            brackets=slices,
            tax=gross - credits,
            exemptions=exemptions,
            credits=credits,
        )
    rate = pack.flat_rate or 0.0
    gross = base * rate / 100 + short_term_extra
    credits = min(gross, credits_available)
    return StateTaxDetail(
        state=resolved,
        method="flat",
        income=ordinary,
        subtractions=subtractions,
        deduction=deduction,
        taxable_income=base,
        flat_rate=rate,
        brackets=(),
        tax=gross - credits,
        exemptions=exemptions,
        credits=credits,
    )


def _retirement_share(part: "Mapping[IncomeType, float]", whole: "Mapping[IncomeType, float]") -> float:
    """The share of the ``whole`` year's retirement income received in ``part`` (0 without any)."""
    total = sum(whole.get(kind, 0.0) for kind in RETIREMENT_INCOME_TYPES)
    return sum(part.get(kind, 0.0) for kind in RETIREMENT_INCOME_TYPES) / total if total else 0.0


def part_year_state_tax_detail(
    allocations: "dict[str, dict[IncomeType, float]]",
    filing_status: "FilingStatus",
    legacy_agi_base: float,
    config: "FinancialConfig | None" = None,
    *,
    household: StateHousehold | None = None,
    final_state: str | None = None,
    untaxed: "tuple[str | None, ...]" = (),
    federal_deductions: "Mapping[str | None, Mapping[str, float]] | None" = None,
) -> StateTaxDetail:
    """State tax for a year with more than one state of residence, by the income-ratio method
    of the part-year returns of California (Form 540NR) and New York (IT-203), which many states share.

    ``untaxed`` names allocations that are in the whole year's income but taxed by no state (``None``: the months
    lived outside the U.S.). ``federal_deductions`` holds the federal deductions a state may not allow
    (:attr:`StateMember.federal_deductions`) taken from each allocation.

    ``allocations`` maps each state of residence (in the order lived in) to the income received while
    living there: wages by the months worked there, investment and other income by residency when it was
    received. For each state: the tax as if a full-year resident on the whole year's income, times that
    state's share (its base over the whole base, both after the pack's subtractions, between 0 and 1). The
    parts' deductions, exemptions and credits are prorated by the same ratio. States with other part-year
    methods (a separate part-year computation, a proration by days) are approximated by this one. Distributions
    that are not retirement income to a state (before 59 1/2, from an HSA, inherited) are spread over the year's
    retirement income.
    """
    totals: dict[IncomeType, float] = {income_type: 0.0 for income_type in IncomeType}
    for allocated in allocations.values():
        for income_type, amount in allocated.items():
            totals[income_type] += amount
    parts = []
    for code, allocated in allocations.items():
        if code in untaxed:
            continue
        full = state_income_tax_detail(totals, filing_status, code, legacy_agi_base, config, household=household)
        state_config = _fin(config).tax.state
        pack = state_config.get_pack(code)
        members = (household or StateHousehold()).members
        not_retirement, hsa = sum(_not_retirement(pack, m) for m in members), sum(_hsa(m) for m in members)
        taken, share = (federal_deductions or {}).get(code, {}), _retirement_share(allocated, totals)
        _, whole = _state_base(totals, pack, (household or StateHousehold()).federal_deductions, not_retirement, hsa)
        income, own = _state_base(allocated, pack, taken, not_retirement * share, hsa * share)
        ratio = min(1.0, max(0.0, own / whole)) if whole > 0 else 0.0
        parts.append(
            StateTaxDetail(
                state=full.state,
                method=full.method,
                income=income,
                subtractions=income - own,
                deduction=full.deduction * ratio,
                taxable_income=full.taxable_income * ratio,
                flat_rate=full.flat_rate,
                brackets=tuple(
                    (lo, hi, rate, amount * ratio, tax * ratio) for lo, hi, rate, amount, tax in full.brackets
                ),
                tax=full.tax * ratio,
                exemptions=full.exemptions * ratio,
                credits=full.credits * ratio,
            )
        )
    last = parts[-1]
    state = final_state if final_state is not None else last.state
    return StateTaxDetail(
        state=state,
        method="part_year",
        income=sum(p.income for p in parts),
        subtractions=sum(p.subtractions for p in parts),
        deduction=sum(p.deduction for p in parts),
        taxable_income=sum(p.taxable_income for p in parts),
        flat_rate=None,
        brackets=(),
        tax=sum(p.tax for p in parts),
        exemptions=sum(p.exemptions for p in parts),
        credits=sum(p.credits for p in parts),
        parts=tuple(parts),
    )
