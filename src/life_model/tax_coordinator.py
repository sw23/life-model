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
   order the members first became resident, then citizenship systems (any system connected to a member
   ``CITIZEN_ABROAD`` in some month, in a departure or arrival year too). A treaty's
   :attr:`~life_model.countries.treaties.Treaty.ordering` overrides the default for its pair;
3. builds each system's filing units from the members it connects to (:meth:`filing_units`);
4. computes the systems in that order, passing each filing unit the tax the other systems levied on its
   members' income sourced in their countries as :attr:`~life_model.tax_system.TaxInputs.foreign_tax`
   (:meth:`results`), at the year's average rate, by month (the share on the income booked in the months the system
   taxes the member's worldwide income): the earlier systems' non-resident tax, and the non-resident tax of a later system that
   taxes a member as a non-resident in part of the year (two residence systems in one year: each credits the
   other's source tax). A system that files the members on more than one return first runs its household pass
   (:meth:`~life_model.tax_system.TaxSystem.household_pass`), whose answer for each return is its
   :attr:`~life_model.tax_system.TaxInputs.household`.

**Citizens abroad.** A system connected to a member as ``CITIZEN_ABROAD`` runs after the residence systems and is
also passed their tax on the member's income by source (:attr:`~life_model.tax_system.TaxResult.taxed_by_source`)
as foreign tax. The residence system, computed first, is passed the treaty's caps on the citizenship country's tax on
its own source income (:attr:`~life_model.tax_system.TaxInputs.source_caps`; an article only the residence country
may tax caps it at 0), which it credits, with or without a re-sourcing rule; for a category no treaty caps it is
passed the citizenship system's tax on that income (computed first, with no foreign tax of its own) as foreign tax.
Under a treaty with a :class:`~life_model.countries.treaties.Resourcing` rule, the residence tax on income of a capped
category sourced in the citizenship country counts too, and that income is passed as
:attr:`~life_model.tax_system.TaxInputs.resourced` (foreign-source for the citizenship system's limit). Income of an
uncapped category is not re-sourced: the residence system has credited the citizenship country's whole tax on it.

It answers the payment unit's tax questions in the payment currency: :meth:`tax_with` (the year's tax with a
prospective draw or sale, which the waterfall sizes its taxable steps against) and :meth:`marginal_cost` (what
the draw or sale itself costs), and runs the year-end steps of every system (:meth:`prepare_year_end`,
:meth:`realize_gains`, :meth:`settle`). For a household taxed only by the U.S. there is exactly one system and
one filing unit, and every question is passed straight to it, so it computes the same floats in the same order.

A coordinator is rebuilt with its payment unit (every month); within a year it keeps its systems and filing
units. The months each member is connected to a system, and how (the segments), are the system's to read: a
system sees the entries its segments let it see (:func:`~life_model.cross_border.entries_seen`) and prorates a
part-year return by its own rule.
"""

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from .tax_system import (
    CITIZEN_ABROAD,
    NONRESIDENT,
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

__all__ = ["TaxCoordinator", "involved_tax_systems", "registered_tax_systems"]

#: A hypothetical addition: the member it belongs to and the income entry.
Hypothetical = tuple[Any, "IncomeEntry"]

_NO_INPUTS = TaxInputs()

# Where a system goes in the default order: source-only, then residence, then citizenship (a system with a
# citizen-abroad month).
_SOURCE_ONLY, _RESIDENCE, _CITIZENSHIP = 0, 1, 2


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
        """Each involved tax system's connections to the members this year (:func:`involved_tax_systems`), by country
        code in registry order (a member the system does not tax has none; a system that taxes no member is left
        out)."""
        year = self.year
        if self._connections is None:
            found: dict[str, tuple[TaxConnection, ...]] = {}
            for system in involved_tax_systems(self.unit.members[0].model):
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
            self._systems = self._ranked(year)
        return self._systems

    def _ranked(self, year: int, sourced: "frozenset[str]" = frozenset()) -> "list[TaxSystem]":
        """The connected systems in computing order; a source-only system takes part when the members have income
        sourced in its country, booked or (``sourced``) hypothetical."""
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
            if any(segment.kind is CITIZEN_ABROAD for segment in segments):
                # Its citizen-abroad months credit the residence systems of those months, so it runs after
                # them, in a departure or arrival year too.
                ranked.append((_CITIZENSHIP, 1, index, system))
            elif resident:
                ranked.append((_RESIDENCE, min(resident), index, system))
            elif self._has_income_sourced_in(code, year) or code in sourced:
                ranked.append((_SOURCE_ONLY, 1, index, system))
        ranked.sort(key=lambda item: item[:3])
        return _treaty_order([item[3] for item in ranked])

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

    def _systems_and_units(self, entries=()) -> "tuple[tuple[TaxSystem, tuple[FilingUnit, ...]], ...]":
        """The systems in computing order with their filing units; with hypothetical ``entries`` sourced in the
        country of a connected source-only system that has no such income booked, that system too (it taxes them)."""
        year = self.year
        if self._plan is None:
            self._plan = tuple((system, self.filing_units(system.country)) for system in self.systems())
        if not entries:
            return self._plan
        planned = {system.country for system, _ in self._plan}
        connected = self.connections()
        sourced = frozenset(
            entry.source_country
            for _, entry in entries
            if entry.source_country is not None
            and entry.source_country not in planned
            and entry.source_country in connected
        )
        if not sourced:
            return self._plan
        return tuple((system, self.filing_units(system.country)) for system in self._ranked(year, sourced))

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

    def tax_with(
        self,
        entries: "tuple[Hypothetical, ...] | list[Hypothetical]" = (),
        *,
        by_currency: "dict[str, float] | None" = None,
    ) -> float:
        """The year's tax across every system taxing the members, in the payment currency, with the hypothetical
        additions ``entries`` (``(member, IncomeEntry)`` pairs: a prospective draw or sale) on top of the
        income recorded so far. The waterfall sizes its taxable steps against it. Nothing is recorded.

        Each system answers with :meth:`~life_model.tax_system.TaxSystem.preview`; a system that is not the
        last is computed in full, so its foreign tax reaches the systems after it. One system with one filing
        unit (every U.S. household) is asked directly, so the float is exactly that system's. Each system sees the
        additions as it books them (a prospective withdrawal of a kind it taxes by its own treatment:
        :func:`~life_model.cross_border.accounts.prospective_entries_for`), and a source-only system joins the
        question when an addition is sourced in its country.

        ``by_currency``, when given, gets the tax due in each currency (each system's in its own).
        """
        plan = self._systems_and_units(entries)
        year = self._year
        if len(plan) == 1 and len(plan[0][1]) == 1:
            system, (unit,) = plan[0]
            entries = _as_booked(system, entries)
            inputs = TaxInputs(hypothetical=tuple(entries)) if entries else _NO_INPUTS
            amount = system.preview(unit, year, inputs)
            if by_currency is not None:
                by_currency[system.currency] = amount
            return self._in_payment_currency(amount, system.currency)
        total = 0.0
        foreign = _Passed()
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
                if by_currency is not None:
                    by_currency[system.currency] = by_currency.get(system.currency, 0.0) + amount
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

    def expected_unpaid_tax(self, *, refresh_ledger: bool = False) -> float:
        """The tax the year's income so far owes beyond what has been withheld or paid toward it, across every
        system, in the payment currency (the hold-back of optional payments funded from the bank).

        A pure read: the members' income ledgers are put back as they were (:func:`~life_model.tax.income.
        preserved_income`), so asking between months changes nothing later. ``refresh_ledger=True`` leaves them as
        the projection's last computation, on the year's income so far, recorded them (the U.S. return's taxable
        share of public pension benefits, which the year-end adjustments read before anything recomputes it): the
        engine's own callers ask that way, and their outputs depend on it."""
        if not refresh_ledger:
            from .tax.income import preserved_income

            with preserved_income(self.unit.members):
                return self._expected_unpaid_tax()
        return self._expected_unpaid_tax()

    def _expected_unpaid_tax(self) -> float:
        year = self.year
        total = None
        for system, units in self._systems_and_units():
            if len(units) > 1:
                owed = [
                    system.expected_unpaid(u, year, i) for u, i in self._system_inputs(system, units, (), _Passed())
                ]
            else:
                owed = [system.expected_unpaid(unit, year) for unit in units]
            for amount in owed:
                amount = self._in_payment_currency(amount, system.currency)
                total = amount if total is None else total + amount
        return 0.0 if total is None else total

    def results(self) -> list[TaxResult]:
        """Every system's :class:`~life_model.tax_system.TaxResult` for each of its filing units this year, in
        order, from the income recorded so far (each system computed in full: heavy). A pure read: the members'
        income ledgers are put back as they were."""
        from .tax.income import preserved_income

        with preserved_income(self.unit.members):
            return self._results()

    def _results(self) -> list[TaxResult]:
        year = self.year
        results = []
        foreign = _Passed()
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
        """Each system's netting of the year's realized gains and losses (after the waterfall's last step)."""
        year = self.year
        for system, units in self._systems_and_units():
            for unit in units:
                system.realize_gains(unit, year)

    def settle(self, *, paid_as_you_go: bool) -> list[YearEndSettlement]:
        """Each system's year-end settlement of each of its filing units, in order: the returns are recorded and
        the payment unit pays the lines (:meth:`~life_model.people.payment_unit.PaymentUnit.settle_year`)."""
        year = self.year
        settlements = []
        foreign = _Passed()
        plan = self._systems_and_units()
        for index, (system, units) in enumerate(plan):
            settled = []
            for unit, inputs in self._system_inputs(system, units, (), foreign):
                # A system that keeps its own records (the U.S.) returns no result, and a later system still needs
                # what it passes on. It is figured before the settlement, from the ledger the settlement uses: the
                # settlement records the year's carryovers (the minimum tax credit, the foreign tax credit's), which
                # a return figured after it would read as this year's.
                before = system.compute(unit, year, inputs) if index < len(plan) - 1 else None
                settlement = system.settle(unit, year, inputs, paid_as_you_go=paid_as_you_go)
                if settlement.result is None and before is not None:
                    _collect_foreign_tax(foreign, system.country, before, unit)
                if settlement.system is None:
                    settlement.system = system.country
                if settlement.result is not None:
                    # Every system's return is kept by (system, year, unit); the U.S. records its own.
                    unit.members[0].model.tax_returns.record(
                        system.country, unit.members[0].unique_id, settlement.result, members=unit.members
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
        (:meth:`~life_model.tax_system.TaxSystem.household_benefits`, with the payment unit as the family), each
        paid in its month to its recipient: a member, or the spouse of one, who may pay separately."""
        if not self.unit.living_members:
            return  # a last return: nobody is left to be paid
        household_benefits = getattr(system, "household_benefits", None)
        if household_benefits is not None:
            payments = household_benefits(tuple(units), year, self.unit)
        else:
            benefits = getattr(system, "benefits", None)
            if benefits is None:
                return
            payments = [payment for unit in units for payment in benefits(unit, year)]
        if not payments:
            return
        model = self.unit.members[0].model
        spouses = [member.spouse for member in self.unit.members if member.spouse is not None]
        by_id = {one.unique_id: one for one in (*spouses, *self.unit.members)}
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
        later = citizenship = None
        if getattr(system, "credits_foreign_tax", True):
            later = self._later_source_tax(system, entries)
            citizenship = self._citizenship_source_tax(system, entries)
        plan = self._systems_and_units(entries)
        seen = _as_booked(system, entries)
        pairs = [(unit, self._inputs(unit, seen, foreign, system, later, citizenship, plan)) for unit in units]
        if len(pairs) < 2:
            return pairs
        household_pass = getattr(system, "household_pass", None)
        if household_pass is None:
            return pairs
        asked = tuple(inputs for _, inputs in pairs)
        cache = self.__dict__.setdefault("_household_passes", {})
        key = (system.country, self._state_token()) if not entries else None
        cached = cache.get(key) if key is not None else None
        if cached is not None and cached[0] == asked:
            passed = cached[1]
        else:
            passed = household_pass(tuple(units), self._year, asked)
            if key is not None:
                cache.clear()
                cache[key] = (asked, passed)
        if passed is None:
            return pairs
        return [
            (unit, replace(inputs, household=answer) if answer else inputs)
            for (unit, inputs), answer in zip(pairs, passed, strict=True)
        ]

    def _kinds(self, country: str, member: Any) -> "set[Any]":
        """The connection kinds system ``country`` has to ``member`` this year."""
        for link in self.connections().get(country, ()):
            if link.person is member:
                return {segment.kind for segment in link.segments}
        return set()

    def _worldwide_months(self, country: str, member: Any) -> "frozenset[int]":
        """The months system ``country`` taxes ``member``'s worldwide income this year (``RESIDENT`` or
        ``CITIZEN_ABROAD``)."""
        for link in self.connections().get(country, ()):
            if link.person is member:
                return frozenset(
                    month
                    for segment in link.segments
                    if segment.kind is RESIDENT or segment.kind is CITIZEN_ABROAD
                    for month in range(segment.start_month, segment.end_month + 1)
                )
        return frozenset()

    def _month_share(self, system, member: Any, country: str, category: str, entries) -> float:
        """The share of the source tax ``country`` levied on ``member``'s income of ``category`` that belongs to the
        months ``system`` taxes the member's worldwide income: of that income (sourced in ``country``, of the income
        category, or of any category for a credit category) booked in the months ``country`` taxes the member as a
        non-resident, the share booked in those months too (``entries``' additions in the current month). 1.0 when the
        system taxes every month, or there is no such income."""
        months = self._worldwide_months(system.country, member)
        if len(months) == 12:
            return 1.0
        sourced = frozenset(
            month
            for link in self.connections().get(country, ())
            if link.person is member
            for segment in link.segments
            if segment.kind is NONRESIDENT
            for month in range(segment.start_month, segment.end_month + 1)
        )
        if sourced <= months:
            return 1.0
        from .countries import get_country
        from .countries.treaties import INCOME_CATEGORIES
        from .cross_border import income_category

        model = member.model
        currency = get_country(country).currency.code
        by_category = category in INCOME_CATEGORIES
        current = model.month
        whole = part = 0.0
        added = (entry for owner, entry in entries if owner is member)
        for entry in (*member.income.entries, *added):
            if entry.source_country != country or (by_category and income_category(entry) != category):
                continue
            month = entry.month if entry.month is not None else current
            if month not in sourced:
                continue
            field = "gross" if entry.gross else "amount"
            amount = abs(entry.amount_in(currency, model.fx, field=field))
            whole += amount
            if month in months:
                part += amount
        return part / whole if whole > 0 else 1.0

    def _later_source_tax(self, system, entries) -> "_Passed | None":
        """The non-resident tax of the systems computed after ``system`` that tax a member as a non-resident: a
        source system that runs later (its country is also a residence of the year) still reaches ``system``'s
        credit. Each is computed with no foreign tax of its own (its non-resident tax does not depend on it)."""
        plan = self._systems_and_units(entries)
        if len(plan) < 2:
            return None
        index = next(i for i, (s, _) in enumerate(plan) if s is system)
        found = None
        for other, units in plan[index + 1 :]:
            members = [m for unit in units for m in unit.members]
            if not any(NONRESIDENT in self._kinds(other.country, m) for m in members):
                continue
            if not self._has_income_sourced_in(other.country, self._year) and not any(
                entry.source_country == other.country for _, entry in entries
            ):
                continue
            found = found if found is not None else _Passed()
            seen = _as_booked(other, entries)
            for unit in units:
                hypothetical = _on_return(unit, seen)
                inputs = TaxInputs(hypothetical=hypothetical) if hypothetical else _NO_INPUTS
                _collect_foreign_tax(found, other.country, other.compute(unit, self._year, inputs), unit, relief=False)
        return found

    def _citizenship_source_tax(self, system, entries) -> "_Passed | None":
        """For a residence system: the tax of each citizenship system computed after it (one taxing a member abroad)
        on the member's income sourced in the citizenship country, by category, for the categories no treaty caps
        (those are :meth:`_source_caps`): the citizenship country is the source country there, so the residence
        system credits it. Each is computed with no foreign tax of its own, and reports it as
        :attr:`~life_model.tax_system.TaxResult.taxed_by_source`."""
        plan = self._systems_and_units(entries)
        if len(plan) < 2:
            return None
        index = next(i for i, (s, _) in enumerate(plan) if s is system)
        found = None
        for other, units in plan[index + 1 :]:
            members = [m for unit in units for m in unit.members]
            if not any(
                CITIZEN_ABROAD in self._kinds(other.country, m) and RESIDENT in self._kinds(system.country, m)
                for m in members
            ):
                continue
            capped = self._capped_categories(system.country, other.country)
            seen = _as_booked(other, entries)
            for unit in units:
                hypothetical = _on_return(unit, seen)
                inputs = TaxInputs(hypothetical=hypothetical) if hypothetical else _NO_INPUTS
                result = other.compute(unit, self._year, inputs)
                own = {
                    (category, source): pair
                    for (category, source), pair in result.taxed_by_source.items()
                    if source == other.country and category not in capped
                }
                if not own:
                    continue
                found = found if found is not None else _Passed()
                _collect_foreign_tax(found, other.country, replace(result, taxed_by_source=own), unit)
        return found

    def _inputs(self, unit: FilingUnit, entries, foreign, system, later=None, citizenship=None, plan=None) -> TaxInputs:
        """``unit``'s inputs in ``system``'s currency: the hypothetical entries of its members; the foreign tax other
        systems levied on its members' income sourced in their countries (each return's tax, by the members' shares
        when it filed others too, and by the share of the income in the months ``system`` taxes the member's worldwide
        income); for a citizenship system (a member abroad), the earlier residence systems' tax on its members'
        income, with the income a treaty re-sources; for a residence system, the treaty caps of a citizenship system
        computed later, and that system's tax on its own source income where no treaty caps it."""
        currency = system.currency
        hypothetical = _on_return(unit, entries)
        caps = self._source_caps(system, unit, plan)
        if not foreign and later is None and citizenship is None and not caps:
            return TaxInputs(hypothetical=hypothetical) if hypothetical else _NO_INPUTS
        fx = self.unit.members[0].model.fx
        members = {member.unique_id: member for member in unit.members}
        converted: dict[tuple[str, str], float] = {}
        resourced: dict[str, float] = {}
        resourced_from: dict[tuple[str, str], tuple[float, float]] = {}

        def mine_of(amount, source, shares, country=None, category=None):
            """The unit's members' part of ``amount`` (in ``source``) in ``system``'s currency, at the year's average
            rate (a year's tax and the income it is on accrue over the year): divided by the mean of the year's
            monthly rates of ``system``'s currency in ``source``, as yearly average rates are published; with
            ``country``, only the part of its months (:meth:`_month_share`)."""
            total = None
            for uid, fraction in shares.items():
                member = members.get(uid)
                if member is None or fraction <= 0:
                    continue
                share = fraction
                if country is not None:
                    months = self._month_share(system, member, country, category, entries)
                    share = fraction if months == 1.0 else fraction * months
                total = share if total is None else total + share
            if total is None or total <= 0:
                return None
            amount = amount if total == 1.0 else amount * total
            return amount if source == currency else amount / fx.annual_average(currency, source, self._year)

        for passed in (foreign, later):
            if passed is None:
                continue
            for key, source, amount, shares in passed.paid_out:
                amount = mine_of(amount, source, shares, *key)
                if amount is not None:
                    converted[key] = converted.get(key, 0.0) + amount
        if citizenship is not None:
            for country, category, _source_country, source, _income, tax, shares in citizenship.relief:
                amount = mine_of(tax, source, shares)
                if amount is not None and amount > 0:
                    converted[(country, category)] = converted.get((country, category), 0.0) + amount
        credits = getattr(system, "credits_foreign_tax", True)
        if (
            credits
            and foreign
            and foreign.relief
            and any(CITIZEN_ABROAD in self._kinds(system.country, m) for m in unit.members)
        ):
            from .countries.treaties import treaty_for

            for country, category, source_country, source, income, tax, shares in foreign.relief:
                moved = None
                if source_country == system.country:
                    # Only income whose source tax the residence system credits up to a treaty cap is re-sourced:
                    # the residence system credits the whole of an uncapped category's tax, so crediting its tax
                    # back would have each system credit the other's tax on the same income.
                    treaty = treaty_for(country, system.country)
                    rule = treaty.resourcing if treaty is not None else None
                    if (
                        rule is None
                        or not rule.covers(category)
                        or category not in self._capped_categories(country, system.country)
                        or tax <= 0
                    ):
                        continue
                    moved = mine_of(income, source, shares)
                    if moved is not None:
                        resourced[category] = resourced.get(category, 0.0) + moved
                amount = mine_of(tax, source, shares)
                if amount is not None and amount > 0:
                    converted[(country, category)] = converted.get((country, category), 0.0) + amount
                    if moved is not None:
                        before, paid = resourced_from.get((country, category), (0.0, 0.0))
                        resourced_from[(country, category)] = (before + moved, paid + amount)
        if not converted and not caps:
            return TaxInputs(hypothetical=hypothetical) if hypothetical else _NO_INPUTS
        return TaxInputs(
            hypothetical=hypothetical,
            foreign_tax=converted,
            resourced=resourced,
            source_caps=caps,
            resourced_from=resourced_from,
        )

    @staticmethod
    def _capped_categories(residence: str, citizenship: str) -> "frozenset[str]":
        """The income categories whose source tax the treaty between the two countries caps (an article only the
        residence country may tax caps it at nothing)."""
        return frozenset(_treaty_caps(residence, citizenship))

    def _source_caps(self, system, unit: FilingUnit, plan=None) -> "dict[tuple[str, str], float]":
        """For a residence system: the treaty caps on the tax of each citizenship system computed after it that taxes
        ``unit``'s members abroad, ``{(country, category): percent}``."""
        plan = self._systems_and_units() if plan is None else plan
        if len(plan) < 2 or not any(RESIDENT in self._kinds(system.country, m) for m in unit.members):
            return {}
        caps: dict[tuple[str, str], float] = {}
        index = next(i for i, (s, _) in enumerate(plan) if s is system)
        for other, _units in plan[index + 1 :]:
            if not any(CITIZEN_ABROAD in self._kinds(other.country, m) for m in unit.members):
                continue
            for category, cap in _treaty_caps(system.country, other.country).items():
                caps[(other.country, category)] = cap
        return caps


class _Passed:
    """What the systems computed so far pass to the next: their non-resident tax (``paid_out``: ``((country,
    category), currency, amount, shares)``) and their residence tax by source (``relief``: ``(country, category,
    source country, currency, income, tax, shares)``), each with the members' shares of the return."""

    def __init__(self) -> None:
        self.paid_out: list = []
        self.relief: list = []

    def __bool__(self) -> bool:
        return bool(self.paid_out or self.relief)


def _as_booked(system, entries):
    """The hypothetical ``entries`` as ``system`` books them
    (:func:`~life_model.cross_border.accounts.prospective_entries_for`)."""
    if not entries:
        return entries
    from .cross_border.accounts import prospective_entries_for

    return prospective_entries_for(system, entries)


def _on_return(unit: FilingUnit, entries) -> tuple:
    """The hypothetical ``entries`` that are on ``unit``'s return
    (:func:`~life_model.cross_border.accounts.prospective_entries_of`)."""
    if not entries:
        return ()
    from .cross_border.accounts import prospective_entries_of

    return prospective_entries_of(unit.members, entries)


def registered_tax_systems() -> "list[TaxSystem]":
    """Every registered country's tax system, in registry order (the systems a person may hold a balance in, whether or
    not the model involves the country: :func:`involved_tax_systems`)."""
    from .countries import known_countries

    return [country.tax_system for country in known_countries() if country.tax_system is not None]


def involved_tax_systems(model: Any) -> "list[TaxSystem]":
    """The tax systems of the countries ``model`` involves (``model.countries``: residences, citizenships and agents'
    jurisdictions), in registry order: the only systems asked who they tax. A person is tied to a country only
    through these, so a registered country the model never involves taxes no one in it."""
    from .countries import known_countries

    involved = model.countries
    return [
        country.tax_system
        for country in known_countries()
        if country.tax_system is not None and country.code in involved
    ]


def _collect_foreign_tax(foreign: _Passed, country: str, result: TaxResult, unit: FilingUnit, *, relief=True) -> None:
    """Add what ``result`` (``country``'s return for ``unit``) passes on to ``foreign``: the tax it levied on income
    sourced there (``foreign_tax_paid_out``) and, unless ``relief`` is False, its tax on a resident's income by
    source (``taxed_by_source``), each with the members' shares of the return (``result.by_member``, else equal
    shares)."""
    if not result.foreign_tax_paid_out and not (relief and result.taxed_by_source):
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
        foreign.paid_out.append(((country, category), result.currency, amount, shares))
    if relief:
        for (category, source), (income, tax) in result.taxed_by_source.items():
            foreign.relief.append((country, category, source, result.currency, income, tax, shares))


def _treaty_caps(residence: str, citizenship: str) -> "dict[str, float]":
    """The treaty between the two countries' cap on the citizenship country's tax on income sourced there, by income
    category, in percent: an article's ``source_cap_pct``, or 0 for an article only the residence country may tax.
    A category with no article, or an article without a cap, is not capped."""
    from .countries.treaties import RESIDENCE, treaty_for

    treaty = treaty_for(residence, citizenship)
    if treaty is None:
        return {}
    caps = {}
    for category, article in (treaty.articles or {}).items():
        if article.taxed_by == RESIDENCE:
            caps[category] = 0.0
        elif article.source_cap_pct is not None:
            caps[category] = article.source_cap_pct
    return caps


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
