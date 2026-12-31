# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

from collections.abc import Iterable
from dataclasses import dataclass, replace

from ....account.basis import ContributionsFirst, opening_basis
from ....jurisdiction import Jurisdiction
from ....parts import PartAttribute
from ....people.person import Person
from ....tax.income import IncomeType
from ..accounts import US_ROTH_IRA
from ..income_rules import UNTAXED_DISTRIBUTIONS
from ..person_rules import withdraw_tax_free_from_roth_iras
from .base import TaxAdvantagedAccount

#: Years a converted amount must stay in a Roth IRA before it can come out penalty-free under 59.5
#: (IRC §408A(d)(3)(F): the 5-taxable-year period starting with the year of the conversion).
CONVERSION_SEASONING_YEARS = 5

#: Less than a cent.
_CENT = 0.005


@dataclass
class ConversionLot:
    """One Roth conversion still in the account: ``amount`` converted in ``year`` (None: an opening
    conversion basis of unknown, assumed seasoned, date), of which ``taxable`` was included in income."""

    amount: float
    year: int | None
    taxable: float

    def seasoned(self, year: int) -> bool:
        return self.year is None or year >= self.year + CONVERSION_SEASONING_YEARS


class Conversions:
    """The conversions still in a Roth IRA, oldest first: the layer between its contributions and its earnings."""

    def __init__(self, opening: float = 0.0, recent: "Iterable[ConversionLot]" = ()):
        """``opening``: converted amounts already in the account, seasoned but for the lots in ``recent``, a part of
        them."""
        lots = sorted((replace(lot) for lot in recent if lot.amount > 0), key=lambda lot: lot.year or 0)
        older = opening - sum(lot.amount for lot in lots)
        if older < -_CENT:
            raise ValueError("recent_conversions must be a part of conversion_basis")
        self.lots = [ConversionLot(older, None, older), *lots] if older > (_CENT if lots else 0) else lots

    @property
    def amount(self) -> float:
        """Converted amounts still in the account."""
        return sum(lot.amount for lot in self.lots)

    def add(self, amount: float, year: int, taxable: float) -> None:
        """Record a conversion of ``amount`` in ``year``, ``taxable`` of it included in income."""
        self.lots.append(ConversionLot(amount, year, taxable))

    def withdraw(self, amount: float, year: int) -> tuple[float, float]:
        """Take a withdrawal of ``amount`` in ``year``. Returns what the conversions did not cover, and the taxable part
        of the ones less than five years old that it took (the additional tax applies to it before 59.5)."""
        remaining = amount
        young = 0.0
        while remaining > 1e-12 and self.lots:
            lot = self.lots[0]
            take = min(remaining, lot.amount)
            taxable = lot.taxable * (take / lot.amount) if lot.amount > 0 else 0.0
            if not lot.seasoned(year):
                young += taxable
            lot.amount -= take
            lot.taxable -= taxable
            remaining -= take
            if lot.amount <= 1e-9:
                self.lots.pop(0)
        return max(0.0, remaining), young

    def recent(self, year: int) -> list[ConversionLot]:
        """The lots less than five years old in ``year``."""
        return [lot for lot in self.lots if not lot.seasoned(year)]

    def of_year(self, year: int) -> float:
        """What is still in the account of the conversions of ``year``."""
        return sum(lot.amount for lot in self.lots if lot.year == year)

    def untaxed_share(self, year: int) -> float:
        """The share of :meth:`of_year` that was not included in income."""
        amount = self.of_year(year)
        return 1 - sum(lot.taxable for lot in self.lots if lot.year == year) / amount if amount > 0 else 0.0

    def undo(self, amount: float, taxable: float, year: int) -> None:
        """Take ``amount`` off the conversions of ``year``, the last first, and ``taxable`` off what of them was included in
        income: a contribution that is returned was never converted."""
        for lot in [lot for lot in reversed(self.lots) if lot.year == year]:
            take = min(amount, lot.amount)
            taxed = min(taxable, lot.taxable) if take == amount else min(taxable, lot.taxable, take)
            lot.amount -= take
            lot.taxable -= taxed
            amount -= take
            taxable -= taxed
            if lot.amount <= 1e-9:
                self.lots.remove(lot)
            if amount <= 0:
                break

    def seasoned_amount(self, year: int) -> float:
        """What can come out in ``year`` before a conversion less than five years old would (the oldest come first)."""
        total = 0.0
        for lot in self.lots:
            if not lot.seasoned(year):
                break
            total += lot.amount
        return total


