# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A dependent other than a child: a qualifying relative (IRC §152(d)) such as a parent."""

import html
from typing import TYPE_CHECKING

from ..countries import get_country
from ..model import LifeModelAgent, snap_money
from ..people.country_profile import accepts_aliases

if TYPE_CHECKING:
    from ..people.person import Person

#: Relationships a qualifying relative may have to the taxpayer (IRC §152(d)(2)); ``member_of_household``
#: is any other person who lives with the taxpayer all year.
RELATIONSHIPS = ("parent", "grandparent", "sibling", "adult_child", "other_relative", "member_of_household")


class Dependent(LifeModelAgent):
    """A qualifying relative the person supports (IRC §152(d)): e.g. a parent.

    Tax effects for the U.S. (each year the dependent qualifies: gross income below the year's §152(d)(1)(B)
    exemption amount, ``tax_years.<year>.qualifying_relative_income_limit``, the U.S. system's
    ``dependent_income_limit``):

    * the credit for other dependents ($500, IRC §24(h)(4)) on the supporter's return;
    * head of household for an unmarried supporter (IRC §2(b)): a parent qualifies without living with the
      supporter (the supporter pays more than half the cost of the parent's home), any other relative only
      when ``lives_with`` the supporter (``qualifies_for_head_of_household``, a U.S. alias entry);
    * a state dependent exemption or credit where the state has one.

    ``support_annual`` (in the supporter's currency, start-year terms, grown by inflation) is charged a
    twelfth a month to the supporter's spending, like a child's cost. Support itself is not deductible; medical
    costs paid for a dependent are not modeled separately.
    """

    STATS_OWNED = frozenset({"stat_dependent_costs"})
    #: Each month's cost is converted as it is charged: a move changes the currency it is charged in.
    STATS_IN_REPORTING_CURRENCY = True

    def __init__(
        self,
        person: "Person",
        name: str,
        *,
        relationship: str = "parent",
        birth_year: int | None = None,
        gross_income_annual: float = 0.0,
        support_annual: float = 0.0,
        lives_with: bool = False,
    ):
        """Dependent

        Args:
            person: The person who supports (and claims) the dependent.
            name: The dependent's name.
            relationship: One of :data:`RELATIONSHIPS` (default ``"parent"``).
            birth_year: The dependent's birth year (informational).
            gross_income_annual: The dependent's own gross income a year (Social Security benefits do not
                count), in the supporter's currency (start-year terms); at or above the year's limit the
                dependent does not qualify.
            support_annual: What the supporter spends on the dependent a year (in the supporter's currency,
                start-year terms, grown by inflation), paid a twelfth a month.
            lives_with: Whether the dependent lives with the supporter (needed for head of household unless
                the dependent is a parent).
        """
        if relationship not in RELATIONSHIPS:
            raise ValueError(f"Unknown relationship {relationship!r}; expected one of {RELATIONSHIPS}")
        if gross_income_annual < 0 or support_annual < 0:
            raise ValueError("Dependent amounts must be non-negative")
        super().__init__(person.model)
        self.person = person
        self.name = name
        self.relationship = relationship
        self.birth_year = birth_year
        self.gross_income_annual = gross_income_annual
        self.support_annual = support_annual
        self.lives_with = lives_with
        self.stat_dependent_costs = 0.0
        self.model.registries.qualifying_relatives.register(person, self)

    def gross_income(self, year: int) -> float:
        """The dependent's gross income in ``year`` (nominal: the start-year amount grown by inflation)."""
        return self.gross_income_annual * self.model.economy.cumulative_inflation(year)

    def qualifies(self, year: int, country: str | None = None) -> bool:
        """Whether the dependent is a qualifying relative in ``year`` for the tax system of ``country``: gross income
        below the system's limit (:meth:`~life_model.tax_system.TaxSystem.dependent_income_limit`; the U.S.: the
        §152(d)(1)(B) exemption amount). A system without a limit, or a country without a tax system, has no income
        test. ``country`` None asks every system taxing the supporter that year
        (:func:`~life_model.account.classes.taxing_systems`): the dependent qualifies when each finds the income under
        its limit. The income, in the supporter's currency, is compared in the system's at the year's average rate."""
        if country is None:
            from ..account.classes import taxing_systems

            systems = taxing_systems(self.person, year)
        else:
            system = get_country(country).tax_system
            systems = [] if system is None else [system]
        for system in systems:
            limit = system.dependent_income_limit(self, year)
            if limit is not None and self._income_in(system.currency, year) >= limit:
                return False
        return True

    def _income_in(self, currency: str, year: int) -> float:
        """:meth:`gross_income` in ``currency``, at ``year``'s average rate from the supporter's currency."""
        income = self.gross_income(year)
        own = self.person.currency
        if currency == own:
            return income
        return income * self.model.fx.annual_average(own, currency, year)

    def pre_step(self):
        """Charge this month's support to the supporter's spending."""
        if self.person.is_deceased or self.support_annual <= 0:
            return
        cost = self.support_annual * self.model.economy.cumulative_inflation(self.model.year) / 12
        self.person.spending.add_expense(cost, category="dependents")
        cost = self.person.in_reporting(cost, self.person.spending.currency)
        self.stat_dependent_costs = snap_money(self.stat_dependent_costs + cost)

    def _repr_html_(self):
        return f"<ul><li>Name: {html.escape(self.name)}</li><li>Relationship: {self.relationship}</li></ul>"


accepts_aliases(Dependent)
