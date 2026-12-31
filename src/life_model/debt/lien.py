# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The claim on a home that secures a debt: the lien part of a :class:`~life_model.debt.base.Debt`.

A :class:`HomeLien` names the home, tracks the balance it secured through the year, and is paid off from the price when
the home is sold. What the borrowed money bought decides whether its interest counts as interest on home debt:

* :class:`PurchaseLien`: a mortgage. It bought the home; a refinance's cash-out may not have.
* :class:`EquityLien`: a home equity line. The part drawn for improvements.
* :class:`HomeLien` itself does not track it (:attr:`HomeLien.tracks_use`): a bridge.
"""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, ClassVar, NamedTuple

from ..countries import get_country
from ..ledger import FlowKind

if TYPE_CHECKING:
    from datetime import date
    from typing import Self

    from ..housing.home import Home

__all__ = ["EquityLien", "HomeLien", "MonthStart", "PurchaseLien"]


class MonthStart(NamedTuple):
    """What a home secured at the start of a month, before its payment: the ``balance``, and the part of it that bought,
    built or improved the home (``home_debt``). ``kept`` is what a tax system could keep under an earlier limit then."""

    month: int
    balance: float
    home_debt: float
    kept: "KeptBalance | None" = None


class KeptBalance(NamedTuple):
    """What the grandfathered part of a loan is figured from (:meth:`PurchaseLien.grandfathered_cap_for`)."""

    #: The balance a system that grandfathers the loan keeps: the principal at origination or the carried
    #: ``grandfathered_debt``, at most the acquisition debt last refinanced. None: no balance.
    balance: float | None = None
    #: The month the debt was incurred. None with a balance: a carried one, which every system with a grandfather month
    #: keeps.
    since: tuple[int, int] | None = None
    #: The balances set for a country directly, by its code.
    by_country: Mapping[str, float] = {}


def same_amounts(one: Mapping[int, float], other: Mapping[int, float]) -> bool:
    """Whether two records by month have the same amounts."""
    return one.keys() == other.keys() and all(abs(amount - other[month]) <= 1e-6 for month, amount in one.items())


class HomeLien:
    """A home that secures a debt (see the module docstring)."""

    #: Whether the lien knows how much of the debt bought, built or improved the home. A tax system can only count the
    #: interest of one that does as home mortgage interest.
    tracks_use: ClassVar[bool] = False

    #: What a tax system can keep under an earlier limit now.
    _kept: KeptBalance | None = None

    #: The debt secured (any :class:`~life_model.debt.base.Debt`).
    debt: Any

    def __init__(self, home: "Home | None" = None):
        """HomeLien

        Args:
            home: The home (None until the home adopts its mortgage).
        """
        self.home = home
        #: Each month so far this year in which something was owed.
        self.month_starts: list[MonthStart] = []

    def attach(self, debt: Any) -> "Self":
        """Make this the lien securing ``debt`` (a lien belongs to one debt)."""
        self.debt = debt
        return self

    def start_year(self) -> None:
        """A new year begins."""
        self.month_starts = []

    def start_month(self) -> None:
        """Note the balance before the month's payment."""
        if self.debt.principal > 0:
            self.month_starts.append(MonthStart(self.debt.model.month, self.debt.principal, self.home_debt, self._kept))

    def so_far(self) -> "dict[str, dict[int, float]]":
        """The balances of the year's months so far (:attr:`month_starts`), and the part of each that bought, built or
        improved the home where today's does not tell it (:meth:`home_debt_of`): ``{"balances": {month: amount},
        "home_debt": {...}}``."""
        balances = {start.month: start.balance for start in self.month_starts}
        home_debt = {start.month: start.home_debt for start in self.month_starts}
        if same_amounts(home_debt, {month: self.home_debt_of(balance) for month, balance in balances.items()}):
            home_debt = {}  # as today's is
        return {name: months for name, months in (("balances", balances), ("home_debt", home_debt)) if months}

    def resume(self, balances: Mapping[int, float], home_debt: "Mapping[int, float] | None" = None) -> None:
        """Take over the year from :meth:`so_far`'s figures."""
        known = home_debt or {}
        self.month_starts = [
            MonthStart(month, balance, known.get(month, self.home_debt_of(balance)), self._kept)
            for month, balance in sorted(balances.items())
        ]

    def home_debt_of(self, balance: float) -> float:
        """The part of an earlier ``balance`` that bought, built or improved the home, as far as today's tells it."""
        return (
            min(balance, self.home_debt) if self.debt.principal <= 0 else balance * self.home_debt / self.debt.principal
        )

    @property
    def home_debt(self) -> float:
        """The part of today's balance that bought, built or improved the home."""
        return 0.0

    @property
    def average_balance_this_year(self) -> float:
        """The year's average balance (of the month-start balances so far; today's before the first): the average-balance
        method of the U.S. debt limit's worksheet (IRS Pub. 936)."""
        starts = self.month_starts
        return sum(start.balance for start in starts) / len(starts) if starts else self.debt.principal

    @property
    def average_home_debt_this_year(self) -> float:
        """The part of :attr:`average_balance_this_year` that bought, built or improved the home, by what each month's
        balance was borrowed for: a later draw, refinance or payoff does not change the months before it."""
        starts = self.month_starts
        return sum(start.home_debt for start in starts) / len(starts) if starts else self.home_debt

    def acquisition_split(self, country: str | None = None) -> tuple[float, float]:
        """``(acquisition, grandfathered)`` average balances this year, in the debt's currency: the part of the average
        that bought, built or improved the home, and the part of that ``country``'s tax system grandfathers."""
        return 0.0, 0.0

    def principal_repaid(self, before: float) -> None:
        """A payment changed the balance from ``before``."""

    def pay_off(self, label: str, *, when: "date") -> float:
        """Repay the whole debt out of the home's sale price on ``when`` (``label`` is the payment's cause). Returns the
        amount."""
        debt = self.debt
        debt.bring_current(when)
        payoff = debt.principal
        if payoff > 0:
            debt.model.ledger.post_transfer(payoff, self.home, debt, FlowKind.HOUSING, cause=label, agent=debt.person)
        debt.close(payoff)
        return payoff


