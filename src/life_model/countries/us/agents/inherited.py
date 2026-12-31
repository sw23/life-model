# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Retirement accounts inherited from someone other than a spouse, under the SECURE Act 10-year rule.

An heir holds an :class:`InheritedPretaxAccount` for a 401(k)'s or traditional IRA's money and an
:class:`InheritedRothAccount` for Roth money (:func:`~life_model.countries.us.person_rules.inherit_deferred` makes them
at a death; a household spec can start with them). Both are empty by the end of the tenth year after the death (IRC
§401(a)(9)(H)(i)), pay the household's bills at any age without the 10% additional tax (§72(t)(2)(A)(ii)), take no
contributions and stay apart from the heir's own accounts.

Each of the owner's accounts becomes an account of its own (:meth:`InheritedAccount.pass_on`), which keeps the owner's
return, allocation and expense ratio. They are not merged: a fixed return and an allocation that follows the economy have
no common blend, and a blend of two returns drifts away from them as they compound.

The rest of the owner's required minimum for the year of the death is paid to the heir at once
(:meth:`InheritedPretaxAccount.pay_owners_minimum`).

When the heir dies, the account passes on as it is, and the next holder has the years that are left.
"""

from abc import ABC
from functools import partial
from typing import Any, ClassVar, Self

from ....account.rules import KindedAccount
from ....base_classes import Investment
from ....jurisdiction import Jurisdiction
from ....ledger import FlowKind
from ....model import Event, EventKind
from ....parts import PartAttribute
from ....people.person import Person
from ..accounts import (
    INHERITED_ACCOUNT_YEARS,
    INHERITED_PRETAX_YEARS,  # noqa: F401 (another name of the years, importable here)
    US_INHERITED_PRETAX,
    US_INHERITED_ROTH,
)
from ..income_rules import OTHER_UNTAXED_DISTRIBUTIONS
from ..ira_year import InheritedIRAYear, IRADistribution
from ..profile import us_profile
from .traditional_ira import Form8606Basis

__all__ = ["InheritedAccount", "InheritedPretaxAccount", "InheritedRothAccount"]


class InheritedAccount(KindedAccount, Investment, ABC):
    """What the two inherited accounts share: the years in which they pay out, the owner's investments and the household
    waterfall's draws.

    Simplification: every heir other than the spouse has the ten years. An eligible designated beneficiary (a minor child
    of the owner, someone disabled or chronically ill, or not more than ten years younger than the owner) may spread the
    payments over a longer time, so the model taxes them sooner than the law requires.
    """

    STATS_OWNED = frozenset({"stat_useable_balance", "stat_inherited_ira_balance"})
    BALANCE_STAT = "stat_inherited_ira_balance"
    #: What the ledger and the events call the account.
    LABEL: ClassVar[str]
    #: The registry of the accounts of the class, by holder.
    REGISTRY: ClassVar[str]

    def __init__(
        self,
        beneficiary: Person,
        balance: float,
        decedent_name: str,
        years: int = INHERITED_ACCOUNT_YEARS,
        *,
        first_year: int | None = None,
        growth_pct: float | None = None,
        allocation: "dict[str, float] | None" = None,
        expense_ratio_pct: float = 0.0,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Create an inherited account for a beneficiary other than the owner's spouse.

        Args:
            beneficiary: The person who inherited the money.
            balance: The balance.
            decedent_name: The name of the owner who died. Accounts inherited from one person share their after-tax money.
            years: The years by whose end the account is empty, counted from ``first_year`` (SECURE Act: 10).
            first_year: The first of those years, the one after the death. When None: the next year to start (a run's
                first year, for an account that is there from the start).
            growth_pct: Expected annual growth rate percentage. Defers to the economy's equity return when None.
            allocation: Target allocation in percent by asset class, rebalanced yearly.
            expense_ratio_pct: Fund expense ratio (percent a year).
        """
        super().__init__(
            beneficiary,
            balance,
            growth_pct,
            allocation=allocation,
            expense_ratio_pct=expense_ratio_pct,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        self.decedent_name = decedent_name
        #: Those who died in the run and left it: the owner, then the heirs who paid themselves from it in the year they died.
        self.left_by: list[Person] = []
        #: The year by whose end the account is empty.
        self.last_year = (self._next_year_start() if first_year is None else first_year) + years - 1
        self._register_kind()
        self._registry.register(beneficiary, self)

    def _next_year_start(self) -> int:
        """The next year whose ``on_year_start`` is still to come."""
        year = self.model.year
        return year + 1 if year in self.model.simulated_years else year

    @property
    def _registry(self) -> Any:
        return getattr(self.model.registries, self.REGISTRY)

    @classmethod
    def pass_on(cls, account: Any, beneficiary: Person, decedent: Person, balance: float, **terms: Any) -> Self:
        """The account of this class that ``beneficiary`` gets for ``balance`` of ``decedent``'s ``account``: with its
        return, its allocation (as far as it has drifted from the target) and its expense ratio, in its currency and
        country. The caller takes the money out of ``account`` and posts the transfer."""
        successor = account.rules.successor
        years = successor.distribution_years if successor is not None else None
        with decedent.model.ledger.moving_balances():
            inherited = cls(
                beneficiary,
                balance,
                decedent.name,
                INHERITED_ACCOUNT_YEARS if years is None else years,
                jurisdiction=account.jurisdiction,
                currency=account.currency,
                **terms,
            )
        inherited.left_by.append(decedent)
        inherited.invest_as(account)
        return inherited

    @property
    def years_remaining(self) -> int:
        """The calendar years left to empty the account, the current one included."""
        return max(0, self.last_year - self.model.year + 1)

    def deposit(self, amount: float) -> bool:
        # Inherited accounts do not accept new contributions.
        return False

    def collect_stats(self):
        """Report the whole balance as useable: no withdrawal carries the early-withdrawal penalty."""
        super().collect_stats()
        self.stat_useable_balance = self.balance

    def distribute(self, amount: float) -> float:
        """Withdraw up to ``amount`` and book its tax. Returns the amount withdrawn (the caller moves and posts the
        cash)."""
        raise NotImplementedError

    def _pay_heir(self, amount: float, cause: str, kind: FlowKind = FlowKind.WITHDRAWAL) -> float:
        """Pay up to ``amount`` into the heir's bank. Returns what was paid."""
        paid = self.distribute(amount)
        if paid > 0:
            self.person.receive_cash(
                paid,
                source=f"inherited retirement from {self.decedent_name}",
                kind=kind,
                from_account=self,
                cause=cause,
            )
        return paid

    def _finish(self):
        """Pay out what is left and remove the account from the simulation."""
        paid = self._pay_heir(self.balance, f"{self.LABEL} final distribution")
        self.model.event_log.add(
            Event(
                EventKind.INHERITANCE,
                person=self.person,
                amount=paid or None,
                account=self,
                cause=f"inherited from {self.decedent_name}",
                message=f"{self.person.name}'s {self.LABEL} from {self.decedent_name} fully distributed",
            )
        )
        self.model.registries.accounts_by_kind.unregister(self)
        self._registry.unregister(self.person, self)
        self.remove()

    @classmethod
    def withdraw_for(cls, person: Person, amount: float) -> float:
        """Withdraw up to ``amount`` from ``person``'s accounts of this class into their bank. Returns what arrived."""
        accounts = [
            a for group in cls.groups(getattr(person.model.registries, cls.REGISTRY).get_items(person)) for a in group
        ]
        return person._draw_to_bank(
            [(account, account.distribute) for account in accounts],
            amount,
            FlowKind.WITHDRAWAL,
            f"{cls.LABEL} withdrawal",
        )

    @staticmethod
    def groups(accounts: list) -> list[list]:
        """The holder's ``accounts`` by the person they were inherited from, in the order a withdrawal takes them."""
        groups: dict[tuple[str, str], list] = {}
        for account in accounts:
            groups.setdefault((account.decedent_name, account.currency), []).append(account)
        return list(groups.values())

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Inherited from: {self.decedent_name}</li>"
        desc += f"<li>Balance: ${self.balance:,.2f}</li>"
        desc += f"<li>Years Remaining: {self.years_remaining}</li>"
        desc += "</ul>"
        return desc


class InheritedPretaxAccount(InheritedAccount):
    """The pre-tax and after-tax retirement money a non-spouse heir inherits: a 401(k)'s, a traditional IRA's.

    The account keeps growing, and at the start of each of the ten years after the death it pays an even slice,
    ``balance / years_remaining``. The household's bills can draw any more at any time, which lowers the later slices.
    What is paid out is :class:`~life_model.tax.income.IncomeType.PRETAX_DISTRIBUTION` (ordinary income, no FICA) but for
    the share that returns the owner's after-tax contributions.

    The owner's nondeductible IRA contributions stay with the money (IRS Pub. 590-B, "IRA with basis"), and so do the
    after-tax contributions of a 401(k), which is taken to move into an inherited IRA (IRC §402(c)(11)). They come back
    pro rata, by the year's Form 8606: the ratio of this basis to the value of everything the heir inherited from the same
    person at the year end with the year's distributions, apart from the heir's own IRAs.

    Simplifications:
      * Even slices only; real beneficiaries may bunch or defer distributions within the ten years to manage brackets.
      * A slice can be less than the legal yearly minimum of an heir who is 82 or over in the year after the death and whose
        owner died at 81 or older. Neither the difference nor the excise tax on it (IRC §4974) is modeled.
    """

    kind = US_INHERITED_PRETAX
    LABEL = "inherited IRA"
    REGISTRY = "inherited_pretax_accounts"

    #: The owner's after-tax contributions not yet recovered; by year, what the year started with and recovered.
    basis = PartAttribute("form_8606", "amount")
    basis_at_year_start = PartAttribute("form_8606", "at_year_start")
    basis_recovered = PartAttribute("form_8606", "recovered")

    def __init__(
        self,
        beneficiary: Person,
        balance: float,
        decedent_name: str,
        years: int = INHERITED_ACCOUNT_YEARS,
        *,
        basis: float = 0.0,
        first_year: int | None = None,
        growth_pct: float | None = None,
        allocation: "dict[str, float] | None" = None,
        expense_ratio_pct: float = 0.0,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Create an inherited pre-tax account for a beneficiary other than the owner's spouse.

        Args:
            beneficiary: The person who inherited the money.
            balance: The balance.
            decedent_name: The name of the owner who died. Accounts inherited from one person share their after-tax money.
            years: The years over which the balance is paid out, counted from ``first_year`` (SECURE Act: 10).
            basis: The owner's after-tax money in the balance: nondeductible IRA contributions (Form 8606) and after-tax
                401(k) contributions. It comes back untaxed, pro rata. After a loss it can be more than the balance.
            first_year: The first of those years, the one after the death. When None: the next year to start (a run's
                first year, for an account that is there from the start).
            growth_pct: Expected annual growth rate percentage. Defers to the economy's equity return when None.
            allocation: Target allocation in percent by asset class, rebalanced yearly.
            expense_ratio_pct: Fund expense ratio (percent a year).
        """
        if basis < 0:
            raise ValueError("basis must be non-negative")
        super().__init__(
            beneficiary,
            balance,
            decedent_name,
            years,
            first_year=first_year,
            growth_pct=growth_pct,
            allocation=allocation,
            expense_ratio_pct=expense_ratio_pct,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        #: The after-tax money, on a Form 8606 apart from the heir's own.
        self.form_8606 = Form8606Basis(float(basis))
        #: The year of the next slice.
        self.next_year = max(self.last_year - years + 1, self._next_year_start())

    @property
    def years_remaining(self) -> int:
        """The slices still to come."""
        return max(0, self.last_year - self.next_year + 1)

    def _from_the_same_owner(self) -> "list[InheritedPretaxAccount]":
        """The holder's accounts whose after-tax money comes back with this one's: those inherited from one person."""
        return next(group for group in self.groups(self._registry.get_items(self.person)) if self in group)

    def basis_ratio(self) -> float:
        """The share of a distribution that returns after-tax money as things stand now (Form 8606 lines 6 to 10)."""
        accounts = self._from_the_same_owner()
        basis = sum(account.basis for account in accounts)
        if basis <= 0:
            return 0.0
        value = sum(account.balance for account in accounts)
        return min(1.0, basis / value) if value > 0 else 1.0

    def distribute(self, amount: float) -> float:
        """Withdraw up to ``amount``: the share that returns after-tax money is free, the rest ordinary income with no
        additional tax. The share is this moment's (:meth:`basis_ratio`) until the year end
        (:class:`~life_model.countries.us.ira_year.InheritedIRAYear`). Returns the amount withdrawn (the caller moves and
        posts the cash)."""
        ratio = self.basis_ratio()
        withdrawn = self.withdraw(amount)
        if withdrawn <= 0:
            return 0.0
        distribution = IRADistribution(
            self.person, withdrawn, self.currency, source="inherited", memo=OTHER_UNTAXED_DISTRIBUTIONS, origin=self
        )
        self._form_of_the_year().book(distribution, withdrawn * ratio)
        return withdrawn

    def _form_of_the_year(self) -> InheritedIRAYear:
        """The year's Form 8606 of the money inherited from this owner."""
        forms = us_profile(self.person).ira_year.inherited
        form = forms.setdefault((self.decedent_name, self.currency), InheritedIRAYear())
        form.hold(self._from_the_same_owner())
        return form

    def pay_owners_minimum(self, amount: float) -> None:
        """Pay the heir ``amount``, the part of the owner's required minimum for the year of the death that the owner had
        not received."""
        self._pay_heir(
            amount, f"{self.model.year} required minimum distribution of {self.decedent_name}", kind=FlowKind.RMD
        )

    def on_year_start(self):
        # Distribute this year's even slice at the start of each year after the inheritance, so the income lands on the
        # beneficiary's ledger for the year's return. Growth is applied in the step stage (Investment.step), so the
        # remaining balance keeps compounding.
        self.form_8606.start_year(self.model.year)
        if self.model.year < self.next_year:
            return
        if self.years_remaining > 0 and self.balance > 0:
            self._pay_heir(self.balance / self.years_remaining, "inherited IRA 10-year distribution")
            self.next_year = self.model.year + 1
        # Once the years are over (or the balance is spent), the account stops.
        if self.years_remaining <= 0 or self.balance <= 0:
            self._finish()

    def _finish(self):
        """Pay out what is left and remove the account; after-tax money it still holds is recovered from the others
        inherited from the same person."""
        others = [account for account in self._from_the_same_owner() if account is not self]
        if self.basis > 0:
            self._form_of_the_year()
        super()._finish()
        if others and self.basis > 0:
            others[0].basis += self.basis
            self.basis = 0.0

    @classmethod
    def draw_sources(cls, accounts: list) -> list[tuple[float, float]]:
        """``(balance, taxable fraction)`` of the money inherited from each person, in the order it is drawn."""
        return [(sum(a.balance for a in group), 1.0 - group[0].basis_ratio()) for group in cls.groups(accounts)]

    @classmethod
    def waterfall_draws(cls, person: Person, accounts: list, treatment_class: str) -> list:
        """The household waterfall's step in ``tax_deferred`` for ``person``'s inherited pre-tax accounts
        (``accounts``), without a penalty at any age."""
        from ....account.classes import ClassDraw, DrawSource, draw_rank

        if treatment_class != "tax_deferred":
            return []
        return [
            ClassDraw(
                (draw_rank(cls.kind), 0),
                partial(cls.withdraw_for, person),
                lambda: accounts,
                lambda: [balance for balance, _ in cls.draw_sources(accounts)],
                lambda: [DrawSource(balance, fraction, 0.0) for balance, fraction in cls.draw_sources(accounts)],
                lambda: [(a.balance, a.currency) for a in accounts],
                first=cls.kind.drawn_first,
            )
        ]


class InheritedRothAccount(InheritedAccount):
    """The Roth money a non-spouse heir inherits: a Roth IRA, the Roth part of a 401(k).

    Everything comes out free of tax and penalty at any age (IRC §408A(d)(2)(A)(ii), §72(t)(2)(A)(ii)). The owner of a
    Roth IRA counts as having died before the required beginning date (Treas. Reg. §1.408-8(b)(1)(ii)), so nothing has to
    come out until the tenth year after the death. What the household has not spent by then is paid into the heir's bank in
    that year's last month, after the month's growth and before its bills.

    Simplifications:
      * The five-year rule is not modeled: earnings are free even if the owner's first Roth contribution was less than
        five years before.
      * The Roth part of a 401(k) is taken to move into an inherited Roth IRA and has the same ten years. When the plan
        held pre-tax money too and the owner had started required distributions, the law asks for a yearly amount from the
        Roth part as well (Treas. Reg. §1.401(a)(9)-5(b)(3), (d)(1)); it is not paid.
    """

    kind = US_INHERITED_ROTH
    LABEL = "inherited Roth IRA"
    REGISTRY = "inherited_roth_accounts"

    def distribute(self, amount: float) -> float:
        """Withdraw up to ``amount``, free of tax. Returns the amount withdrawn (the caller moves and posts the cash)."""
        withdrawn = self.withdraw(amount)
        self.person.income.add_memo(OTHER_UNTAXED_DISTRIBUTIONS, withdrawn)
        return withdrawn

    def on_year_start(self):
        """Stop once the account has been spent (or the years are over)."""
        if self.balance <= 0 or self.years_remaining <= 0:
            self._finish()

    def step(self):
        """Apply the month's growth, and pay out what is left at the end of the tenth year."""
        super().step()
        if self.model.is_year_end and self.model.year >= self.last_year:
            self._finish()

    @classmethod
    def waterfall_draws(cls, person: Person, accounts: list, treatment_class: str) -> list:
        """The household waterfall's step for ``person``'s inherited Roth accounts (``accounts``), drawn only in the
        tax-free class the kind is in for ``person`` now, and their balance in ``tax_free``."""
        from ....account.classes import ClassDraw, draw_rank, in_class

        if treatment_class not in ("tax_free_basis", "tax_free_earnings", "tax_free"):
            return []

        def draw(amount: float) -> float:
            if treatment_class == "tax_free" or not in_class(cls.kind, person, treatment_class):
                return 0.0
            return cls.withdraw_for(person, amount)

        return [
            ClassDraw(
                (draw_rank(cls.kind), 0),
                draw,
                lambda: accounts,
                lambda: [sum(a.balance for a in accounts)],
                held=lambda: [(a.balance, a.currency) for a in accounts],
                first=cls.kind.drawn_first,
            )
        ]