class RothIRA(TaxAdvantagedAccount):
    STATS_OWNED = frozenset({"stat_roth_ira_balance"})
    BALANCE_STAT = "stat_roth_ira_balance"
    kind = US_ROTH_IRA
    limit_group = US_ROTH_IRA.rules.room.limit_group  # "ira": one IRA limit shared across Roth and Traditional

    basis: ContributionsFirst
    #: Contributions still in the account, and converted amounts (both come out tax-free).
    contribution_basis = PartAttribute("basis", "amount")
    conversion_basis = PartAttribute("conversions", "amount")

    def __init__(
        self,
        owner: Person,
        *,
        balance: float = 0,
        growth_pct: float | None = None,
        contribution_limit_annual: float | None = None,
        contribution_basis: float | None = None,
        conversion_basis: float = 0.0,
        recent_conversions: "Iterable[ConversionLot]" = (),
        allocation: "dict[str, float] | None" = None,
        expense_ratio_pct: float = 0.0,
        jurisdiction: "Jurisdiction | str | None" = None,
        currency: str | None = None,
    ):
        """Models a Roth IRA account for a person.

        Contributions are made with after-tax dollars. Withdrawals follow the Roth ordering rules (IRC
        §408A(d)(4)): regular contributions first (always tax- and penalty-free), then conversions
        (tax-free; the taxable part of a conversion less than five years old carries the 10% additional
        tax before 59.5), then earnings (ordinary income plus the 10% additional tax before 59.5; qualified
        and tax-free from 59.5; the five-year rule for earnings is not modeled).

        Args:
            owner: The person to which this IRA belongs.
            balance: Current balance in the IRA.
            growth_pct: Expected annual growth rate percentage.
                Defers to the economy's equity return when None.
            contribution_limit_annual: Override for the annual contribution limit; the year's IRA limit plus the age-50 catch-up when None.
            contribution_basis: Regular contributions still in the account. When None the
                whole balance less ``conversion_basis`` is treated as contributions (no earnings).
            conversion_basis: Converted amounts still in the account (assumed more than five years old, but for
                ``recent_conversions``).
            recent_conversions: The part of ``conversion_basis`` converted in the last five years, a
                :class:`ConversionLot` a conversion.
            allocation: Target allocation in percent by asset class, rebalanced yearly.
            expense_ratio_pct: Fund expense ratio (percent a year).
        """
        if conversion_basis < 0 or conversion_basis > balance + 1e-9:
            raise ValueError("conversion_basis must be between 0 and the balance")
        contributions = opening_basis(balance - conversion_basis, contribution_basis, "contribution_basis")
        super().__init__(
            owner,
            balance,
            growth_pct,
            basis=ContributionsFirst(contributions),
            allocation=allocation,
            expense_ratio_pct=expense_ratio_pct,
            jurisdiction=jurisdiction,
            currency=currency,
        )
        self._contribution_limit_override = contribution_limit_annual
        #: Conversions still in the account.
        self.conversions = Conversions(conversion_basis, recent_conversions)
        self.model.registries.roth_iras.register(owner, self)

    def year_so_far(self) -> dict:
        """The year's contributions, and the months of the IRA's year when there are any."""
        from ..tax.returned_contributions import moved_so_far

        moved = moved_so_far(self)
        return {**super().year_so_far(), **({"by_month": moved} if moved else {})}

    def resume_year(self, figures) -> None:
        by_month = figures.get("by_month")
        self.moved_before = {} if by_month is None else by_month.figures()
        super().resume_year({name: value for name, value in figures.items() if name != "by_month"})

    @property
    def earnings(self) -> float:
        """Portion of the balance that is investment earnings (balance less both kinds of basis)."""
        return max(0.0, self.basis.earnings(self.balance) - self.conversions.amount)

    def receive_conversion(self, amount: float, taxable: float) -> None:
        """Credit a Roth conversion of ``amount`` (``taxable`` of it was included in income this year);
        the caller posts the transfer."""
        if amount <= 0:
            return
        self.balance += amount
        self.conversions.add(amount, self.model.year, taxable)

    def empty(self) -> float:
        """Take everything out for the owner's heir (no withdrawal: nothing is taxed). Returns the balance taken."""
        taken = self.balance
        self.balance = self.contribution_basis = 0.0
        self.conversions = Conversions()
        return taken

    def _qualified(self) -> bool:
        """Whether earnings come out qualified now (the U.S. treatment's test: exact age 59.5)."""
        return self.treatment().withdrawal.qualified(self.person, self.model.year)

    def withdraw(self, amount: float) -> float:
        """Withdraw in the Roth ordering: contributions, then conversions (oldest first), then earnings.

        Earnings withdrawn before the federal retirement age (59.5) are a non-qualified distribution:
        ordinary income plus the early-withdrawal additional tax; the taxable part of a conversion less
        than five years old carries the additional tax too (IRC §408A(d)(3)(F)). Both are recorded on the
        owner's income ledger.
        """
        if amount <= 0:
            return 0.0
        withdrawn = min(amount, self.balance)
        if withdrawn <= 0:
            return 0.0
        self.balance -= withdrawn
        year = self.model.year
        earnings_withdrawn, penalized = self.conversions.withdraw(self.basis.withdraw(withdrawn), year)
        treatment = self.treatment()
        qualified = treatment.withdrawal.qualified(self.person, year)
        self.person.income.add_memo(UNTAXED_DISTRIBUTIONS, withdrawn - (0.0 if qualified else earnings_withdrawn))
        if not qualified:
            if earnings_withdrawn > 0:
                self.person.income.add(
                    IncomeType.PRETAX_DISTRIBUTION, earnings_withdrawn, source="roth_ira_earnings", origin=self
                )
                self.person.income.add_penalty(
                    treatment.penalty(earnings_withdrawn, self.person, year), source="roth_ira_earnings"
                )
            if penalized > 0:
                self.person.income.add_penalty(
                    treatment.penalty(penalized, self.person, year), source="roth_conversion_recapture"
                )
        return withdrawn

    def tax_free_withdrawable(self) -> float:
        """Amount that can be withdrawn right now without creating taxable income or a penalty."""
        if self._qualified():
            return self.balance
        return min(self.balance, self.contribution_basis + self.conversions.seasoned_amount(self.model.year))

    def _repr_html_(self):
        desc = "<ul>"
        desc += f"<li>Balance: ${self.balance:,.2f}</li>"
        desc += f"<li>Growth Rate: {self.growth_rate}%</li>"
        desc += f"<li>Contribution Limit: ${self.annual_contribution_limit():,.2f}</li>"
        desc += f"<li>Contributions This Year: ${self.contributions_ytd:,.2f}</li>"
        desc += "</ul>"
        return desc

    @classmethod
    def waterfall_draws(cls, person: Person, accounts: list, treatment_class: str) -> list:
        """The household waterfall's step for ``person``'s Roth IRAs (``accounts``) in ``tax_free_basis`` or
        ``tax_free_earnings`` (what comes out tax-free, drawn only while the kind is in that class for ``person``:
        its basis before the earnings are qualified, the whole balance after), and their balance in ``tax_free``."""
        from ....account.classes import ClassDraw, draw_rank, in_class

        if treatment_class not in ("tax_free_basis", "tax_free_earnings", "tax_free"):
            return []

        def draw(amount: float) -> float:
            if treatment_class == "tax_free" or not in_class(cls.kind, person, treatment_class):
                return 0.0
            return withdraw_tax_free_from_roth_iras(person, amount)

        return [
            ClassDraw(
                (draw_rank(cls.kind), 0),
                draw,
                lambda: accounts,
                lambda: [sum(a.balance for a in accounts)],
                held=lambda: [(a.balance, a.currency) for a in accounts],
            )
        ]
