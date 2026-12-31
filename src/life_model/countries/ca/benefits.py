# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The benefits a family's returns determine (features ``ccb``, ``gst_credit`` and ``trillium``).

A year's returns set what is paid from July of the next year to the June after (the *benefit year*). They are tested on
*adjusted family net income*: line 23600 of the person's return and of their spouse's. The amounts are arithmetic on a
:class:`Family` and the year's law:

* :func:`ccb_payments`: the Canada Child Benefit and the Ontario Child Benefit, each month for the children of that month;
* :func:`gst_payments`: the GST/HST credit, called the Canada Groceries and Essentials Benefit from July 2026, in July,
  October, January and April, with the one-time payment of June 2026;
* :func:`trillium_payments`: the Ontario Trillium Benefit (the sales tax credit, and the energy and property tax credit on
  the year's rent and property tax), each month.

Each month counts the people at its start: a child born in March counts from April, one who turns 6 in March has the
younger child's amount in March, and one who turns 18 in December is last paid for in December. A child to be born in the
run counts from the month after the birth.

**Small benefits** are paid at once, as the law of each says: in July, or in the first month of the benefit year that has an
amount, when the family begins to have the benefit later (a first child is born, or an adult turns 19). Whether a benefit is
small goes by the children born by then. What a later birth adds is paid in its own months.

**Who is paid** (:func:`child_benefits_payee`). The child benefits go to whoever the household names as the one primarily responsible
for the children (the ``child_benefit_recipient`` tax election), else to the mother when the couple has one, else to the first of the two:
of a marriage in a household spec, else by name. The others go to the first of the two. The CRA's page "Before you apply" for the Canada
child benefit: "the female parent is presumed to be primarily responsible for the care and upbringing of all the children in the
home", "if the other parent is primarily responsible, they should apply", and "if the child resides with same-sex parents, only one
parent should apply for all the children in the home"; Booklet RC4210 has the GST/HST credit paid "to the spouse or common-law partner
whose tax return is assessed first", which the model does not know. It is the same whichever return the model figures last. When the family changes, :func:`refigure` figures the payments left again from the next month, as the CRA does: at
a marriage on both incomes, and at a death on the survivor's own. The payment of the month of a death goes to the surviving
spouse, and without one to the estate (:func:`pay_the_estate`): Booklet RC4210, "If the recipient has died", and question 23 of
the CRA's questions and answers on the Trillium Benefit. For the child benefits the CRA's page "Keep getting your payments" says
that the entitlement stops "the month after the child is no longer in your care". The children of a person who leaves no spouse
go to the heir, whose family has their benefits from the next month, whole. What a small benefit had paid ahead for those months
is repaid from the estate of a person who leaves no spouse (:func:`repay_what_was_ahead`).
The one-time payment of June 2026 is by law a payment for January 2026 (ITA s.122.5(3.004) and (4.4)), so a later change does
not touch its amount: each recipient keeps theirs after a marriage, and a surviving spouse has the one of the person who died.
Without a spouse it is the estate's when the death is in June, else nobody's. A run that starts from February to June 2026 takes its family for January's.

**The first months of a run** are paid on returns from before it, which the household enters
(``people[].tax_history.canada.returns``, :meth:`CAProfile.add_earlier_return
<life_model.countries.ca.profile.CAProfile.add_earlier_return>`): the return two years before the first year sets the payments
to June, and the one before it those from July. Without them nothing is paid until July of the year after the first full
year. A first year that starts after January is not a whole year's income, so its return is entered too.

Left out: the child disability benefit (the model has no disability), shared custody, the Northern Ontario energy credit
and the seniors' homeowners' property tax grant, and any other province's benefits. Every home and rental the family pays for
is taken as its principal residence.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from typing import Any

from ...ledger import FlowKind
from ...people.types import GenderAtBirth
from ...tax_system import ScheduledPayment
from .calendar import benefit_year_months
from .children import age_at_start, children_of
from .config import CABenefitsYear, CAOntarioBenefitsYear
from .t1 import pct

__all__ = [
    "CCB",
    "CHILD_BENEFIT_RECIPIENT",
    "GST_CREDIT",
    "ONTARIO_CHILD_BENEFIT",
    "TRILLIUM",
    "EarlierReturn",
    "Family",
    "HousingPaid",
    "after_death",
    "ccb_amount",
    "ccb_payments",
    "child_benefits_payee",
    "earlier_years",
    "family_of",
    "gst_credit_amount",
    "gst_payments",
    "housing_paid",
    "ontario_child_benefit",
    "pay_the_estate",
    "property_credit",
    "refigure",
    "repay_what_was_ahead",
    "sales_tax_credit",
    "trillium_amount",
    "trillium_payments",
]

CA = "CA"
#: The kinds of payment (``ScheduledPayment.kind``).
CCB = "ccb"
ONTARIO_CHILD_BENEFIT = "ontario_child_benefit"
GST_CREDIT = "gst_credit"
TRILLIUM = "trillium"
_MONTHS = 12
#: The tax election of the one of a couple who is paid the child benefits.
CHILD_BENEFIT_RECIPIENT = "child_benefit_recipient"
#: The months of the GST/HST credit: January, April, July and October.
_QUARTERS = range(1, _MONTHS, 3)


@dataclass(frozen=True)
class HousingPaid:
    """What a household paid for its homes in a year, in CAD: rent and property tax."""

    rent: float = 0.0
    property_tax: float = 0.0


@dataclass(frozen=True)
class EarlierReturn:
    """What a benefit needs of a return from before the run, in CAD: the net income, and the year's rent and property tax."""

    net_income: float
    housing: HousingPaid = HousingPaid()


@dataclass(frozen=True)
class Family:
    """The family a benefit is for: one person or a couple, and their children (those to be born included)."""

    adults: tuple[Any, ...]
    children: tuple[Any, ...] = ()
    #: Whose benefits were paid before a death or a marriage, besides the adults.
    left: tuple[Any, ...] = field(default=())

    @property
    def single(self) -> bool:
        return len(self.adults) == 1

    def under(self, age: int, when: tuple[int, int]) -> list[int]:
        """The ages of the children born and under ``age`` at the start of the month ``when``."""
        ages = (age_at_start(child, when) for child in self.children)
        return [found for found in ages if 0 <= found < age]

    def born_by(self, when: tuple[int, int]) -> "Family":
        """This family with the children born before the month ``when`` only."""
        return replace(self, children=tuple(child for child in self.children if age_at_start(child, when) >= 0))


def family_of(person: Any, *, without: Any = None, children: "tuple[Any, ...]" = ()) -> Family:
    """``person``'s family now: their spouse and both's children, with ``children`` besides, and without one who dies."""
    spouse = person.spouse
    if spouse is None or spouse is without or spouse.is_deceased:
        adults = (person,)
    else:
        chosen = person.model.registries.keep_order  # a household spec's order, the marriage's
        adults = tuple(sorted((person, spouse), key=lambda one: (0 if chosen else one.name, one.unique_id)))
    own = children_of(adults)
    known = {id(child) for child in own}
    return Family(
        adults, (*own, *(child for child in children if id(child) not in known)), () if without is None else (without,)
    )


def child_benefits_payee(family: Family, base_year: int) -> Any:
    """Which of ``family``'s adults is paid the child benefits that the returns for ``base_year`` set (the module docstring)."""
    named = [one for one in family.adults if one.profile(CA).election(CHILD_BENEFIT_RECIPIENT, base_year)]
    mothers = [one for one in family.adults if one.gender is GenderAtBirth.FEMALE]
    return next((found[0] for found in (named, mothers) if len(found) == 1), family.adults[0])


# --------------------------------------------------------------------------------------------------
# The amounts
# --------------------------------------------------------------------------------------------------


def ccb_amount(younger: int, older: int, income: float, law: CABenefitsYear) -> float:
    """The Canada Child Benefit a year for ``younger`` children under the school age and ``older`` ones, at the family's
    ``income``."""
    if not younger + older:
        return 0.0
    row = [row for row in law.ccb_phase_out if row[0] <= younger + older][-1]
    _, first_rate, at_second, second_rate = row
    if income > law.ccb_second_threshold:
        reduction = at_second + pct(second_rate) * (income - law.ccb_second_threshold)
    else:
        reduction = pct(first_rate) * max(0.0, income - law.ccb_first_threshold)
    return max(0.0, younger * law.ccb_under_6_max + older * law.ccb_6_to_17_max - reduction)


def ontario_child_benefit(children: int, income: float, law: CAOntarioBenefitsYear) -> float:
    """The Ontario Child Benefit a year for ``children`` at the family's ``income``."""
    over = max(0.0, income - law.child_benefit_threshold)
    return max(0.0, children * law.child_benefit - pct(law.child_benefit_reduction_pct) * over)


def gst_credit_amount(single: bool, children: int, income: float, law: CABenefitsYear) -> float:
    """The GST/HST credit a year. A single parent's first child has the adult's amount, and the single supplement is whole
    with a child and phased in on income without one."""
    if not single:
        amount = 2 * law.gst_adult_amount + children * law.gst_child_amount
    elif children:
        amount = 2 * law.gst_adult_amount + (children - 1) * law.gst_child_amount + law.gst_single_supplement
    else:
        phased_in = pct(law.gst_single_supplement_rate_pct) * max(0.0, income - law.gst_single_supplement_threshold)
        amount = law.gst_adult_amount + min(law.gst_single_supplement, phased_in)
    return max(0.0, amount - pct(law.gst_phase_out_rate_pct) * max(0.0, income - law.gst_phase_out_threshold))


def trillium_amount(
    adults: int, children: int, senior: bool, income: float, paid: HousingPaid, law: CAOntarioBenefitsYear
) -> float:
    """The Ontario Trillium Benefit a year, before the rules on small amounts: the sales tax credit, and the energy and
    property tax credit on what the family ``paid`` for its homes."""
    sales = sales_tax_credit(adults, children, senior, income, law)
    return sales + property_credit(adults, children, senior, income, paid, law)


def sales_tax_credit(adults: int, children: int, senior: bool, income: float, law: CAOntarioBenefitsYear) -> float:
    """The Ontario sales tax credit a year, for each adult and child."""
    family = adults > 1 or children > 0
    threshold = law.sales_tax_credit_threshold
    if family:
        threshold = law.sales_tax_credit_senior_family_threshold if senior else law.sales_tax_credit_family_threshold
    over = max(0.0, income - threshold)
    return max(0.0, (adults + children) * law.sales_tax_credit - pct(law.sales_tax_credit_reduction_pct) * over)


def property_credit(
    adults: int, children: int, senior: bool, income: float, paid: HousingPaid, law: CAOntarioBenefitsYear
) -> float:
    """The Ontario energy and property tax credit a year, on what the family ``paid`` for its homes."""
    family = adults > 1 or children > 0
    cost = paid.property_tax + pct(law.rent_pct) * paid.rent
    maximum = law.senior_property_tax_max if senior else law.property_tax_max
    flat = law.senior_property_tax_flat if senior else law.property_tax_flat
    credit = min(cost, law.energy_amount) + min(cost, min(pct(law.property_tax_pct) * cost, maximum) + flat)
    if senior and family:
        threshold = law.property_credit_senior_family_threshold
    else:
        threshold = law.property_credit_family_threshold if senior or family else law.property_credit_threshold
    over = max(0.0, income - threshold)
    return max(0.0, credit - pct(law.property_credit_reduction_pct) * over)


# --------------------------------------------------------------------------------------------------
# The payments
# --------------------------------------------------------------------------------------------------


def ccb_payments(family: Family, base_year: int, first: "tuple[int, int] | None" = None) -> list[ScheduledPayment]:
    """The Canada Child Benefit and the Ontario Child Benefit that ``family``'s returns for ``base_year`` determine, from the
    month ``first`` (the whole benefit year by default)."""
    income = _income(family, base_year)
    if income is None or not family.children:
        return []
    law, ontario = _law(family, base_year)

    def canada(of: Family, when: tuple[int, int]) -> float:
        ages = of.under(law.ccb_end_age, when)
        younger = sum(age < law.ccb_school_age for age in ages)
        return ccb_amount(younger, len(ages) - younger, income, law) / _MONTHS

    def province(of: Family, when: tuple[int, int]) -> float:
        return ontario_child_benefit(len(of.under(ontario.child_benefit_end_age, when)), income, ontario) / _MONTHS

    def small(_: float, year: float) -> bool:
        return year < law.ccb_least_monthly * _MONTHS

    months = benefit_year_months(base_year)
    payee = child_benefits_payee(family, base_year)
    return [
        *_pay(CCB, canada, months, small, family, payee, base_year, first),
        *_pay(ONTARIO_CHILD_BENEFIT, province, months, lambda _, year: False, family, payee, base_year, first),
    ]


def gst_payments(family: Family, base_year: int, first: "tuple[int, int] | None" = None) -> list[ScheduledPayment]:
    """The GST/HST credit that ``family``'s returns for ``base_year`` determine, from the month ``first``."""
    income = _income(family, base_year)
    if income is None:
        return []
    law, _ = _law(family, base_year)

    months = [when for when in benefit_year_months(base_year) if when[1] in _QUARTERS]

    def quarterly(of: Family, when: tuple[int, int]) -> float:
        children = len(of.under(law.gst_adult_age, when))
        if of.single and not children and age_at_start(of.adults[0], when) < law.gst_adult_age:
            return 0.0
        return gst_credit_amount(of.single, children, income, law) / len(months)

    def small(payment: float, _: float) -> bool:
        return payment < law.gst_least_quarterly

    payee = family.adults[0]
    payments = _pay(GST_CREDIT, quarterly, months, small, family, payee, base_year, first)
    when = law.gst_top_up_month
    if when is not None and (first is None or (first <= when and not _settled(payee.model, when, first))):
        amount = pct(law.gst_top_up_pct) * len(months) * quarterly(family, _top_up_january(when))
        if amount > 0:
            payments.append(ScheduledPayment(GST_CREDIT, when, amount, payee.unique_id))
    return payments


def _top_up_january(when: tuple[int, int]) -> tuple[int, int]:
    """The month whose family the one-time payment of the month ``when`` is for."""
    return when[0], 1


def _settled(model: Any, when: tuple[int, int], first: tuple[int, int]) -> bool:
    """Whether the family that the one-time payment of ``when`` is for was settled in the run before the month ``first``."""
    return bool(model.simulated_years) and first > _top_up_january(when)


def trillium_payments(family: Family, base_year: int, first: "tuple[int, int] | None" = None) -> list[ScheduledPayment]:
    """The Ontario Trillium Benefit that ``family``'s returns for ``base_year`` determine, from the month ``first``."""
    income = _income(family, base_year)
    if income is None:
        return []
    _, law = _law(family, base_year)
    senior = any(one.age_in(base_year) >= law.senior_age for one in family.adults)
    paid = _housing(family, base_year)

    months = benefit_year_months(base_year)

    def entitled(of: Family, when: tuple[int, int]) -> float:
        adults, children = len(of.adults), len(of.under(law.child_age, when))
        year = 0.0
        if _has_credit(of, when, law.sales_tax_credit_adult_age):
            year += sales_tax_credit(adults, children, senior, income, law)
        if _has_credit(of, when, law.property_credit_adult_age):
            year += property_credit(adults, children, senior, income, paid, law)
        return year / _MONTHS

    total = sum(entitled(family, when) for when in months)
    if total <= law.least_payment:
        return []
    raised = max(1.0, law.smallest_payment / total)

    def monthly(of: Family, when: tuple[int, int]) -> float:
        return entitled(of, when) * raised

    def small(_: float, year: float) -> bool:
        return year <= law.single_payment_max

    return _pay(TRILLIUM, monthly, months, small, family, family.adults[0], base_year, first)


def _has_credit(family: Family, when: tuple[int, int], adult_age: int) -> bool:
    """Whether ``family`` has a credit of Ontario's for the month ``when``: a couple, a parent (of a child of any age) or somebody
    who has reached ``adult_age`` when the month begins."""
    parent = any(age_at_start(child, when) >= 0 for child in family.children)
    return not family.single or parent or age_at_start(family.adults[0], when) >= adult_age


def _pay(
    kind: str,
    amount: "Callable[[Family, tuple[int, int]], float]",
    months: "list[tuple[int, int]]",
    small: "Callable[[float, float], bool]",
    family: Family,
    payee: Any,
    base_year: int,
    first: "tuple[int, int] | None",
) -> list[ScheduledPayment]:
    """The payments of the benefit year ``months`` from the month ``first``, at ``amount`` for the family in each month.

    A benefit that is ``small`` (asked with the first payment and the year's total, for the children born by the first month
    with an amount) is one payment in that month. What a later birth adds is paid in its own months. When the first month is
    before the run, the one payment was made then. In the run, what an earlier one had for the months left comes off them."""
    key = (kind, base_year)
    record = family.adults[0].profile(CA).paid_at_once
    if first is None:  # the whole benefit year, before any of it
        for one in family.adults:
            one.profile(CA).paid_at_once.pop(key, None)
    had = record.get(key, [])
    running = bool(payee.model.simulated_years)
    left = {when: due for when in months if (first is None or when >= first) and (due := amount(family, when)) > 0}
    # Before the run, the family it starts with is taken to have been the same since July.
    since = left if running else [when for when in months if amount(family, when) > 0]
    if not left:
        return []
    begins = min(since)
    known = family.born_by(begins)
    at_once = {}
    if small(amount(known, begins), sum(amount(known, when) for when in months)):
        at_once = {when: due for when in months if when >= begins and (due := amount(known, when)) > 0}
    if first is not None and begins < first and at_once:
        record[key] = [at_once]
        left = {when: due - at_once.get(when, 0.0) for when, due in left.items()}
        at_once = {}
    due = sum(left.values())
    ahead = sum(paid for one in had for when, paid in one.items() if when in left)
    if ahead >= due:
        return []
    part = 1 - ahead / due
    if at_once:
        record.setdefault(key, []).append({when: paid * part for when, paid in at_once.items()})
        left = {when: due - at_once.get(when, 0.0) for when, due in left.items()}
        left[begins] += sum(at_once.values())
    return [ScheduledPayment(kind, when, due * part, payee.unique_id) for when, due in left.items() if due > 0]


# --------------------------------------------------------------------------------------------------
# What the payments are figured on
# --------------------------------------------------------------------------------------------------


def _law(family: Family, base_year: int) -> "tuple[CABenefitsYear, CAOntarioBenefitsYear]":
    model = family.adults[0].model
    config = model.country_config(CA)

    def growth(first: int, last: int) -> float:
        factor = 1.0
        for year in range(first, last + 1):
            factor *= 1 + pct(model.economy.inflation(year, currency="CAD"))
        return factor

    return tuple(config.benefits_for(base_year, section, growth) for section in ("benefits", "ontario_benefits"))


def _income(family: Family, year: int) -> float | None:
    """The family's adjusted net income for ``year``, or None when one of the two has no known return."""
    incomes = [one.profile(CA).net_income(year) for one in family.adults]
    return None if None in incomes else sum(incomes)


def _housing(family: Family, year: int) -> HousingPaid:
    """What the family paid for its homes in ``year`` (a couple's record is one that both hold)."""
    found = {id(paid): paid for one in family.adults if (paid := one.profile(CA).housing_paid(year)) is not None}
    return HousingPaid(sum(paid.rent for paid in found.values()), sum(paid.property_tax for paid in found.values()))


def housing_paid(members: "tuple[Any, ...]", year: int) -> HousingPaid:
    """The rent and the property tax ``members`` have paid in ``year``, in CAD, from the ledger."""
    model = members[0].model
    owners = {member.unique_id for member in members}
    totals = {"rent": 0.0, "property tax": 0.0}
    for entry in model.ledger.for_year(year):
        if entry.kind != FlowKind.HOUSING or entry.agent_id not in owners or not entry.sink:
            continue
        what = entry.sink.partition(":")[0]
        if what in totals:
            when = (entry.year, entry.month)
            totals[what] += model.fx.convert(entry.amount, entry.currency, "CAD", when=when)
    return HousingPaid(totals["rent"], totals["property tax"])


# --------------------------------------------------------------------------------------------------
# A family that changes
# --------------------------------------------------------------------------------------------------


def refigure(family: Family) -> None:
    """Replace what is left of ``family``'s scheduled benefits, from the next month (from the first one when the run has not
    started), with what its returns determine for the people it has now."""
    from .tax_system import CA_TAX_SYSTEM

    model = family.adults[0].model
    index = model.year * _MONTHS + model.month - 1 + (1 if model.simulated_years else 0)
    first = (index // _MONTHS, index % _MONTHS + 1)
    _drop(model, (*family.adults, *family.left), first, family.adults)
    _keep_what_was_paid_at_once(family, first)
    people = {one.unique_id: one for one in family.adults}
    for payment in _due(family, first):
        model.schedule_benefit(CA_TAX_SYSTEM, payment, people[payment.recipient])


def _keep_what_was_paid_at_once(family: Family, first: tuple[int, int]) -> None:
    """Put the small benefits that ``family``'s members had at once before the month ``first`` together, on the first adult's
    record, without those that were still to come: they are no longer in the schedule."""
    paid: dict[tuple[str, int], list] = {}
    for one in (*family.adults, *family.left):
        record = one.profile(CA).paid_at_once
        for key, payments in record.items():
            paid.setdefault(key, []).extend(payments)
        record.clear()
    if not family.adults[0].model.simulated_years:
        return  # nothing was paid in the run yet
    for key, payments in paid.items():
        if had := [months for months in payments if min(months) < first]:
            family.adults[0].profile(CA).paid_at_once[key] = had


def earlier_years(year: int, month: int) -> list[int]:
    """The tax years whose returns set the benefits of a run from ``month`` of ``year`` and are not whole in it: the two before,
    and the first year itself when the run starts after January. The payments of the older return end in June."""
    years = (year - 2, year - 1, *((year,) if month > 1 else ()))
    return [one for one in years if benefit_year_months(one)[-1] >= (year, month)]


def _due(family: Family, first: tuple[int, int]) -> Iterator[ScheduledPayment]:
    for base_year in (first[0] - 2, first[0] - 1):
        if benefit_year_months(base_year)[-1] >= first:
            for payments in (ccb_payments, gst_payments, trillium_payments):
                yield from payments(family, base_year, first)


def _drop(model: Any, people: "tuple[Any, ...]", first: tuple[int, int], keepers: "tuple[Any, ...]" = ()) -> None:
    """Take Canada's payments to ``people`` from the month ``first`` out of the schedule, but for a one-time payment settled
    before it: that stays theirs when they are one of the ``keepers``, and goes to the keeper they were married to when they
    are not."""
    mine = {id(one) for one in people}

    def kept(payment: ScheduledPayment, recipient: Any) -> Any:
        if payment.kind != GST_CREDIT or payment.when[1] in _QUARTERS or not _settled(model, payment.when, first):
            return None
        if any(one is recipient for one in keepers):
            return recipient
        return next((one for one in keepers if one is recipient.spouse), None)

    for when in [when for when in model.scheduled_benefits if when >= first]:
        stay = []
        for system, payment, recipient in model.scheduled_benefits[when]:
            if system.country == CA and id(recipient) in mine:
                recipient = kept(payment, recipient)
                if recipient is None:
                    continue
                payment = replace(payment, recipient=recipient.unique_id)
            stay.append((system, payment, recipient))
        if stay:
            model.scheduled_benefits[when] = stay
        else:
            del model.scheduled_benefits[when]


def pay_the_estate(person: Any) -> None:
    """Pay the estate of ``person``, who died and leaves no spouse, the benefits of the month that they or a spouse who died
    before them this month were to have: they were alive when the month began."""
    if person.spouse is not None and not person.spouse.is_deceased:
        return
    model = person.model
    when = (model.year, model.month)
    stay = []
    for system, payment, recipient in model.scheduled_benefits.pop(when, []):
        theirs = recipient is person or (recipient.is_deceased and recipient.spouse is person)
        if system.country != CA or not theirs:
            stay.append((system, payment, recipient))
        elif person.residence_at(*when).country == CA and payment.amount > 0:
            person.receive_for_estate(
                payment.amount,
                kind=FlowKind.BENEFIT,
                source=f"{CA}: {payment.kind}",
                cause=f"{CA} {payment.kind}",
                currency="CAD",
            )
    if stay:
        model.scheduled_benefits[when] = stay


def repay_what_was_ahead(person: Any) -> None:
    """Repay from the estate of ``person``, who died and leaves no spouse, what a small benefit paid at once had for the months
    after this one: questions 23 and 24 of the CRA's questions and answers on the Trillium Benefit ("they must return the
    payment"), Booklet RC4210, example 2 ("not eligible ... for periods after Pat's death"), and Booklet T4114, "If you were
    overpaid". What the money in the bank does not cover is written off."""
    from ...model import snap_money

    if person.spouse is not None and not person.spouse.is_deceased:
        return
    now = (person.model.year, person.model.month)
    for (kind, _), payments in person.profile(CA).paid_at_once.items():
        made = [months for months in payments if min(months) <= now]
        ahead = snap_money(sum(paid for months in made for when, paid in months.items() if when > now))
        if ahead > 0:
            person.deduct_from_bank_accounts(
                ahead,
                kind=FlowKind.BENEFIT_REPAID,
                sink=f"{CA}: {kind}",
                cause=f"{CA} {kind} paid ahead",
                currency="CAD",
            )


def after_death(person: Any, heir: Any) -> None:
    """Refigure the benefits at ``person``'s death, before anything has passed: for their spouse and the children, else for
    the ``heir`` who takes the children, else nobody's."""
    if person.spouse is None or person.spouse.is_deceased:
        person.profile(CA).paid_at_once.clear()  # the estate repaid it: it does not come off an heir's own benefit
    children = tuple(person.children)
    spouse = person.spouse if person.spouse is not None and not person.spouse.is_deceased else None
    keeper = spouse if spouse is not None else heir if children else None
    if keeper is not None and CA in keeper.profiles:
        refigure(family_of(keeper, without=person, children=children))
        return
    model = person.model
    index = model.year * _MONTHS + model.month
    _drop(model, (person,), (index // _MONTHS, index % _MONTHS + 1))
