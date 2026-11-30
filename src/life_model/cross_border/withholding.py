# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

""":class:`NonresidentWithholding`: a source country's tax on a non-resident's income.

A tax system configures one with its rates by income category (:func:`~.income.income_category`). The rate a
payment bears is capped by the treaty between the source country and the person's residence country that month
(:attr:`~life_model.countries.treaties.Treaty.articles`: nothing when only the residence country may tax the
category, else at most the article's cap).

**At payment.** The payers named in ``at_payment`` withhold when they pay: ``"account"`` (a withdrawal from a
registered account of the source country's kind, :meth:`~life_model.tax_system.TaxSystem.withdrawal_withholding`),
``"pension"`` (a :class:`~life_model.account.pension.Pension`) and ``"public_pension"`` (a
:class:`~life_model.insurance.public_pension.PublicPensionClaim`), both through
:meth:`~life_model.tax_system.TaxSystem.payment_withholding` (asked when the system's
:meth:`~life_model.tax_system.TaxSystem.withholds_at_payment` says so, in any model: a system may withhold from a
resident too). The payer posts the tax as a ``TAX`` ledger entry to
the source system's sink and the system records it toward the return.

**On the return.** :meth:`NonresidentWithholding.tax_on` figures the year's tax on the non-resident months'
income sourced in the country. The tax is final: it ends the system's interest in the income (the withheld amount is
credited, so nothing more is due). A non-final withholding (``final=False``), a prepayment credited on a return the
person files or elects, is refused.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any

from ..tax_system import NONRESIDENT, PayrollItem
from .income import SeenEntry

__all__ = ["PAYERS", "NonresidentTax", "NonresidentWithholding"]

#: The payers that can withhold at payment.
PAYERS = frozenset({"account", "pension", "public_pension"})


@dataclass(frozen=True)
class NonresidentTax:
    """The year's non-resident tax on a return, in the system's currency: the income and the tax by category, and
    the total (the income of each rate summed, then taxed)."""

    income: Mapping[str, float] = field(default_factory=dict)
    tax: Mapping[str, float] = field(default_factory=dict)
    total: float = 0.0

    @property
    def total_income(self) -> float:
        return sum(self.income.values())


@dataclass(frozen=True)
class NonresidentWithholding:
    """Country ``country``'s tax on non-residents (see the module docstring).

    * ``rates_pct``: income category -> rate, percent of the gross (a category not listed is not taxed);
    * ``final``: the tax ends the system's interest in the income; only ``True`` is modeled;
    * ``at_payment``: the payers (:data:`PAYERS`) that withhold when they pay;
    * ``kinds``: the account kinds a withdrawal is withheld from (None: every kind of the country);
    * ``sink`` / ``description``: the ledger sink the tax is paid to and the withholding's cause.
    """

    country: str
    rates_pct: Mapping[str, float]
    final: bool = True
    at_payment: frozenset[str] = frozenset({"account"})
    kinds: frozenset[str] | None = None
    sink: str | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        if self.final is not True:
            raise ValueError(
                "NonresidentWithholding.final: only a final tax is modeled (a withholding credited on a return the "
                f"person files or elects is not), got {self.final!r}"
            )
        object.__setattr__(self, "rates_pct", MappingProxyType(dict(self.rates_pct)))
        at_payment = frozenset(self.at_payment)
        unknown = sorted(at_payment - PAYERS)
        if unknown:
            raise ValueError(f"NonresidentWithholding.at_payment: unknown payers {unknown} (known: {sorted(PAYERS)})")
        object.__setattr__(self, "at_payment", at_payment)
        if self.kinds is not None:
            object.__setattr__(self, "kinds", frozenset(self.kinds))
        for category, rate in self.rates_pct.items():
            if not 0 <= rate <= 100:
                raise ValueError(f"NonresidentWithholding.rates_pct[{category!r}] must be 0-100, got {rate!r}")

    @property
    def paid_to(self) -> str:
        """The ledger sink the tax is paid to."""
        return self.sink if self.sink is not None else f"{self.country}: revenue"

    def rate_pct(self, category: str, residence_country: "str | None") -> float:
        """The rate on income of ``category`` paid to a resident of ``residence_country``: the system's rate, capped
        by their treaty's article for the category."""
        rate = self.rates_pct.get(category, 0.0)
        if not rate or residence_country is None:
            return rate
        from ..countries.treaties import treaty_for

        treaty = treaty_for(self.country, residence_country)
        article = treaty.article(category) if treaty is not None else None
        return rate if article is None else article.source_rate(rate)

    def applies_to(self, system: Any, person: Any, year: int, month: int) -> bool:
        """Whether ``system`` (this country's) connects to ``person`` as a non-resident in ``year``-``month``."""
        for segment in system.connections(person, year):
            if month in segment:
                return segment.kind is NONRESIDENT
        return False

    def withhold(self, system: Any, payer: str, person: Any, amount: float, category: str) -> "list[PayrollItem]":
        """The tax withheld from a payment of ``amount`` (gross, the payer's currency) of ``category`` by a payer of
        kind ``payer`` to ``person`` this month: one :class:`~life_model.tax_system.PayrollItem`, or none when the
        payer does not withhold at payment, the person is not a non-resident this month or the rate is 0."""
        if payer not in self.at_payment or amount <= 0:
            return []
        model = person.model
        year, month = model.year, model.month
        if not self.applies_to(system, person, year, month):
            return []
        rate = self.rate_pct(category, person.residence_at(year, month).country)
        if rate <= 0:
            return []
        return [
            PayrollItem(
                "nonresident_tax",
                amount * rate / 100,
                system=self.country,
                sink=self.paid_to,
                description=self.description or f"{self.country} non-resident tax withheld",
            )
        ]

    def withholds_kind(self, code: str) -> bool:
        """Whether a withdrawal from an account of kind ``code`` is withheld from."""
        return self.kinds is None or code in self.kinds

    def tax_on(self, seen: "Iterable[tuple[SeenEntry, float]]", person: Any, year: int) -> NonresidentTax:
        """The year's tax on the entries of the non-resident months sourced in the country, at each category's rate.
        ``seen`` pairs each :class:`~.income.SeenEntry` (from :func:`~.income.entries_seen`) with its amount in the
        system's currency."""
        income: dict[str, float] = {}
        by_category: dict[tuple[str, float], float] = {}
        by_rate: dict[float, float] = {}
        for item, amount in seen:
            if item.kind is not NONRESIDENT or item.entry.source_country != self.country:
                continue
            category = item.category
            if category not in self.rates_pct:
                continue
            rate = self.rate_pct(category, person.residence_at(year, item.month).country)
            income[category] = income.get(category, 0.0) + amount
            by_category[(category, rate)] = by_category.get((category, rate), 0.0) + amount
            by_rate[rate] = by_rate.get(rate, 0.0) + amount
        tax: dict[str, float] = {}
        for (category, rate), amount in by_category.items():
            tax[category] = tax.get(category, 0.0) + amount * rate / 100
        total = sum(amount * rate / 100 for rate, amount in by_rate.items())
        return NonresidentTax(MappingProxyType(income), MappingProxyType(tax), total)


