# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The tax coordinator: who taxes a payment unit's members this year, and in which order.

A :class:`TaxCoordinator` belongs to one :class:`~life_model.people.payment_unit.PaymentUnit`. For the model's
current year it:

1. collects :meth:`~life_model.tax_system.TaxSystem.connections` from every registered country's tax system
   for every member, and drops a system with no connection, or with only non-resident months and no income
   sourced in its country;
2. orders the systems: source-only systems first (non-resident withholding), then residence systems in the
   order the members first became resident, then citizenship-only systems. A treaty's
   :attr:`~life_model.countries.treaties.Treaty.ordering` overrides the default for its pair;
3. builds each system's filing units from the members it connects to (:meth:`filing_units`);
4. computes the systems in that order, passing each filing unit the tax the earlier systems levied on its
   members' income sourced in their countries as :attr:`~life_model.tax_system.TaxInputs.foreign_tax`
   (:meth:`results`). A system that files the members on more than one return first runs its household pass
   (:meth:`~life_model.tax_system.TaxSystem.household_pass`), whose answer for each return is its
   :attr:`~life_model.tax_system.TaxInputs.household`.

It answers the payment unit's tax questions in the payment currency: :meth:`tax_with` (the year's tax with a
prospective draw or sale, which the waterfall sizes its taxable steps against) and :meth:`marginal_cost` (what
the draw or sale itself costs), and runs the year-end steps of every system (:meth:`prepare_year_end`,
:meth:`realize_gains`, :meth:`settle`). For a household taxed only by the U.S. there is exactly one system and
one filing unit, and every question is passed straight to it, so it computes the same floats in the same order.

