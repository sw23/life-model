# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. standing Roth conversion and the one-off conversion it uses.

* :class:`RothConversionPolicy` (``person.roth_conversion_policy = RothConversionPolicy(fill_bracket_pct=12)``):
  every December before the year's taxes, convert traditional IRA money to a Roth IRA, either a fixed
  ``amount_annual`` or enough to fill the return's ordinary income to the top of the ``fill_bracket_pct`` bracket.
  The neutral policy runner carries it out (:meth:`RothConversionPolicy.on_year_end`).
* :func:`convert_to_roth` is the one-off conversion (IRC §408A(d)(3)) the policy and the spec's ``convert_to_roth``
  event use; :func:`bracket_top` and :func:`conversion_room` size a bracket-filling conversion.

``life_model.policies`` answers these names too (their legacy import path).
"""

from typing import TYPE_CHECKING

from ...currency import format_money
from ...ledger import FlowKind
from ...model import Event
from ...tax.income import preserved_income
from .income_rules import OTHER_UNTAXED_DISTRIBUTIONS, US_TAX_CURRENCY
from .ira_year import Form8606, IRADistribution, from_dollars, in_dollars
from .profile import us_profile

if TYPE_CHECKING:
    from ...people.person import Person

__all__ = ["RothConversionPolicy", "bracket_top", "conversion_room", "convert_to_roth", "us_return_of"]


class RothConversionPolicy:
    """Convert traditional IRA money to a Roth IRA every December before the year's taxes."""

    def __init__(
        self,
        *,
        fill_bracket_pct: float | None = None,
        amount_annual: float | None = None,
        source=None,
        target=None,
        until_age: int | None = None,
    ):
        """A standing Roth conversion.

        Args:
            fill_bracket_pct: Convert enough to fill the return's ordinary taxable income to the top of the
                bracket with this rate (12, 22, ...).
            amount_annual: Or convert this many dollars a year.
            source: The account converted from (a traditional IRA or a 401(k)'s pre-tax money, in plan);
                default every traditional IRA of the owner.
            target: The Roth IRA receiving it (default the owner's first, opened if needed).
            until_age: Stop once the owner reaches this age (by the end of the year); None: every year.
        """
        if (fill_bracket_pct is None) == (amount_annual is None):
            raise ValueError("give exactly one of fill_bracket_pct or amount_annual")
        self.fill_bracket_pct = fill_bracket_pct
        self.amount_annual = amount_annual
        self.source = source
        self.target = target
        self.until_age = until_age

    def __repr__(self) -> str:
        what = (
            f"fill_bracket_pct={self.fill_bracket_pct:g}"
            if self.fill_bracket_pct is not None
            else f"amount_annual={self.amount_annual:g}"
        )
        return f"RothConversionPolicy({what})"

    def on_year_end(self, person: "Person") -> None:
        """Carry the policy out for ``person`` at the year end (before the year's taxes): convert unless the person
        has reached ``until_age`` by the end of the year."""
        if self.until_age is not None and person.age_in(person.model.year) >= self.until_age:
            return
        convert_to_roth(
            person,
            self.amount_annual,
            fill_bracket_pct=self.fill_bracket_pct,
            source=self.source,
            target=self.target,
        )


def bracket_top(person: "Person", rate_pct: float) -> float:
    """The top of the ordinary bracket taxed at ``rate_pct`` for ``person``'s return this year (taxable
    income dollars)."""
    from .tax.federal import get_federal_tax_brackets

    for low, high, rate in get_federal_tax_brackets(us_return_of(person).filing_status, person.model.year_config):
        if abs(rate - rate_pct) < 1e-9:
            return float(high)
    raise ValueError(f"no {rate_pct:g}% bracket for this return")


def conversion_room(person: "Person", rate_pct: float, *, refresh_ledger: bool = False) -> float:
    """Taxable conversion income that brings the return's ordinary taxable income to the top of the
    ``rate_pct`` bracket (0 when it is already there). Uses the year's income booked so far.

    A pure read: the members' income ledgers are put back as they were. ``refresh_ledger=True`` (the conversion's
    own path, :func:`convert_to_roth`) leaves them as its last computation, without the prospective amount,
    recorded them."""
    from ...people.payment_unit import PaymentUnit

    if not refresh_ledger:
        unit = PaymentUnit.for_member(person)
        with preserved_income(unit.members):
            return _conversion_room(person, rate_pct)
    return _conversion_room(person, rate_pct)


