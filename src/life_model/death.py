# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The death and estate hooks: the neutral records and the fixed order they run in.

At a death with an inheritor, ``Person._transfer_estate`` runs, in this order:

1. **each tax system's death rules** (``Person._step_up_taxable_basis``): every system that taxes the decedent in the
   death month (:func:`death_tax_systems`: residence systems first, then citizenship-only ones) gets
   :meth:`~life_model.tax_system.TaxSystem.on_death` (a deemed disposition, the final return), then each asset's
   basis is set by :meth:`~life_model.tax_system.TaxSystem.basis_at_death` (the U.S. §1014 step-up).
   The estate is valued next (:class:`Estate`, with its parts by the country of each asset's situs), before anything
   passes, so what the rules made it repay (an overpaid benefit) is gone from it, or is a debt of it;
2. the transfers (designated accounts, inherited pre-tax accounts, the residual estate);
3. **estate taxes** (``Person._apply_estate_tax``): each system's
   :meth:`~life_model.tax_system.TaxSystem.estate_tax`, in the same order, then each system that taxes a
   non-resident's estate situated in its country (:func:`situs_estate_systems`), on the estate less the tax still owed on
   the income of the year by the death (``Person._tax_of_death_year``), the deemed dispositions of step 1 among it;
4. **probate per property country**: each country the estate holds assets in, in the order first found, charges
   :meth:`~life_model.property_rules.PropertyRules.probate` on its :class:`EstateInCountry`.

Each charge is a :class:`Charge` in its own currency, paid by the inheritor's payment unit (converted to its
currency) with any shortfall carried as debt.

At a death with no one to inherit, step 1's ``on_death`` runs, the estate is valued, and the accounts that name a
surviving beneficiary pass to them (their basis by step 1, the transfer by step 2), then
:meth:`~life_model.tax_system.TaxSystem.end_deferred` and the last return (``Person._settle_last_returns``). Before it is
dissolved, the estate itself pays step 4's probate, on the same :class:`Estate` (its ``inheritor`` is None), and then the
last return's tax (``Person._dissolve_estate``): probate is a cost of settling the estate, which comes ahead of its debts.
What the estate cannot pay is never paid. There is no estate tax.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any

__all__ = [
    "Charge",
    "Estate",
    "EstateInCountry",
    "PaidThrough",
    "PaidWhileOwned",
    "charge_cause",
    "death_tax_systems",
    "pay_charge",
    "probate_charges",
    "situs_estate_systems",
]

#: ``(year, month)``.
YearMonth = tuple[int, int]


@dataclass(frozen=True)
class Charge:
    """A tax or fee a hook levies: ``amount`` in ``currency``, paid to ``sink``. ``label`` names it in causes and
    events (``"estate tax"``)."""

    amount: float
    currency: str
    sink: str
    label: str


@dataclass(frozen=True)
class Estate:
    """A decedent's estate, valued before anything is transferred.

    * ``inheritor``: who the rest of the estate passes to, or None for nobody;
    * ``gross_value``: account balances, cash, home equity, tax refunds due, revocable trusts, and what annuities
      (``Annuity.value_after_owner_death``) and the decedent's own life insurance pay others after the death, each
      converted into ``currency`` at the death month's rate before it is summed. A pension's survivor benefit is left
      out;
    * ``taxable_base``: the gross estate less the share passing to a surviving spouse, the unpaid final expenses and
      the decedent's debts (the tax due on returns already filed, and on the year's income by the death, among them), in
      ``currency``: what an estate tax
      applies to (:meth:`taxable_base_in` gives it in a tax system's currency);
    * ``by_country``: the gross estate by the country of each asset's situs, in that country's currency, in the
      order first found. Cash held outside a bank, a tax refund due and life insurance paid to somebody have none;
    * ``currency``: the currency ``gross_value`` and ``taxable_base`` are in (the reporting currency; None: the
      currency of whoever reads them);
    * ``marital_share`` and ``deductions``: the parts of ``taxable_base``'s reduction, in ``currency``: the value
      passing to a surviving spouse, net of the debts it has to pay, and the unpaid final expenses and debts (a system
      that allows no marital deduction reads :meth:`base_without_marital_share_in`). A mortgage up to its home's value
      is in neither: ``gross_value`` has the home's equity;
    * ``insurance`` and ``insurance_to_spouse``: the life insurance in ``gross_value``, and its part in
      ``marital_share``, in ``currency`` (:meth:`without_insurance`).
    """

    decedent: Any
    inheritor: Any
    is_spouse: bool
    month: YearMonth
    gross_value: float
    taxable_base: float
    by_country: Mapping[str, float] = field(default_factory=dict)
    currency: str | None = None
    marital_share: float = 0.0
    deductions: float = 0.0
    insurance: float = 0.0
    insurance_to_spouse: float = 0.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "by_country", MappingProxyType(dict(self.by_country)))

    def without_insurance(self) -> "Estate":
        """The estate without the decedent's life insurance."""
        if not self.insurance:
            return self
        gross = self.gross_value - self.insurance
        marital = self.marital_share - self.insurance_to_spouse
        return replace(
            self,
            gross_value=gross,
            taxable_base=max(0.0, gross - marital - self.deductions),
            marital_share=marital,
            insurance=0.0,
            insurance_to_spouse=0.0,
        )

    def taxable_base_in(self, currency: str) -> float:
        """``taxable_base`` in ``currency``, at the death month's rate (the base itself when it is already in
        ``currency``, or has no currency)."""
        if self.currency is None or self.currency == currency:
            return self.taxable_base
        return self.decedent.model.fx.convert(self.taxable_base, self.currency, currency, when=self.month)

    def base_without_marital_share_in(self, currency: str) -> float:
        """The gross estate less only the final expenses and debts (no marital deduction), in ``currency``."""
        base = max(0.0, self.gross_value - self.deductions)
        if self.currency is None or self.currency == currency:
            return base
        return self.decedent.model.fx.convert(base, self.currency, currency, when=self.month)

    def in_country(self, country: str) -> "EstateInCountry":
        """The part of the estate in ``country``."""
        return EstateInCountry(self, country, self.by_country.get(country, 0.0))