A coordinator is rebuilt with its payment unit (every month); within a year it keeps its systems and filing
units. The months a member is connected to a system do not change what a system computes: part-year residence
is not modeled.
"""

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from .tax_system import (
    CITIZEN_ABROAD,
    RESIDENT,
    FilingUnit,
    TaxConnection,
    TaxInputs,
    TaxResult,
    YearEndSettlement,
)

if TYPE_CHECKING:
    from .people.payment_unit import PaymentUnit
    from .tax.income import IncomeEntry
    from .tax_system import RegionPack, TaxSystem

__all__ = ["TaxCoordinator", "registered_tax_systems"]

#: A hypothetical addition: the member it belongs to and the income entry.
Hypothetical = tuple[Any, "IncomeEntry"]

_NO_INPUTS = TaxInputs()

# Where a system goes in the default order: source-only, then residence, then citizenship-only.
_SOURCE_ONLY, _RESIDENCE, _CITIZENSHIP_ONLY = 0, 1, 2


class TaxCoordinator:
    """The tax systems that tax ``unit``'s members this year, in order, and their combined answers."""

    def __init__(self, unit: "PaymentUnit"):
        self.unit = unit
        self._year: int | None = None
        self._reset()

    def _reset(self) -> None:
        self._connections: dict[str, tuple[TaxConnection, ...]] | None = None
        self._systems: list[TaxSystem] | None = None
        self._filing_units: dict[str, tuple[FilingUnit, ...]] = {}
        self._plan: tuple[tuple[TaxSystem, tuple[FilingUnit, ...]], ...] | None = None
        self._base: tuple[tuple, float] | None = None

    @property
    def year(self) -> int:
        """The model's current year: the tax year every answer is for."""
        year = self.unit.members[0].model.year
        if year != self._year:
            self._year = year
            self._reset()
        return year

    # ----------------------------------------------------------------------------------------------
    # Who taxes the members
    # ----------------------------------------------------------------------------------------------

    def connections(self) -> dict[str, tuple[TaxConnection, ...]]:
        """Each tax system's connections to the members this year, by country code in registry order (a member
        the system does not tax has none; a system that taxes no member is left out)."""
        year = self.year
        if self._connections is None:
            from .countries import known_countries

            found: dict[str, tuple[TaxConnection, ...]] = {}
            for country in known_countries():
                system = country.tax_system
                if system is None:
                    continue
                links = []
                for member in self.unit.members:
                    segments = tuple(system.connections(member, year))
                    if segments:
                        links.append(TaxConnection(system.country, member, year, segments))
                if links:
                    found[system.country] = tuple(links)
            self._connections = found
        return self._connections

    def systems(self) -> "list[TaxSystem]":
        """The tax systems that tax the members this year, in the order they are computed."""
        year = self.year
        if self._systems is None:
            from .countries import get_country

            ranked = []
            for index, (code, links) in enumerate(self.connections().items()):
                system = get_country(code).tax_system
                if system.calendar.tax_year_end_month != 12:
                    raise NotImplementedError(
                        f"{code}'s tax year ends in month {system.calendar.tax_year_end_month}: only calendar-year "
                        "tax systems are supported"
                    )
                segments = [segment for link in links for segment in link.segments]
                resident = [segment.start_month for segment in segments if segment.kind is RESIDENT]
                if resident:
                    ranked.append((_RESIDENCE, min(resident), index, system))
                elif any(segment.kind is CITIZEN_ABROAD for segment in segments):
                    ranked.append((_CITIZENSHIP_ONLY, 1, index, system))
                elif self._has_income_sourced_in(code, year):
                    ranked.append((_SOURCE_ONLY, 1, index, system))
            ranked.sort(key=lambda item: item[:3])
            self._systems = _treaty_order([item[3] for item in ranked])
        return self._systems

    def _has_income_sourced_in(self, country: str, year: int) -> bool:
        return any(entry.source_country == country for member in self.unit.members for entry in member.income.entries)

    def filing_units(self, country: str) -> tuple[FilingUnit, ...]:
        """System ``country``'s filing units for the members it taxes this year (every member when it taxes none
        of them: the system was asked for directly, as ``TaxUnit``'s U.S. delegators do)."""
        year = self.year
        units = self._filing_units.get(country)
        if units is None:
            from .countries import get_country

            system = get_country(country).tax_system
            if system is None:
                raise ValueError(f"{country} has no tax system")
            linked = {id(link.person) for link in self.connections().get(country, ())}
            people = [member for member in self.unit.members if id(member) in linked] or list(self.unit.members)
            units = self._filing_units[country] = tuple(system.filing_units(people, year, self.unit.household))
        return units

    def filing_unit(self, country: str) -> FilingUnit:
        """System ``country``'s one filing unit holding every member (a U.S. household's payment unit files one
        U.S. return). A ValueError when the system files the members on more than one return."""
        units = self.filing_units(country)
        if len(units) != 1 or len(units[0].members) != len(self.unit.members):
            raise ValueError(f"{country} files this payment unit's members on {len(units)} returns, not one")
        return units[0]

    def _systems_and_units(self) -> "tuple[tuple[TaxSystem, tuple[FilingUnit, ...]], ...]":
        self.year  # noqa: B018 - resets the plan in a new year
        if self._plan is None:
            self._plan = tuple((system, self.filing_units(system.country)) for system in self.systems())
        return self._plan

    def region_packs(self) -> "dict[str, list[RegionPack]]":
        """The regional taxes that apply this year, by system in computing order: each system's answer for each of
        its filing units (:meth:`~life_model.tax_system.TaxSystem.region_packs`; a U.S. return's states). The
        neutral layer asks only which apply; computing them is the system's."""
        year = self.year
        return {
            system.country: [pack for unit in units for pack in system.region_packs(unit, year)]
            for system, units in self._systems_and_units()
        }

    # ----------------------------------------------------------------------------------------------
    # The waterfall's questions
    # ----------------------------------------------------------------------------------------------

    def tax_with(self, entries: "tuple[Hypothetical, ...] | list[Hypothetical]" = ()) -> float:
        """The year's tax across every system taxing the members, in the payment currency, with the hypothetical
        additions ``entries`` (``(member, IncomeEntry)`` pairs: a prospective draw or sale) on top of the
        income recorded so far. The waterfall sizes its taxable steps against it. Nothing is recorded.

        Each system answers with :meth:`~life_model.tax_system.TaxSystem.preview`; a system that is not the
        last is computed in full, so its foreign tax reaches the systems after it. One system with one filing
        unit (every U.S. household) is asked directly, so the float is exactly that system's.
        """
        plan = self._systems_and_units()
        year = self._year
        if len(plan) == 1 and len(plan[0][1]) == 1:
            system, (unit,) = plan[0]
            inputs = TaxInputs(hypothetical=tuple(entries)) if entries else _NO_INPUTS
            return self._in_payment_currency(system.preview(unit, year, inputs), system.currency)
        total = 0.0
        foreign: list = []
        for index, (system, units) in enumerate(plan):
            last = index == len(plan) - 1
            computed = []
            for unit, inputs in self._system_inputs(system, units, entries, foreign):
                if last:
                    amount = system.preview(unit, year, inputs)
                else:
                    result = system.compute(unit, year, inputs)
                    computed.append((unit, result))
                    amount = result.total
                total += self._in_payment_currency(amount, system.currency)
            for unit, result in computed:
                _collect_foreign_tax(foreign, system.country, result, unit)
        return total

    def single_return(self) -> bool:
        """Whether one system taxes the members, on one return (every U.S. household): :meth:`tax_with` then asks it
        directly, and a hypothetical entry may name any member."""
        plan = self._systems_and_units()
        return len(plan) == 1 and len(plan[0][1]) == 1

    def marginal_cost(self, member: Any, entries: "list[IncomeEntry] | tuple[IncomeEntry, ...]") -> float:
        """What adding ``entries`` (``member``'s prospective income: a draw from one source, a sale) costs in tax
        and penalties across every system taxing the unit, in the payment currency: ``tax_with(entries) −
        tax_with()``.

        The tax without them is cached for the month and dropped by any ledger post or new income entry on the
        unit's members. The waterfall's draw sizing reads :meth:`tax_with` itself, because ``bills + tax_with −
        bank`` keeps the floats it always had, where ``bills + base + marginal − bank`` would not.
        """
        pairs = tuple((member, entry) for entry in entries)
        token = self._state_token()
        if self._base is None or self._base[0] != token:
            self._base = (token, self.tax_with())
        base = self._base[1]
        return self.tax_with(pairs) - base

    def _state_token(self) -> tuple:
        """What the cached tax without additions depends on: the month, the model ledger's length and each member's
        income-ledger version (bumped by every entry, penalty and adjustment, not by a tax computation)."""
        model = self.unit.members[0].model
        versions = tuple(getattr(member.income, "version", None) for member in self.unit.members)
        return (self.year, model.month, len(model.ledger.entries), versions)

    def expected_unpaid_tax(self) -> float:
        """The tax the year's income so far owes beyond what has been withheld or paid toward it, across every
        system, in the payment currency (the hold-back of optional payments funded from the bank)."""
        year = self.year
        total = None
        for system, units in self._systems_and_units():
            for unit in units:
                amount = self._in_payment_currency(system.expected_unpaid(unit, year), system.currency)
                total = amount if total is None else total + amount
        return 0.0 if total is None else total

    def results(self) -> list[TaxResult]:
        """Every system's :class:`~life_model.tax_system.TaxResult` for each of its filing units this year, in
        order, from the income recorded so far (each system computed in full: heavy)."""
        year = self.year
        results = []
        foreign: list = []
        for system, units in self._systems_and_units():
            computed = []
            for unit, inputs in self._system_inputs(system, units, (), foreign):
                computed.append((unit, system.compute(unit, year, inputs)))
            for unit, result in computed:
                _collect_foreign_tax(foreign, system.country, result, unit)
            results.extend(result for _, result in computed)
        return results

    # ----------------------------------------------------------------------------------------------
    # Year-end settlement
    # ----------------------------------------------------------------------------------------------

    def prepare_year_end(self) -> None:
        """Each system's settlement-time adjustments, once, before anything is sized against the year's tax."""
        year = self.year
        for system, units in self._systems_and_units():
            for unit in units:
                system.prepare_year_end(unit, year)

    def realize_gains(self) -> None:
        """Each system's netting of the year's realized gains and losses (after the waterfall's sale step)."""
        year = self.year
        for system, units in self._systems_and_units():
            for unit in units:
                system.realize_gains(unit, year)

    def settle(self, *, paid_as_you_go: bool) -> list[YearEndSettlement]:
        """Each system's year-end settlement of each of its filing units, in order: the returns are recorded and
        the payment unit pays the lines (:meth:`~life_model.people.payment_unit.PaymentUnit.settle_year`)."""
        year = self.year
        settlements = []
        foreign: list = []
        for system, units in self._systems_and_units():
            settled = []
            for unit, inputs in self._system_inputs(system, units, (), foreign):
                settlement = system.settle(unit, year, inputs, paid_as_you_go=paid_as_you_go)
                if settlement.system is None:
                    settlement.system = system.country
                if settlement.result is not None:
                    # Every system's return is kept by (system, year, unit); the U.S. records its own.
                    unit.members[0].model.tax_returns.record(
                        system.country, unit.members[0].unique_id, settlement.result
                    )
                settled.append((unit, settlement))
            for unit, settlement in settled:
                if settlement.result is not None:
                    _collect_foreign_tax(foreign, system.country, settlement.result, unit)
            settlements.extend(settlement for _, settlement in settled)
            self._schedule_benefits(system, units, year)
        return settlements

    def _schedule_benefits(self, system, units, year: int) -> None:
        """Schedule the benefits ``system`` pays the members through its returns for ``year``
        (:meth:`~life_model.tax_system.TaxSystem.benefits`), each paid in its month to its recipient."""
        benefits = getattr(system, "benefits", None)
        if benefits is None:
            return
        payments = [payment for unit in units for payment in benefits(unit, year)]
        if not payments:
            return
        model = self.unit.members[0].model
        by_id = {member.unique_id: member for member in self.unit.members}
        for payment in payments:
            recipient = by_id.get(payment.recipient, self.unit.members[0]) if payment.recipient is not None else None
            model.schedule_benefit(system, payment, recipient or self.unit.members[0])

    def pays_during_year(self) -> bool:
        """Whether any system taxing the members is paid as it goes this year (withholding or instalments): the
        unit's December settlement then accrues every system's balance to its settlement month."""
        year = self.year
        return any(system.pays_during_year(unit, year) for system, units in self._systems_and_units() for unit in units)

    def in_payment_currency(self, amount: float, currency: str) -> float:
        """``amount`` in ``currency`` converted to the payment unit's currency at this month's rate."""
        return self._in_payment_currency(amount, currency)

    # ----------------------------------------------------------------------------------------------
    # Helpers
    # ----------------------------------------------------------------------------------------------

    def _in_payment_currency(self, amount: float, currency: str) -> float:
        target = self.unit.currency
        if currency == target:
            return amount
        return self.unit.members[0].model.fx.convert(amount, currency, target)

    def _system_inputs(self, system, units, entries, foreign) -> "list[tuple[FilingUnit, TaxInputs]]":
        """Each of ``system``'s filing units with its inputs; with more than one unit, after the system's household
        pass, whose answer for each unit is that unit's ``TaxInputs.household``."""
        pairs = [(unit, self._inputs(unit, entries, foreign, system.currency)) for unit in units]
        if len(pairs) < 2:
            return pairs
        household_pass = getattr(system, "household_pass", None)
        if household_pass is None:
            return pairs
        passed = household_pass(tuple(units), self._year, tuple(inputs for _, inputs in pairs))
        if passed is None:
            return pairs
        return [
            (unit, replace(inputs, household=answer) if answer else inputs)
            for (unit, inputs), answer in zip(pairs, passed, strict=True)
        ]

    def _inputs(self, unit: FilingUnit, entries, foreign, currency: str) -> TaxInputs:
        """``unit``'s inputs: the hypothetical entries of its members and the foreign tax earlier systems levied on
        its members (each earlier return's tax, by the members' shares when it filed others too), in ``currency``."""
        hypothetical = tuple((member, entry) for member, entry in entries if any(member is m for m in unit.members))
        if not foreign:
            return TaxInputs(hypothetical=hypothetical) if hypothetical else _NO_INPUTS
        fx = self.unit.members[0].model.fx
        mine = {member.unique_id for member in unit.members}
        converted: dict[tuple[str, str], float] = {}
        for key, source, amount, shares in foreign:
            share = sum(fraction for uid, fraction in shares.items() if uid in mine)
            if share <= 0:
                continue
            amount = amount if share == 1.0 else amount * share
            amount = amount if source == currency else fx.convert(amount, source, currency)
            converted[key] = converted.get(key, 0.0) + amount
        if not converted:
            return TaxInputs(hypothetical=hypothetical) if hypothetical else _NO_INPUTS
        return TaxInputs(hypothetical=hypothetical, foreign_tax=converted)