def withhold_from_payment(payer: Any, person: Any, amount: float, category: str, country: str, currency: str) -> float:
    """Withhold country ``country``'s tax from a payment of ``amount`` (in ``currency``) that ``payer`` (a pension or a
    public pension claim) has just paid ``person`` (:meth:`~life_model.tax_system.TaxSystem.payment_withholding`):
    each item is paid from the person's banks to its sink as ``TAX``, and what was collected of it is recorded with
    the system, still in ``currency`` (the payer's; the system converts it). Returns what was withheld. The system is
    asked in any model, when it says it withholds from such a payment
    (:meth:`~life_model.tax_system.TaxSystem.withholds_at_payment`)."""
    if amount <= 0:
        return 0.0
    from ..countries import get_country
    from ..ledger import FlowKind

    system = get_country(country).tax_system
    if system is None or not system.withholds_at_payment(payer, person, category):
        return 0.0
    items = [item for item in system.payment_withholding(payer, person, amount, category) if item.employee > 0]
    if not items:
        return 0.0
    withheld = 0.0
    collected = []
    for item in items:
        unpaid = person.deduct_from_bank_accounts(
            item.employee, kind=FlowKind.TAX, sink=item.paid_to, cause=item.cause, currency=currency
        )
        paid = item.employee - unpaid
        if paid > 0:
            collected.append(item if unpaid <= 0 else replace(item, employee=paid))
            withheld += paid
    if collected:
        system.record_withholding(payer, tuple(collected))
    return withheld
