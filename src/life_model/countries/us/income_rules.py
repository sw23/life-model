# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. groupings of the shared income vocabulary.

:class:`~life_model.tax.income.IncomeType` is every country's vocabulary; how the U.S. groups it is U.S. law
and lives here:

* :data:`PREFERENTIAL_TYPES`: taxed on the capital-gains rate schedule (long-term gains, qualified dividends);
* :data:`NON_TAXABLE_TYPES`: outside both income-tax bases (municipal interest);
* :data:`NET_INVESTMENT_TYPES`: the §1411 net investment income base (with the net capital loss deducted);
* :data:`RETIREMENT_INCOME_TYPES`: a state's retirement-income exclusion base;
* :func:`federal_deductions_by_month`: the federal deductions a state may not allow;
* :data:`STATE_EXEMPT_TYPES` and :func:`state_exempt_interest`: interest no state may tax (U.S. Treasury
  interest, 31 U.S.C. §3124).

The functions below total a list of entries (already in dollars) by those groupings. The ``ledger_*`` functions
read a person's :class:`~life_model.tax.income.IncomeLedger` the way the U.S. return does (its
:meth:`~life_model.tax.income.IncomeLedger.legacy_entries`, in dollars); the U.S. alias table installs them on the
ledger under their legacy names (``ordinary_taxable``, ``preferential_income``, ``net_investment_income``,
``fica_wages``, ``retirement_income``, ...). ``IncomeLedger.totals_by_type()`` and the raw entries are the neutral API
another tax system reads. ``life_model.tax.income`` keeps the grouping names, :data:`US_TAX_CURRENCY` and
:func:`entry_in_usd` importable.
"""

from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING

from ...tax.income import IncomeEntry, IncomeType, entry_in
from .tax.net_operating_loss import SOURCE as NET_OPERATING_LOSS_SOURCE

if TYPE_CHECKING:
    from ...people.person import Person
    from ...tax.income import IncomeLedger

__all__ = [
    "CAPITAL_LOSS_CARRYFORWARD_SOURCE",
    "CAPITAL_LOSS_DEDUCTION_SOURCE",
    "CAPITAL_LOSS_NETTING_SOURCE",
    "EMPLOYER_HSA_MEMO",
    "FUND_SALE_SOURCE",
    "GROWTH_SOURCE",
    "NET_INVESTMENT_TYPES",
    "NON_TAXABLE_TYPES",
    "OTHER_UNTAXED_DISTRIBUTIONS",
    "PFIC_SOURCE",
    "PREFERENTIAL_TYPES",
    "RETIREMENT_INCOME_TYPES",
    "RETURN_SOURCES",
    "STATE_EXEMPT_TYPES",
    "STUDENT_LOAN_INTEREST_SOURCE",
    "UNTAXED_DISTRIBUTIONS",
    "UNTAXED_PLAN_DISTRIBUTIONS",
    "US_TAX_CURRENCY",
    "add_deduction",
    "capital_gains_by_month",
    "early_distributions",
    "employer_plan_income",
    "entries_by_months_earned",
    "entry_in_usd",
    "federal_deductions_by_month",
    "fica_wages",
    "main_home_gains",
    "net_investment_income",
    "old_age_benefits",
    "ordinary_taxable",
    "preferential_income",
    "retirement_income",
    "set_net_operating_loss",
    "set_taxable_social_security",
    "special_distributions",
    "state_exempt_interest",
    "totals_by_type_and_month",
]

#: The currency the U.S. return is figured in: every U.S. total of a ledger is in it.
US_TAX_CURRENCY = "USD"

#: The ledger memo of the year's employer contributions to a person's HSAs.
EMPLOYER_HSA_MEMO = "employer_hsa_contributions"

#: Income types taxed under the preferential capital-gains rate schedule rather than the ordinary
#: brackets. These are excluded from :func:`ordinary_taxable` and surfaced separately as
#: :func:`preferential_income` so the stacking computation can see both bases.
#: Short-term gains are deliberately absent — they are taxed at ordinary rates.
PREFERENTIAL_TYPES = frozenset({IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.QUALIFIED_DIVIDEND})

#: Income types that are not part of either income-tax base (ordinary or preferential). They are
#: still recorded, because some rules look at them (Social Security provisional income).
NON_TAXABLE_TYPES = frozenset({IncomeType.TAX_EXEMPT_INTEREST})

#: The source of the net capital loss deducted against other income (Schedule D line 21), posted as negative ordinary
#: income.
CAPITAL_LOSS_DEDUCTION_SOURCE = "capital_loss_deduction"

#: The source of the part of the year's capital gains that losses of earlier years cancel (Schedule D lines 6 and 14),
#: posted as negative gains.
CAPITAL_LOSS_CARRYFORWARD_SOURCE = "capital_loss_carryforward"

#: The source of the entries that set the return's capital gains and losses against each other.
CAPITAL_LOSS_NETTING_SOURCE = "capital_loss_netting"

#: The source of the student loan interest deduction (Schedule 1 line 21), posted as negative ordinary income.
STUDENT_LOAN_INTEREST_SOURCE = "student_loan_interest"

#: The source of a gift straight from an IRA to a charity: its entry has the gift as the gross and the taxed part as the
#: amount (:meth:`~life_model.countries.us.ira_year.Form8606.tax_gifts`).
CHARITABLE_DISTRIBUTION_SOURCE = "qcd"

#: The ledger memo (:meth:`~life_model.tax.income.IncomeLedger.add_memo`) of what IRAs paid out untaxed: Roth money
#: and nondeductible basis (line 4a of Form 1040). The saver's credit counts it (Form 8880 line 4).
UNTAXED_DISTRIBUTIONS = "untaxed_retirement_distributions"

#: The same for 401(k)s: Roth money and after-tax contributions (line 5a).
UNTAXED_PLAN_DISTRIBUTIONS = "untaxed_plan_distributions"

#: The ledger memo of the untaxed distributions the saver's credit leaves out (IRC §25B(d)(2)(C)): what inherited accounts
#: paid out of the owner's after-tax or Roth money, and the nondeductible basis in a Roth conversion.
OTHER_UNTAXED_DISTRIBUTIONS = "other_untaxed_retirement_distributions"

#: Income types that make up net investment income for the §1411 surtax: interest, dividends, and
#: capital gains. Defined by inclusion rather than by subtracting excluded categories, so a new
#: income type is outside the NIIT base until it is deliberately added here. Wages, Social Security,
#: and retirement-plan distributions are statutorily excluded.
NET_INVESTMENT_TYPES = frozenset(
    {
        IncomeType.INTEREST,
        IncomeType.TREASURY_INTEREST,
        IncomeType.QUALIFIED_DIVIDEND,
        IncomeType.SHORT_TERM_CAPITAL_GAIN,
        IncomeType.LONG_TERM_CAPITAL_GAIN,
    }
)

#: The income sources of a U.S. person's fund outside the U.S. (:mod:`~life_model.countries.us.foreign_funds`), all ordinary
#: income: the year-end inclusion, its dividends and its sales. They are net investment income (26 CFR §1.1411-10(c)(2)(ii):
#: "Amounts included in gross income under section 1296(a)(1) and amounts allowed as a deduction under section 1296(a)(2) are taken
#: into account in determining net gain attributable to the disposition of property"; §1411(c)(1)(A)(i) and (iii) for the others). A
#: deduction above the year's gains comes off the other investment income too, as the instructions of Form 8960 (line 6) have it; the
#: regulation has it in net gain, which "may not be less than zero", with the excess allowed for "losses described in section 165"
#: (§1.1411-4(d)(2), (f)(4)(i)).
PFIC_SOURCE = "pfic_mark_to_market"
FUND_SALE_SOURCE = "brokerage_sale"
#: The year's growth of a plan under another country's law that no treaty defers for the U.S., taxed as the mark-to-market of the funds in
#: it, and net investment income as that is: such a plan is no "qualified plan or arrangement", which are those of §§401(a), 403(a),
#: 403(b), 408, 408A and 457(b) (26 CFR §1.1411-8(a)).
GROWTH_SOURCE = "foreign_account_growth"
_FUND_SOURCES = frozenset({PFIC_SOURCE, FUND_SALE_SOURCE, "dividend", GROWTH_SOURCE})

#: Pre-tax retirement distributions and pensions: the base of a state's retirement-income exclusion.
RETIREMENT_INCOME_TYPES = (IncomeType.PRETAX_DISTRIBUTION, IncomeType.PENSION)

#: Interest no state may tax: U.S. Treasury interest (31 U.S.C. §3124). Every state pack excludes it, and the
#: ``DEFAULT`` flat rate subtracts it from the federal base. (Municipal interest, outside the federal base and
#: treated as in-state, is subtracted from a pack's base separately.)
STATE_EXEMPT_TYPES = (IncomeType.TREASURY_INTEREST,)


def ordinary_taxable(entries: "Iterable[IncomeEntry]") -> float:
    """Ordinary taxable income (the ordinary-rate base): everything but preferential and non-taxable income."""
    return sum(
        e.amount for e in entries if e.income_type not in PREFERENTIAL_TYPES and e.income_type not in NON_TAXABLE_TYPES
    )


def preferential_income(entries: "Iterable[IncomeEntry]") -> float:
    """Net long-term capital gains plus qualified dividends (the preferential-rate base), unclamped."""
    return sum(e.amount for e in entries if e.income_type in PREFERENTIAL_TYPES)


def net_investment_income(entries: "Iterable[IncomeEntry]", previewed_gains: float = 0.0) -> float:
    """Net investment income for the §1411 surtax base (never negative), less the net capital loss deducted against
    other income (Form 8960 line 5a; Treas. Reg. §1.1411-4(d)(3)(ii), Example 1), with the ordinary income and deductions of a U.S.
    person's foreign funds and plans (:data:`PFIC_SOURCE`, :data:`GROWTH_SOURCE`). ``previewed_gains`` are gains a sale
    being sized would add: a loss already realized comes off them, as it will once the sale is made."""
    realized = sum(
        e.amount
        for e in entries
        if e.income_type in NET_INVESTMENT_TYPES
        or e.source == CAPITAL_LOSS_DEDUCTION_SOURCE
        or (e.income_type is IncomeType.ORDINARY and e.source in _FUND_SOURCES)
    )
    return max(0.0, realized + previewed_gains)


def fica_wages(entries: "Iterable[IncomeEntry]") -> float:
    """FICA-subject wages (the payroll tax base)."""
    return sum(e.fica_wages for e in entries)


def retirement_income(entries: "Iterable[IncomeEntry]") -> float:
    """Pre-tax retirement distributions and pensions (a state's retirement exclusion base)."""
    return sum(e.amount for e in entries if e.income_type in RETIREMENT_INCOME_TYPES)


def state_exempt_interest(totals_by_type: "Mapping[IncomeType, float]") -> float:
    """The interest no state may tax in ``totals_by_type`` (:data:`STATE_EXEMPT_TYPES`: Treasury interest)."""
    return totals_by_type.get(IncomeType.TREASURY_INTEREST, 0.0)


def entry_in_usd(entry: "IncomeEntry", fx) -> "IncomeEntry":
    """``entry`` with its amounts in the U.S. return's currency, converted at the entry's month
    (:func:`~life_model.tax.income.entry_in`): the entry itself when it already is."""
    return entry_in(entry, US_TAX_CURRENCY, fx)


def ledger_ordinary_taxable(ledger: "IncomeLedger") -> float:
    """Total ordinary taxable income (the ordinary-rate tax base).

    Preferential income (long-term gains, qualified dividends) is excluded — it is taxed on its
    own rate schedule and is reported by ``preferential_income``. Callers that want the full
    income tax base must add the two together (:func:`ordinary_taxable`).
    """
    return ordinary_taxable(ledger.legacy_entries())


def ledger_preferential_income(ledger: "IncomeLedger") -> float:
    """Net long-term capital gains plus qualified dividends (the preferential-rate base).

    May be negative in a net capital-loss year; loss netting and the yearly ordinary offset are
    applied at settlement, so this is a raw figure rather than a clamped one (:func:`preferential_income`).
    """
    return preferential_income(ledger.legacy_entries())


def ledger_net_investment_income(ledger: "IncomeLedger") -> float:
    """Net investment income for the §1411 surtax base (never negative; :func:`net_investment_income`)."""
    return net_investment_income(ledger.legacy_entries())


def ledger_tax_exempt_interest(ledger: "IncomeLedger") -> float:
    """Tax-exempt (municipal) interest received this year (outside both tax bases)."""
    return sum(e.amount for e in ledger.legacy_entries() if e.income_type == IncomeType.TAX_EXEMPT_INTEREST)


def ledger_fica_wages(ledger: "IncomeLedger") -> float:
    """Total FICA-subject wages (the U.S. payroll tax base, :func:`fica_wages`)."""
    return fica_wages(ledger.legacy_entries())


def ledger_self_employment_income(ledger: "IncomeLedger") -> float:
    """Schedule C net profit recorded this year (the Schedule SE base)."""
    return sum(e.amount for e in ledger.legacy_entries() if e.income_type == IncomeType.SELF_EMPLOYMENT)


def ledger_retirement_income(ledger: "IncomeLedger") -> float:
    """Pre-tax retirement distributions and pensions this year (a state's retirement exclusion base,
    :func:`retirement_income`)."""
    return retirement_income(ledger.legacy_entries())


def early_distributions(person: "Person") -> dict[str, float]:
    """``person``'s taxable retirement distributions this year from before they were 59 1/2, by kind: ``"withdrawal"``
    from an account, ``"conversion"`` to a Roth account, ``"annuity"`` for a qualified annuity's payments for life.

    Each entry counts by the owner's exact age in its month. An employer's pension is paid under the plan's own
    retirement rule and inherited money on a death, so neither is early. Money from an HSA is no retirement income at
    any age (:func:`special_distributions`).
    """
    from ...model import month_index
    from .accounts import federal_retirement_age

    limit = federal_retirement_age(person.model.config) * 12
    birth = month_index(person.birth_year, person.birth_month)
    out: dict[str, float] = {}
    for entry in person.income.legacy_entries():
        annuity = entry.income_type is IncomeType.PENSION and entry.source == "annuity"
        if not annuity and (
            entry.income_type is not IncomeType.PRETAX_DISTRIBUTION or entry.source in _SPECIAL_DISTRIBUTIONS
        ):
            continue
        month = person.model.month if entry.month is None else entry.month
        if month_index(person.model.year, month) - birth >= limit:
            continue
        kind = "withdrawal"
        if entry.source == "roth_conversion":
            kind = "conversion"
        elif annuity and getattr(entry.origin, "is_annuitized", False):
            kind = "annuity"
        out[kind] = out.get(kind, 0.0) + entry.amount
    return out


#: The sources of taxable distributions that a state may not take for the owner's retirement income: an HSA's (non-medical
#: ones, and an ended account's value to its heir) and inherited accounts'.
_SPECIAL_DISTRIBUTIONS = ("hsa", "inherited")


def special_distributions(ledger: "IncomeLedger") -> dict[str, float]:
    """The ledger's taxable distributions from an HSA (``"hsa"``) and from accounts inherited from someone other than a
    spouse (``"inherited"``)."""
    out: dict[str, float] = {}
    for entry in ledger.legacy_entries():
        if entry.income_type is IncomeType.PRETAX_DISTRIBUTION and entry.source in _SPECIAL_DISTRIBUTIONS:
            out[entry.source] = out.get(entry.source, 0.0) + entry.amount
    return out


def employer_plan_income(ledger: "IncomeLedger") -> float:
    """The part of :func:`ledger_retirement_income` that an employer's plan paid: pensions, and what comes out of 401(k)s
    (withdrawals, required minimums and conversions inside the plan). Not an IRA, an annuity bought from an insurer, an HSA,
    an inherited account or a self-employed person's own plan, a solo 401(k)."""
    from .agents.job401k import Job401kAccount

    return sum(
        entry.amount
        for entry in ledger.legacy_entries()
        if (entry.income_type is IncomeType.PENSION and entry.source != "annuity")
        or (
            entry.income_type is IncomeType.PRETAX_DISTRIBUTION
            and (entry.source == "401k" or isinstance(entry.origin, Job401kAccount))
            and not getattr(entry.origin, "is_solo", False)
        )
    )


def old_age_benefits(ledger: "IncomeLedger") -> float:
    """The U.S. Social Security received in the year, taxed or not."""
    return sum(
        entry.gross
        for entry in ledger.legacy_entries()
        if entry.income_type is IncomeType.SS_BENEFIT and entry.source == "social_security"
    )


def main_home_gains(person: "Person") -> "dict[int | None, float]":
    """What of ``person``'s capital gains this year is the federally taxed gain on a main home, by the month of the sale:
    of a sale that met the tests of IRC §121 on their return (``USProfile.main_homes_sold``), and at most their net gain
    of the year, since a loss on something else comes off it."""
    from .profile import us_record

    record = us_record(person)
    sold = [] if record is None else [home for home, year in record.main_homes_sold if year == person.model.year]
    if not sold:
        return {}
    out: dict[int | None, float] = {}
    for entry in person.income.legacy_entries():
        if entry.source == "home_sale" and any(entry.origin is home for home in sold):
            out[entry.month] = out.get(entry.month, 0.0) + entry.amount
    total = sum(out.values())
    net = max(0.0, sum(capital_gains_by_month(person.income).values()))
    return {month: amount * min(1.0, net / total) for month, amount in out.items()} if total > 0 else {}


#: The kind (:data:`~life_model.countries.us.config.StateDisallowedDeduction`) of each federal deduction the ledger holds
#: as negative ordinary income, by its ``source``, and of the pre-tax items a paycheck's entry leaves out of its amount.
_DEDUCTION_KINDS = {
    "ira_deduction": "ira",
    "hsa_deduction": "hsa",
    "se_tax_deduction": "self_employment_tax",
    "student_loan_interest": "student_loan_interest",
    CAPITAL_LOSS_DEDUCTION_SOURCE: "capital_loss",
}
_PAY_ITEM_KINDS = {"deferral:401k": "401k_deferral", "section_125:hsa": "hsa"}


#: The sources of the entries that the return posts on the ledgers for itself (``TaxSystem.return_sources``); that of the IRA
#: deduction has the contributions' own entries too, which are for the U.S. return alone.
RETURN_SOURCES = frozenset(
    {
        CAPITAL_LOSS_DEDUCTION_SOURCE,
        CAPITAL_LOSS_CARRYFORWARD_SOURCE,
        CAPITAL_LOSS_NETTING_SOURCE,
        NET_OPERATING_LOSS_SOURCE,
        STUDENT_LOAN_INTEREST_SOURCE,
        "form_8814",
        "ira_deduction",
        "se_tax_deduction",
        "taxable_dependent_care_benefits",
    }
)

#: The sources of the entries that take capital gains and losses off each other or out of the year's income.
_NETTING_SOURCES = frozenset({CAPITAL_LOSS_NETTING_SOURCE, CAPITAL_LOSS_CARRYFORWARD_SOURCE})

#: The sources of the year-end entries that belong to no month in particular.
_YEARLY_ADJUSTMENTS = (
    STUDENT_LOAN_INTEREST_SOURCE,
    NET_OPERATING_LOSS_SOURCE,
    "taxable_dependent_care_benefits",
    "form_8814",
)


def capital_gains_by_month(ledger: "IncomeLedger") -> "dict[int | None, float]":
    """The year's own capital gains and losses in the ledger by the month booked, before the return nets them."""
    out: dict[int | None, float] = {}
    for entry in ledger.legacy_entries():
        if entry.income_type not in (IncomeType.SHORT_TERM_CAPITAL_GAIN, IncomeType.LONG_TERM_CAPITAL_GAIN):
            continue
        if entry.source not in _NETTING_SOURCES:
            out[entry.month] = out.get(entry.month, 0.0) + entry.amount
    return out


def _federal_deductions_in(entry: "IncomeEntry") -> "dict[str, float]":
    """What the federal return leaves out of or deducts from its income with ``entry``, by kind."""
    attributes = entry.attributes or {}
    if entry.income_type is IncomeType.ORDINARY:
        kind = _DEDUCTION_KINDS.get(entry.source or "")
        if entry.source == "self_employed_plan":
            kind = attributes.get("plan")
        return {kind: -entry.amount} if kind else {}
    if entry.source == CAPITAL_LOSS_CARRYFORWARD_SOURCE:
        return {"capital_loss_carryforward": -entry.amount}
    if entry.income_type is not IncomeType.WAGES or "gross" not in attributes:
        return {}
    # The items are in the paycheck's own currency and size; the entry's amount may be converted, or a share of it.
    items = sum(value for key, value in attributes.items() if key.startswith(("deferral:", "section_")))
    paid = attributes["gross"] - items
    scale = entry.amount / paid if paid else 1.0
    return {kind: attributes[key] * scale for key, kind in _PAY_ITEM_KINDS.items() if attributes.get(key)}


def _months_of_income(ledger: "IncomeLedger", kinds: "Iterable[IncomeType]") -> "dict[int | None, float]":
    """The ledger's income of ``kinds`` by the month booked, before the return nets capital gains and losses."""
    out: dict[int | None, float] = {}
    for entry in ledger.legacy_entries():
        if entry.income_type in kinds and entry.source not in _NETTING_SOURCES:
            out[entry.month] = out.get(entry.month, 0.0) + entry.amount
    return out


def entries_by_months_earned(
    person: "Person", losses: "Mapping[int | None, float] | None" = None
) -> "list[IncomeEntry]":
    """``person``'s U.S. income entries, with those the return figures at the year end put in the months of what they come
    from, for part-year state returns (California's Schedule CA (540NR), line 15, and New York's Form IT-203 instructions,
    line 18: an adjustment goes with the income it relates to):

    * half the self-employment tax, and a self-employed owner's own plan contributions, by the business profit;
    * the netting of capital gains and losses by the gains or losses it takes away, and the deduction of a net loss by the
      months of the return's ``losses``, or over the year for a loss of earlier years;
    * the part of an IRA deduction that the income does not allow by the contributions;
    * student loan interest, a net operating loss, taxable dependent care benefits and a child's income on a parent's
      return over the year."""
    ledger, model = person.income, person.model
    even = dict.fromkeys(range(model.first_month_of_year, 13), 1.0)
    weights: dict[str | None, Mapping[int | None, float]] = dict.fromkeys(_YEARLY_ADJUSTMENTS, even)
    profit = _months_of_income(ledger, (IncomeType.SELF_EMPLOYMENT,))
    weights["se_tax_deduction"] = weights["self_employed_plan"] = profit
    weights[CAPITAL_LOSS_DEDUCTION_SOURCE] = losses or even
    out = []
    for entry in ledger.legacy_entries():
        months = weights.get(entry.source)
        if entry.source in _NETTING_SOURCES:
            months = _months_of_income(ledger, (entry.income_type,))
        elif entry.source == "ira_deduction" and entry.amount > 0:
            months = {}
            for other in ledger.legacy_entries():
                if other.source == entry.source and other.amount < 0:
                    months[other.month] = months.get(other.month, 0.0) - other.amount
        total = sum(months.values()) if months else 0.0
        if not months or abs(total) < 0.005:
            out.append(entry)
            continue
        out.extend(replace(entry, amount=entry.amount * part / total, month=month) for month, part in months.items())
    return out


def federal_deductions_by_month(
    ledger: "IncomeLedger", entries: "Iterable[IncomeEntry] | None" = None
) -> "dict[int | None, dict[str, float]]":
    """The federal deductions and exclusions a state may not allow
    (:data:`~life_model.countries.us.config.StateDisallowedDeduction`) in the ledger, by the month booked (that of
    ``entries``, when given) and by kind. The employer's HSA contributions, which are never on the ledger as income, are
    spread over the year."""
    out: dict[int | None, dict[str, float]] = {}
    for entry in ledger.legacy_entries() if entries is None else entries:
        for kind, amount in _federal_deductions_in(entry).items():
            month = out.setdefault(entry.month, {})
            month[kind] = month.get(kind, 0.0) + amount
    employer = ledger.memos.get(EMPLOYER_HSA_MEMO, 0.0)
    if employer:
        for number in range(1, 13):
            out.setdefault(number, {})["employer_hsa"] = employer / 12
    return out


def ledger_ira_deduction(ledger: "IncomeLedger") -> float:
    """The deduction for traditional IRA contributions in the ledger (Schedule 1 line 20)."""
    return -sum(e.amount for e in ledger.legacy_entries() if e.source == "ira_deduction")


def ledger_wages(ledger: "IncomeLedger") -> float:
    """W-2 box 1 wages (ordinary wage entries, net of pre-tax deferrals and excluded benefits)."""
    return sum(e.amount for e in ledger.legacy_entries() if e.income_type == IncomeType.WAGES)


def ledger_social_security_benefits(ledger: "IncomeLedger") -> float:
    """Gross Social Security benefits received this year."""
    return sum(e.gross for e in ledger.legacy_entries() if e.income_type == IncomeType.SS_BENEFIT)


def ledger_taxable_social_security(ledger: "IncomeLedger") -> float:
    """The currently recorded taxable portion of this year's Social Security benefits."""
    return sum(e.amount for e in ledger.legacy_entries() if e.income_type == IncomeType.SS_BENEFIT)


def ledger_benefit_test_income(ledger: "IncomeLedger") -> float:
    """The income besides the benefits themselves that decides their taxable share (§86(b)(2)): ordinary and
    preferential income and tax-exempt interest, before the student loan interest deduction (§86(b)(2)(A))."""
    return (
        ledger_ordinary_taxable(ledger)
        - ledger_taxable_social_security(ledger)
        + ledger_preferential_income(ledger)
        + ledger_tax_exempt_interest(ledger)
        - sum(e.amount for e in ledger.legacy_entries() if e.source == STUDENT_LOAN_INTEREST_SOURCE)
    )


def set_taxable_social_security(ledger: "IncomeLedger", taxable: float) -> None:
    """Set the U.S. return's taxable portion of this year's benefits, spread over the benefit entries in
    proportion to their gross, which is negative for benefits paid back and for the copy that takes a month out of a
    full year's figures (entries without a gross, e.g. ones added directly with an amount, are left alone). With a
    ``view`` (a model with more than one country, whose other systems read the same entries) the portion is kept for
    the U.S. return's copies and the shared entries are untouched; otherwise it is each entry's ``amount``."""
    view = ledger.view
    benefit_entries = [
        e
        for e in ledger.entries
        if e.income_type == IncomeType.SS_BENEFIT and e.gross and (view is None or view.keeps(e))
    ]
    gross = sum(e.gross for e in benefit_entries)
    for entry in benefit_entries:
        share = taxable * entry.gross / gross if gross else 0.0
        if view is None:
            entry.amount = share
        else:
            ledger._us_taxable_shares[id(entry)] = (entry, share)


def set_net_operating_loss(ledger: "IncomeLedger", amount: float) -> None:
    """Set the year's net operating loss deduction on the ledger (negative ordinary income, booked in December).

    Like the taxable share of Social Security, every tax computation figures it again and records it here, so it does
    not count as a change to the ledger (:attr:`~life_model.tax.income.IncomeLedger.version`)."""
    recorded = [e for e in ledger.entries if e.source == NET_OPERATING_LOSS_SOURCE]
    if not recorded and amount:
        recorded = [
            IncomeEntry(IncomeType.ORDINARY, 0.0, source=NET_OPERATING_LOSS_SOURCE, month=12, currency=US_TAX_CURRENCY)
        ]
        ledger.entries.extend(recorded)
    for index, entry in enumerate(recorded):
        # A projection's scaled copy of the entry (the ones after the first) adds nothing.
        entry.amount = -amount if index == 0 and amount else 0.0


def add_deduction(ledger: "IncomeLedger", amount: float, *, source: str = "adjustment") -> None:
    """Record an above-the-line deduction (e.g. a deductible IRA or HSA contribution).

    Modeled as negative ordinary income, the same way the student-loan interest deduction is,
    so it reduces the income-tax base (and AGI) without touching FICA wages. ``source`` names
    the adjustment on the tax return (``"ira_deduction"``, ``"hsa_deduction"``, ...).
    """
    if amount > 0:
        ledger.add(IncomeType.ORDINARY, -amount, source=source, currency=US_TAX_CURRENCY)


def totals_by_type_and_month(ledger: "IncomeLedger") -> "dict[int | None, dict[IncomeType, float]]":
    """The ledger's U.S. totals by type (``totals_by_type()``) split by the month each entry was booked in (for
    part-year state returns)."""
    out: dict[int | None, dict[IncomeType, float]] = {}
    for entry in ledger.legacy_entries():
        totals = out.setdefault(entry.month, {income_type: 0.0 for income_type in IncomeType})
        totals[entry.income_type] += entry.amount
    return out