def registered_tax_systems() -> "list[TaxSystem]":
    """Every registered country's tax system, in registry order (the systems a person may hold a balance in or
    pay instalments to, whether or not one taxes them this year)."""
    from .countries import known_countries

    return [country.tax_system for country in known_countries() if country.tax_system is not None]


def _collect_foreign_tax(foreign: list, country: str, result: TaxResult, unit: FilingUnit) -> None:
    """Add the tax ``result`` (``country``'s return for ``unit``) levied on income sourced there to ``foreign``, as
    ``((country, category), currency, amount, {member id: share})``: each member's share of the return
    (``result.by_member``, else equal shares)."""
    if not result.foreign_tax_paid_out:
        return
    ids = [member.unique_id for member in unit.members]
    by_member = {uid: result.by_member.get(uid, 0.0) for uid in ids}
    whole = sum(by_member.values())
    if len(ids) == 1:
        shares = {ids[0]: 1.0}
    elif whole > 0:
        shares = {uid: part / whole for uid, part in by_member.items()}
    else:
        shares = dict.fromkeys(ids, 1.0 / len(ids))
    for (category, _source), amount in result.foreign_tax_paid_out.items():
        foreign.append(((country, category), result.currency, amount, shares))


def _treaty_order(systems: list) -> list:
    """``systems`` with each treaty's :attr:`~life_model.countries.treaties.Treaty.ordering` applied to its pair."""
    if len(systems) < 2:
        return systems
    from .countries.treaties import treaty_for

    order = list(systems)
    for _ in range(len(order) * len(order)):
        changed = False
        for i in range(len(order)):
            for j in range(i + 1, len(order)):
                treaty = treaty_for(order[i].country, order[j].country)
                if treaty is not None and treaty.ordering is not None and treaty.ordering[0] == order[j].country:
                    order[i], order[j] = order[j], order[i]
                    changed = True
        if not changed:
            break
    return order
