# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""From a simulated person to the facts of their Canadian return.

:func:`t1_facts` sorts a year's :class:`~life_model.countries.ca.returns.CAIncome` onto the lines of the T1 and adds
what the profile carries (:class:`Carryforwards`: gifts, net capital losses and minimum tax of earlier years).
:func:`carry_forward` is what a settled return leaves for the next year.
"""

from dataclasses import dataclass, replace
from typing import Any

from ...ledger import FlowKind
from ...tax.income import IncomeType
from .children import child_care_expenses, child_care_limit, dependants, eligible_dependant_income
from .config import CATaxYear
from .features import missing
from .fhsa import closing_excess, fhsa_deduction, fhsa_state
from .home_buyers import bought_first_home
from .payroll import CPP, CPP2, EI, MONTHS, ReturnContributions, pensionable_months, settle_contributions
from .property import is_flipped
from .t1 import T1Facts, T1Return

__all__ = [
    "CONTRIBUTORS_SHARE",
    "NO_CARRYFORWARDS",
    "Carryforwards",
    "age_on_return",
    "carry_forward",
    "of_plan",
    "return_contributions",
    "spousal_income",
    "t1_facts",
    "year_law",
]

#: Interest of any kind is taxed alike in Canada.
_INTEREST = frozenset({IncomeType.INTEREST, IncomeType.TREASURY_INTEREST, IncomeType.TAX_EXEMPT_INTEREST})
_GAINS = frozenset({IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.SHORT_TERM_CAPITAL_GAIN})
#: The registered kinds whose withdrawals are eligible pension income from the senior age (a RRIF's; a locked-in
#: account's, paid through its life income fund), and those reported as RRSP income.
_FUND_KINDS = frozenset({"rrif", "lira"})
_RRSP_KINDS = frozenset({"rrsp", "spousal_rrsp"})
#: The attribute of a fund's payment that somebody reports as the contributor, on a fund they took over later.
CONTRIBUTORS_SHARE = "contributors_share"
#: The fact each public pension's benefits are (another country's needs the ``cross_border`` feature).
_PENSION_FACTS = {"ca_cpp": "cpp_benefits", "ca_oas": "oas_pension"}
#: The fact each FHSA payment is: the holder's own withdrawal, or what a beneficiary receives at the holder's death.
_FHSA_LINES = {"fhsa": "fhsa_income", "fhsa_death": "fhsa_death_income"}


@dataclass(frozen=True)
class Carryforwards:
    """What earlier returns leave a year, in CAD."""

    #: Unclaimed gifts as ``(year given, amount)``, oldest first.
    gifts: tuple[tuple[int, float], ...] = ()
    #: Net capital losses, before the inclusion rate.
    capital_losses: float = 0.0
    #: Minimum tax as ``(year paid, amount)``, oldest first.
    minimum_tax: tuple[tuple[int, float], ...] = ()


NO_CARRYFORWARDS = Carryforwards()


def year_law(member: Any, year: int) -> CATaxYear:
    """The values of ``year`` with its federal and Ontario sections.

    Raises:
        LookupError: the year is before the first one in the pack's table (later years are projected).
    """
    config = member.model.year_config_for("CA", year)
    law = config.this_year
    if law is None or law.federal is None or law.ontario is None:
        published = config.published_years()
        first = published[0] if published else None
        raise LookupError(
            f"Canada's tax_years table has no federal and Ontario values for {year}: it starts in {first}"
        )
    return law


def _given(member: Any, year: int) -> float:
    """The gifts to charities ``member`` made this year, in CAD at the rate of their month (a gift of shares at its value)."""
    model = member.model
    if year != model.year:
        return 0.0
    total = 0.0
    for donation in member.donations:
        cash = donation.get_tax_deduction_amount()
        shares = donation.property_by_currency if donation.get_property_deduction_amount() else {}
        if not cash and not shares:
            continue
        when = (year, _month_given(member, donation, year))
        if cash:
            total += model.fx.convert(cash, donation.cash_currency or member.currency, "CAD", when=when)
        total += sum(model.fx.convert(value, code, "CAD", when=when) for code, value in shares.items())
    return total


def _month_given(member: Any, donation: Any, year: int) -> int:
    """The month of ``year`` in which ``member`` made ``donation``'s gift, by the ledger."""
    gifts = (
        entry.month
        for entry in member.model.ledger.for_year(year)
        if entry.kind == FlowKind.GIFT and entry.agent_id == member.unique_id and entry.sink == donation.charity_name
    )
    return next(gifts, member.model.month)