@dataclass(frozen=True)
class EstateInCountry:
    """The part of ``estate`` whose assets are in ``country``: ``value`` in that country's currency."""

    estate: Estate
    country: str
    value: float


@dataclass(frozen=True)
class PaidThrough:
    """How far the year's payments on a home or a debt had come when it left ``owner``, at a death or a sale: the
    ``amount`` paid so far this year (a home's property tax, a debt's interest), over ``months`` monthly payments, and the
    mortgage ``insurance`` paid with them."""

    owner: Any
    amount: float
    months: int = 0
    insurance: float = 0.0


@dataclass
class PaidWhileOwned:
    """The homes and debts somebody no longer has, each as it stood when it left them (``Home.pass_on``,
    ``Debt.pass_on``), at a sale or at their death: what they had paid on them that year is a cost of their own return."""

    homes: list = field(default_factory=list)
    home_equity_lines: list = field(default_factory=list)
    student_loans: list = field(default_factory=list)


def death_tax_systems(person: Any, year: int, month: int) -> list:
    """The tax systems that tax ``person`` as a resident or a citizen in ``year``-``month``, in order: residence
    systems first, then citizenship-only systems (registry order within each). A system connected only as a source
    of income has no death rules for the person."""
    from .tax_coordinator import involved_tax_systems
    from .tax_system import CITIZEN_ABROAD, RESIDENT

    ranked = []
    for index, system in enumerate(involved_tax_systems(person.model)):
        kinds = {segment.kind for segment in system.connections(person, year) if month in segment}
        if RESIDENT in kinds:
            ranked.append((0, index, system))
        elif CITIZEN_ABROAD in kinds:
            ranked.append((1, index, system))
    ranked.sort(key=lambda item: item[:2])
    return [item[2] for item in ranked]


def situs_estate_systems(estate: Estate, systems: list) -> list:
    """The tax systems that tax ``estate`` as the country its property is in, after ``systems`` (the decedent's
    residence and citizenship systems): each registered system that declares ``taxes_nonresident_estates``, not among
    ``systems``, whose country holds part of the estate (``Estate.by_country``), in registry order. Its
    :meth:`~life_model.tax_system.TaxSystem.estate_tax` taxes that part."""
    from .tax_coordinator import registered_tax_systems

    return [
        system
        for system in registered_tax_systems()
        if getattr(system, "taxes_nonresident_estates", False)
        and system not in systems
        and estate.by_country.get(system.country, 0.0) > 0
    ]


def probate_charges(estate: Estate) -> Iterator[Charge]:
    """What each country the estate holds assets in charges for probate
    (:meth:`~life_model.property_rules.PropertyRules.probate`), in the order first found."""
    from .countries import get_country

    for country in estate.by_country:
        rules = get_country(country).property_rules
        charge = None if rules is None else rules.probate(estate.in_country(country))
        if charge is not None and charge.amount > 0:
            yield charge


def charge_cause(decedent: Any, charge: Charge) -> str:
    """The ledger cause of ``charge`` on ``decedent``'s estate, whoever pays it."""
    return f"{charge.label} on {decedent.name}'s estate"


def pay_charge(decedent: Any, payer: Any, charge: Charge) -> None:
    """``payer`` (the inheritor) pays ``charge`` on ``decedent``'s estate through their payment unit's bills (in its
    currency), carrying what cannot be paid as debt, and the event log records it."""
    from .ledger import FlowKind
    from .model import Event
    from .people.payment_unit import PaymentUnit

    model = decedent.model
    cause = charge_cause(decedent, charge)
    unit = PaymentUnit.for_member(payer)
    amount = charge.amount
    if charge.currency != unit.currency:
        amount = model.fx.convert(amount, charge.currency, unit.currency)
    unpaid = unit.pay_bills(amount, kind=FlowKind.TAX, sink=charge.sink, cause=cause)
    payer.add_debt(unpaid, kind=FlowKind.TAX, sink=charge.sink, cause=cause)
    label = charge.label[:1].upper() + charge.label[1:]
    model.event_log.add(Event(f"{label} of {model.format_money(amount)} paid on {decedent.name}'s estate"))