def us_return_of(person: "Person"):
    """The U.S. return (``USFilingUnit``) that ``person`` is on this year. Somebody who settles the last return of a person who
    died has another one in their payment unit."""
    from ...people.payment_unit import PaymentUnit

    units = PaymentUnit.for_member(person).coordinator.filing_units("US")
    return next(unit.state for unit in units if person in unit.members)


def _conversion_room(person: "Person", rate_pct: float) -> float:
    filing_unit = us_return_of(person)
    top = bracket_top(person, rate_pct)

    def ordinary(extra: float) -> float:
        return filing_unit.get_income_taxes_due(extra).taxable_ordinary

    if ordinary(0.0) >= top:
        return 0.0
    low, high = 0.0, max(top, 1.0) * 2 + filing_unit.agi()
    for _ in range(60):
        mid = (low + high) / 2
        if ordinary(mid) > top:
            high = mid
        else:
            low = mid
        if high - low < 0.5:
            break
    # Re-post the taxable Social Security share for the year's income without the prospective amount.
    filing_unit.get_income_taxes_due()
    return low


def _has_ira_basis_or_limit(person: "Person") -> bool:
    """Whether what the return taxes of a conversion depends on more than its amount: the person's IRAs hold basis, or the
    year has contributions whose deduction the return can cut (:func:`~.tax.household.conversion_income`) or that December
    returns with their net income."""
    from .tax.household import ira_deduction_can_be_cut, will_return_contributions

    unit = us_return_of(person)
    if Form8606(person).basis > 0 or any(ira_deduction_can_be_cut(unit, member) for member in unit.members):
        return True
    return person.model.month == 12 and will_return_contributions(unit)


def _gross_to_fill(person: "Person", rate_pct: float, available: float) -> float:
    """The conversion, at most ``available`` dollars, that brings the return's ordinary taxable income at the year end to
    the top of the ``rate_pct`` bracket. What of it is not taxed and what it takes off the IRA deduction are figured as the
    return will."""
    from .tax.household import conversion_income

    unit = us_return_of(person)
    top = bracket_top(person, rate_pct)

    def ordinary(gross: float) -> float:
        return unit.get_income_taxes_due(conversion_income(unit, person, gross)).taxable_ordinary

    without = ordinary(0.0)
    if ordinary(available) <= max(top, without) + 0.005:
        low = available
    elif without >= top:
        low = 0.0
    else:
        low, high = 0.0, available
        while high - low >= 0.5:
            mid = (low + high) / 2
            if ordinary(mid) > top:
                high = mid
            else:
                low = mid
    # Re-post the taxable Social Security share for the year's income without the prospective amount.
    unit.get_income_taxes_due()
    return low