def t1_facts(member: Any, year: int, income: Any, law: CATaxYear, carried: Carryforwards) -> T1Facts:
    """``member``'s facts for ``year`` from the ``income`` booked so far (see the module docstring)."""
    amounts: dict[str, float] = {}

    def add(name: str, amount: float) -> None:
        amounts[name] = amounts.get(name, 0.0) + amount

    for item in income.items:
        kind, source = item.income_type, item.entry.source
        if kind is IncomeType.WAGES:
            add("employment", item.amount)
        elif kind is IncomeType.SELF_EMPLOYMENT:
            add("self_employment", item.amount)
        elif kind is IncomeType.PENSION:
            add("pension" if _periodic(item.entry) else "other_income", item.amount)
        elif kind is IncomeType.SS_BENEFIT:
            if source not in _PENSION_FACTS:
                raise missing("cross_border")
            add(_PENSION_FACTS[source], item.amount)
        elif kind is IncomeType.QUALIFIED_DIVIDEND:
            if item.entry.source_country not in (None, "CA"):
                add("interest", item.amount)
            elif (item.entry.attributes or {}).get("eligible", True):
                add("eligible_dividends", item.amount)
            else:
                add("other_dividends", item.amount)
        elif kind in _INTEREST:
            add("interest", item.amount)
        elif kind in _GAINS and source == "home_sale" and is_flipped(item.entry.origin, year, item.month):
            add("other_income", item.amount)
        elif kind in _GAINS:
            add("capital_gains", item.amount)
        elif kind is IncomeType.PRETAX_DISTRIBUTION and source in _FUND_KINDS:
            add("survivor_fund_payments" if _taken_over(member, item.entry) else "fund_payments", item.amount)
        elif kind is IncomeType.PRETAX_DISTRIBUTION and source in _RRSP_KINDS:
            add("rrsp_income", item.amount)
        elif kind is IncomeType.PRETAX_DISTRIBUTION and source in _FHSA_LINES:
            add(_FHSA_LINES[source], item.amount)
        else:
            add("other_income", item.amount)
    for name, amount in (
        ("rrsp_income", member.profile("CA").hbp.income(year)),
        ("fhsa_income", closing_excess(member, year)),
    ):
        if amount:
            add(name, amount)
    pay = return_contributions(member, year, amounts.get("self_employment", 0.0), law)
    return T1Facts(
        age=age_on_return(member, year),
        cpp_credit_base=pay.cpp_credit_base,
        ei_credit_base=pay.ei_credit_base,
        home_buyers_amount=_home_buyers_amount(member, year, law),
        enhanced_cpp_deduction=pay.enhanced_deduction,
        self_employed_cpp_credit_base=pay.self_employed_credit_base,
        self_employed_cpp_deduction=pay.self_employed_deduction,
        gifts=_given(member, year) + sum(amount for _, amount in carried.gifts),
        capital_losses_carried=carried.capital_losses,
        minimum_tax_carried=sum(amount for _, amount in carried.minimum_tax),
        rrsp_deduction=_rrsp_deduction(member, year),
        fhsa_deduction=_fhsa_deduction(member, year),
        final=_died_in(member, year),
        split_share=_part_married(member, year),
        widowed=getattr(member, "spouse_death_year", None) == year,
        dependants=dependants(member, year, law.ontario.tax_reduction_dependant_age),
        eligible_dependant_income=eligible_dependant_income(member, year, law.federal),
        child_care_expenses=child_care_expenses(member, year),
        child_care_limit=child_care_limit(member, year, law.federal),
        **amounts,
    )


def _taken_over(member: Any, entry: Any) -> bool:
    """Whether a fund's payment is from one that ``member`` had taken over from a spouse who died."""
    if CONTRIBUTORS_SHARE in (entry.attributes or {}):
        return False
    fund = getattr(entry.origin, "account", entry.origin)  # a withdrawal being sized names its account
    return any(one is fund for one in member.profile("CA").funds_taken_over)


def _died_in(member: Any, year: int) -> bool:
    return member.death_period is not None and member.death_period[0] == year


def age_on_return(member: Any, year: int) -> int:
    """``member``'s age at the end of ``year``, or at their death in it."""
    return member.age if _died_in(member, year) else member.age_in(year)


def _home_buyers_amount(member: Any, year: int, law: CATaxYear) -> float:
    """The home buyers' amount ``member`` could claim for ``year`` (:mod:`~life_model.countries.ca.home_buyers`)."""
    federal = law.federal
    return federal.home_buyers_amount if bought_first_home(member, year, federal.home_buyers_years) else 0.0


def _part_married(member: Any, year: int) -> float:
    """The part of ``member``'s ``year`` (which a death ends) that they were married in: the months from the one of a marriage
    in it, through the one their spouse died in (Form T1032, line 18, "Number of months married", and its note 1: for a death,
    out of the months "up to and including the month of death"). 1.0 for a marriage that lasted the year, and for somebody who is not married."""
    in_year = _last_month(member, year)
    last = member.spouse_death_month if member.spouse_death_year == year else in_year
    married = member.profile("CA").married_on
    first = married[1] if married is not None and married[0] == year else 1
    return max(0, last - first + 1) / in_year