class EquityLien(HomeLien):
    """The lien of a home equity line: the part of the balance spent on the home is tracked draw by draw, and payments
    reduce it and the rest in proportion. No system grandfathers a line (assumed taken out after 2017)."""

    tracks_use = True

    def __init__(self, home: "Home", improvement_balance: float = 0.0):
        """EquityLien

        Args:
            home: The home securing the line.
            improvement_balance: The part of the balance that paid for improvements to it.
        """
        super().__init__(home)
        self.improvement_balance = float(improvement_balance)

    @property
    def home_debt(self) -> float:
        return min(self.improvement_balance, self.debt.principal)

    def acquisition_split(self, country: str | None = None) -> tuple[float, float]:
        return self.average_home_debt_this_year, 0.0

    def principal_repaid(self, before: float) -> None:
        after = self.debt.principal
        if before > 0 and after < before:
            self.improvement_balance *= after / before


class PurchaseLien(HomeLien):
    """The lien of a mortgage: its balance bought the home, less any cash-out spent on something else, and a tax system can
    keep a loan taken out by its grandfather month under an earlier limit."""

    tracks_use = True

    def __init__(self, *, acquisition_debt: float | None = None, grandfathered_debt: float | None = None):
        """PurchaseLien

        Args:
            acquisition_debt: The part of the balance borrowed to buy, build or improve the home (None: all of it).
            grandfathered_debt: The part under an earlier interest-deduction limit on a loan refinanced or renewed since,
                given to every tax system with a grandfather month (None: figured from when the loan was taken out).
        """
        super().__init__()
        #: The most of the balance that is acquisition debt (None: all of it); a refinance's cash-out
        #: beyond the old balance is not, unless it paid for improvements (IRC §163(h)(3)(B)).
        self.acquisition_cap = acquisition_debt
        self._carried_in = grandfathered_debt
        self._kept: KeptBalance = KeptBalance()

    @property
    def home_debt(self) -> float:
        principal = self.debt.principal
        return principal if self.acquisition_cap is None else min(principal, self.acquisition_cap)

    def home_debt_of(self, balance: float) -> float:
        return balance if self.acquisition_cap is None else min(balance, self.acquisition_cap)

    def opened(self, borrowed: tuple[int, int] | None) -> None:
        """The loan's terms are known: ``borrowed`` is the month the debt was incurred, when known."""
        if self._carried_in is not None:
            self._kept = self._kept._replace(balance=self._carried_in, since=None)
        elif borrowed is not None:
            self._kept = self._kept._replace(balance=self.debt.principal, since=borrowed)

    def refinanced(self, old_principal: float, new_principal: float, *, for_improvements: bool = False) -> None:
        """A new loan replaced the old one: refinanced acquisition debt stays acquisition debt, and keeps a grandfathered
        date, up to the refinanced balance (IRC §163(h)(3)(B)(i) and (F)(ii)(I)). The cash-out joins it when it paid
        ``for_improvements``. The months before it keep what they had (:attr:`month_starts`).

        Not modeled: refinanced debt loses its date when the term of the original loan ends (§163(h)(3)(F)(ii)(II))."""
        acquisition_before = old_principal if self.acquisition_cap is None else min(old_principal, self.acquisition_cap)
        kept = self._kept
        self._kept = kept._replace(
            balance=None if kept.balance is None else min(kept.balance, acquisition_before),
            by_country={code: min(cap, acquisition_before) for code, cap in kept.by_country.items()},
        )
        if not for_improvements:
            self.acquisition_cap = acquisition_before
        elif self.acquisition_cap is not None:
            self.acquisition_cap += new_principal - old_principal

    def acquisition_split(self, country: str | None = None) -> tuple[float, float]:
        """See :meth:`HomeLien.acquisition_split`; the grandfathered part of each month's home debt is what
        :meth:`grandfathered_cap_for` was then (the U.S.: incurred on or before 2017-12-15). ``country`` None is the system
        with the two-part return keys."""
        from ..tax_returns import legacy_return_system

        acquisition = self.average_home_debt_this_year
        code = legacy_return_system() if country is None else country
        if code is None:
            return acquisition, 0.0
        starts = self.month_starts
        if not starts:
            return acquisition, min(acquisition, self.grandfathered_cap_for(code))
        kept = {id(start.kept): start.kept for start in starts}  # one, and one more for each refinance this year
        caps = {key: self._grandfathered_by(code, balance) or 0.0 for key, balance in kept.items()}
        return acquisition, sum(min(start.home_debt, caps[id(start.kept)]) for start in starts) / len(starts)

    def _grandfathered_by(self, country: str, kept: KeptBalance | None = None) -> float | None:
        """The balance ``country``'s tax system grandfathers, or None when it does not grandfather the loan: a cap
        set for it, else the grandfathered balance when the debt was incurred on or before the system's grandfather
        month (asked now). It is figured from ``kept`` (None: today's)."""
        balance, since, by_country = self._kept if kept is None else kept
        if country in by_country:
            return by_country[country]
        if balance is None:
            return None
        system = get_country(country).tax_system
        month = None if system is None else system.mortgage_grandfather_month(self.debt)
        if month is None:
            return None
        return balance if since is None or since <= month else None

    def grandfathered_cap_for(self, country: str) -> float:
        """The most of the balance ``country``'s tax system treats as grandfathered acquisition debt, in the
        mortgage's currency: the balance at origination (a refinance keeps it up to the refinanced balance) when the
        debt was incurred on or before the system's grandfather month
        (:meth:`~life_model.tax_system.TaxSystem.mortgage_grandfather_month`; the U.S.: 2017-12-15 and the $1M limit),
        0 otherwise. Only that system is asked, so the cap does not depend on where the borrower lives. A
        carried ``grandfathered_debt`` goes to every system with a grandfather month; :meth:`set_grandfathered_cap` sets one."""
        cap = self._grandfathered_by(country)
        return 0.0 if cap is None else cap

    def set_grandfathered_cap(self, country: str, value: float) -> None:
        """Set ``country``'s grandfathered balance (:meth:`grandfathered_cap_for`) to ``value``."""
        self._kept = self._kept._replace(by_country={**self._kept.by_country, country: value})

    @property
    def grandfathered_caps(self) -> dict[str, float]:
        """The grandfathered balance of each system taxing the borrower this year that grandfathers the loan, by
        country code (:meth:`grandfathered_cap_for`; :func:`~life_model.account.classes.taxing_systems`)."""
        from ..account.classes import taxing_systems

        caps = {}
        for system in taxing_systems(self.debt.person, self.debt.model.year):
            cap = self._grandfathered_by(system.country)
            if cap is not None:
                caps[system.country] = cap
        return caps

    @property
    def carried_grandfathered_debt(self) -> float | None:
        """The ``grandfathered_debt`` that resumes this loan: the largest of its :attr:`grandfathered_caps` (every cap
        that exists has the same size), or None when the month it was taken out tells it (a loan never refinanced or
        renewed)."""
        if (
            self._carried_in is None
            and self.debt.original_schedule is None
            and not self._kept.by_country
            and self._kept.since == self.debt.origination
        ):
            return None
        return max(self.grandfathered_caps.values(), default=0.0)