def convert_to_roth(
    person: "Person",
    amount: float | None = None,
    *,
    fill_bracket_pct: float | None = None,
    source=None,
    target=None,
) -> float:
    """Convert pre-tax money to Roth now (IRC §408A(d)(3)); returns the amount converted.

    From a traditional IRA (``source``, default all of the owner's) the year's required minimum distributions of all the
    owner's IRAs are taken first, what they still lack distributed now as the distribution itself (a required
    distribution cannot be converted: Treas. Reg. §1.408A-4 Q&A-6, §1.408-8(b)(3)); the conversion is of the rest. It is pro rata to Form 8606
    basis: the basis share is tax-free and the rest is ordinary income this year (no 10% additional tax);
    it lands in ``target`` (default the owner's first Roth IRA, opened if needed) as conversion basis. From a
    :class:`~life_model.countries.us.agents.job401k.Job401kAccount` it is an in-plan Roth rollover of pre-tax money,
    after the plan's own remaining required distribution of the year (IRC §402(c)(4)(B)).
    Give ``amount`` (dollars) or ``fill_bracket_pct`` (convert enough to fill the return's ordinary income to
    the top of that bracket, from the year's income so far: call it in December for the whole year).
    """
    from .agents.job401k import Job401kAccount
    from .agents.traditional_ira import ira_basis_ratio
    from .tax.household import settle_before_conversion

    if (amount is None) == (fill_bracket_pct is None):
        raise ValueError("give exactly one of amount or fill_bracket_pct")
    model = person.model
    fills_with_basis = False
    if isinstance(source, Job401kAccount):
        # The plan's required distribution of the year is not an eligible rollover distribution either (IRC
        # §402(c)(4)(B)), and the year's first distributions are its required one (Treas. Reg. §1.402(c)-2 Q&A-7):
        # what it still lacks goes first.
        source.minimum.pay_rest()
        taxable_fraction = 1.0
        available = source.pretax_balance
    else:
        fills_with_basis = fill_bracket_pct is not None and _has_ira_basis_or_limit(person)
        if fills_with_basis:
            settle_before_conversion(us_return_of(person))
        sources = [source] if source is not None else list(person.traditional_iras)
        for ira in person.traditional_iras:
            # The year's required distribution is not convertible, from any of the IRAs until their total is paid:
            # what it still lacks is distributed first.
            ira.minimum.pay_rest()
        sources = [ira for ira in sources if ira.balance > 0]
        available = sum(in_dollars(model, ira.balance, ira.currency) for ira in sources)
        taxable_fraction = 1.0 - ira_basis_ratio(person)
    if available <= 0:
        return 0.0
    if fills_with_basis:
        gross = _gross_to_fill(person, fill_bracket_pct, available)
    elif fill_bracket_pct is not None:
        room = conversion_room(person, fill_bracket_pct, refresh_ledger=True)
        gross = room / taxable_fraction if taxable_fraction > 0 else available
    else:
        gross = float(amount or 0.0)
    gross = min(gross, available)
    if gross < 0.005:
        return 0.0
    cause = f"{model.year} Roth conversion"
    if isinstance(source, Job401kAccount):
        # Pre-tax to Roth inside the same account: no ledger entry (no money moves between accounts).
        converted = source.convert_pretax_to_roth(gross)
    else:
        if target is None:
            target = person.roth_iras[0] if person.roth_iras else _open_roth_ira(person, sources[0])
        converted = _convert_iras(person, sources, target, gross, taxable_fraction, cause)
    us_profile(person).roth_conversions_ytd += converted
    money = format_money(converted, US_TAX_CURRENCY) if model.multi_currency else model.format_money(converted)
    model.event_log.add(Event(f"{person.name} converted {money} to Roth"))
    return converted


def _open_roth_ira(person: "Person", source):
    """A Roth IRA for a conversion from ``source``: in its country and currency, also when its owner lives in another."""
    from .agents.roth_ira import RothIRA

    if not person.model.multi_currency:
        return RothIRA(person)
    return RothIRA(person, jurisdiction=source.jurisdiction, currency=source.currency)


def _convert_iras(person: "Person", sources: list, target, gross: float, taxable_fraction: float, cause: str) -> float:
    """Move ``gross`` dollars from the traditional IRAs ``sources``, in order, to the Roth IRA ``target``, and book the
    income of each currency's part in that currency. Returns what was converted, in dollars."""
    model = person.model
    ledger = model.ledger
    converted = 0.0
    parts: dict[str, list] = {}  # by currency: what came out, what reached the Roth IRA (in its currency), the entries
    for ira in sources:
        if converted >= gross:
            break
        taken = ira.withdraw(from_dollars(model, gross - converted, ira.currency))
        if taken > 0:
            since = len(ledger.entries)
            received = ledger.post_transfer(taken, ira, target, FlowKind.TRANSFER, cause=cause, agent=person)
            part = parts.setdefault(ira.currency, [0.0, 0.0, set()])
            part[0] += taken
            part[1] += received
            part[2] |= {entry.seq for entry in ledger.entries[since:]}
        converted += in_dollars(model, taken, ira.currency)
    for currency, (taken, received, transfers) in parts.items():
        untaxed = taken * (1 - taxable_fraction)
        conversion = IRADistribution(
            person,
            taken,
            currency,
            source="roth_conversion",
            memo=OTHER_UNTAXED_DISTRIBUTIONS,
            transfers=transfers,
        )
        conversion.book(untaxed)
        conversion.lot = target.receive_conversion(received, received * (taken - untaxed) / taken)
    return converted