def _rrsp_deduction(member: Any, year: int) -> float:
    """``member``'s RRSP deduction for ``year``, for the contributions made so far."""
    from .accounts import room_in, rrsp_deduction

    state = room_in(member, "rrsp", year)
    if state is None:
        return 0.0
    # An excess in an FHSA that closes counts as a contribution.
    return rrsp_deduction(state, member.profile("CA").hbp.outside_room(year) - closing_excess(member, year))


def _fhsa_deduction(member: Any, year: int) -> float:
    """``member``'s FHSA deduction for ``year``, for the contributions made so far."""
    state = fhsa_state(member, year)
    return fhsa_deduction(state, member, year) if state is not None else 0.0


def spousal_income(member: Any, income: Any) -> float:
    """What ``member``'s ``income`` has of withdrawals from a spouse's plans (attributed on Form T2205)."""
    owners = ((item.amount, getattr(item.entry.origin, "person", None)) for item in income.items if of_plan(item.entry))
    return sum(amount for amount, owner in owners if owner is not member)


def of_plan(entry: Any) -> bool:
    """Whether the entry is a withdrawal from an RRSP or a RRIF."""
    return entry.income_type is IncomeType.PRETAX_DISTRIBUTION and entry.source in _RRSP_KINDS | _FUND_KINDS


def return_contributions(member: Any, year: int, profit: float, law: CATaxYear) -> ReturnContributions:
    """What ``member``'s return for ``year`` settles of CPP and EI: the contributions withheld from pay, and those on
    ``profit`` (:func:`~life_model.countries.ca.payroll.settle_contributions`)."""
    payments = member.profile("CA").payments.get(year)
    withheld = payments.contributions if payments is not None else {}
    if not withheld and profit <= 0:
        return ReturnContributions()
    months = _pensionable(member, year, law)
    paid = [] if payments is None else payments.wages(member.model, year)
    return settle_contributions(
        slips=tuple(sum(by_month.get(month, 0.0) for month in months) for by_month in paid),
        insurable=sum(sum(by_month.values()) for by_month in paid),
        cpp=withheld.get(CPP, 0.0),
        cpp2=withheld.get(CPP2, 0.0),
        ei=withheld.get(EI, 0.0),
        profit=profit,
        law=law.payroll,
        months=len(months),
        profit_share=_months_by_age(member, year, law) / MONTHS,
    )


def _pensionable(member: Any, year: int, law: CATaxYear) -> range:
    """The months of ``year`` CPP applies to: through the month of a death in it (Schedule 8, Part 2)."""
    months = pensionable_months(member.birth_year, member.birth_month, year, law.payroll)
    return range(months.start, min(months.stop, _last_month(member, year) + 1))


def _months_by_age(member: Any, year: int, law: CATaxYear) -> int:
    """How many months of ``year`` CPP applies to by ``member``'s age, a death in the year aside (Schedule 8, Part 4, note 1).
    Somebody who died before the month of the last birthday did not reach that age."""
    months = pensionable_months(member.birth_year, member.birth_month, year, law.payroll)
    if months and months.stop - 1 > _last_month(member, year):
        return MONTHS + 1 - months.start
    return len(months)


def _last_month(member: Any, year: int) -> int:
    """The last month of ``year`` that ``member`` lived in."""
    return member.death_period[1] if _died_in(member, year) else MONTHS


def _periodic(entry: Any) -> bool:
    """Whether a pension payment is one of a lifetime pension's (a lump sum is not eligible pension income)."""
    return (entry.attributes or {}).get("payment", "periodic") == "periodic"


def carry_forward(year: int, facts: T1Facts, result: T1Return, carried: Carryforwards, law: CATaxYear) -> Carryforwards:
    """What the return for ``year`` leaves the next one: gifts not claimed (the oldest are claimed first, and lapse after
    the carry-forward years), capital losses not used with the year's own, and minimum tax not recovered with the
    year's own."""
    federal = law.federal
    brought = sum(amount for _, amount in carried.gifts)
    gifts = _use_oldest((*carried.gifts, (year, facts.gifts - brought)), result.gifts_first_tier + result.gifts_above)
    minimum = _use_oldest((*carried.minimum_tax, (year, result.minimum_tax_excess)), result.minimum_tax_applied)
    return replace(
        carried,
        gifts=tuple((when, left) for when, left in gifts if year - when < federal.charitable_carryforward_years),
        capital_losses=carried.capital_losses - result.capital_losses_applied + max(0.0, -facts.capital_gains),
        minimum_tax=tuple((when, left) for when, left in minimum if year - when < federal.amt_carryforward_years),
    )


def _use_oldest(entries: "tuple[tuple[int, float], ...]", used: float) -> "list[tuple[int, float]]":
    """``entries`` after taking ``used`` from the oldest first; empty ones are dropped."""
    left = []
    for when, amount in entries:
        taken = min(amount, used)
        used -= taken
        if amount - taken > 0:
            left.append((when, amount - taken))
    return left
