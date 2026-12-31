# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A person's year in their IRAs: who contributed what, what was distributed and converted, and Form 8606.

* The year's contributions to an IRA are its contributor's, whoever has the account by the year end: a spouse takes it over
  at a death, and another heir gets its money in an inherited account (:func:`contributed_iras`, :func:`money_of`).
* Every distribution from a traditional IRA, a conversion to a Roth IRA included, is noted (:class:`IRADistribution`). It
  is booked with the share of nondeductible basis the IRAs hold at the time, and the year end figures it again.
* :class:`Form8606` figures the year (Form 8606, Part I): the basis at the start of the year and the year's nondeductible
  contributions (lines 1 to 3) over the value of all the owner's traditional IRAs at the year end with the year's
  distributions and conversions (lines 6 to 9) is the share of each of them that is not taxed (lines 10 to 12), in
  whatever month it was made (IRC §408(d)(2)). For somebody who died, the value is that at the death.
* What somebody other than the spouse inherited from one person has a form of its own (:class:`InheritedIRAYear`), apart from
  the heir's IRAs and from what they inherited from others (Form 8606 instructions, "More than one Form 8606 required";
  Pub. 590-B, "IRA with basis").
* The form of somebody who died comes before those of whoever has their IRAs now, who have only the basis it leaves.
* A gift straight from an IRA to a charity is a qualified charitable distribution, which is not taxed, up to what a
  distribution of all the IRAs would have taxed (IRC §408(d)(8)(B), (D)). The rest of it comes out of the basis, like any
  other distribution. Of the qualified part, what the contributions deducted since the age of 70½ offset is taxed
  (§408(d)(8)(A)). Neither the rest nor the taxed part is kept from the charitable deduction (§408(d)(8)(E)):
  :meth:`Form8606.tax_gifts`, :func:`gifts_to_deduct`.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple

from ...tax.income import IncomeEntry, IncomeType
from .income_rules import CHARITABLE_DISTRIBUTION_SOURCE, OTHER_UNTAXED_DISTRIBUTIONS, US_TAX_CURRENCY

if TYPE_CHECKING:
    from ...people.person import Person

__all__ = [
    "Form8606",
    "IRADistribution",
    "IRAYear",
    "IRAsAtDeath",
    "InheritedIRAYear",
    "ReturnedContribution",
    "add_basis",
    "add_nondeductible",
    "attained_70_half",
    "contributed_iras",
    "from_dollars",
    "gifts_to_deduct",
    "in_dollars",
    "later_owners",
    "money_of",
    "own_iras",
    "return_basis",
]

#: Less than half a cent is no difference.
_NOTHING = 0.005

#: The source of the 10% additional tax on a conversion drawn from a Roth IRA within five years.
RECAPTURE_SOURCE = "roth_conversion_recapture"


#: The age from which a gift from an IRA can be a qualified charitable distribution, and from which the contributions
#: deducted offset its exclusion (IRC §408(d)(8)(A)(i), (B)(ii)).
QCD_AGE = 70.5

#: The ledger memo of what gifts straight from IRAs took out of the basis in them.
GIFTS_FROM_BASIS = "charitable_distributions_from_basis"


def attained_70_half(person: "Person") -> bool:
    """Whether ``person`` attains the age of 70½ by the end of the year, or had when they died in it."""
    if person.is_deceased:
        return person.age_years_fractional >= QCD_AGE
    return person.get_period_at_age(QCD_AGE) <= (person.model.year, 12)


def gifts_to_deduct(person: "Person") -> float:
    """What ``person`` gave to charities straight from their IRAs this year, in dollars, that is a gift for the charitable
    deduction: what is no qualified charitable distribution, and what of those is taxed (IRC §408(d)(8)(E))."""
    income = person.income
    gifts = [e for e in income.entries if e.source == CHARITABLE_DISTRIBUTION_SOURCE]
    if not gifts:
        return 0.0
    taxed = sum(e.amount_in(US_TAX_CURRENCY, person.model.fx) for e in gifts)
    return income.memos.get(GIFTS_FROM_BASIS, 0.0) + taxed


def in_dollars(model: Any, amount: float, currency: str) -> float:
    """``amount`` of ``currency`` in dollars at this month's rate."""
    if not model.multi_currency or currency == US_TAX_CURRENCY:
        return amount
    return model.fx.convert(amount, currency, US_TAX_CURRENCY)


def from_dollars(model: Any, amount: float, currency: str) -> float:
    """``amount`` dollars in ``currency`` at this month's rate."""
    if not model.multi_currency or currency == US_TAX_CURRENCY:
        return amount
    return model.fx.convert(amount, US_TAX_CURRENCY, currency)


def contributed_iras(person: "Person", kind: str) -> "list[Any]":
    """The IRAs (``"traditional"`` or ``"roth"``) that ``person`` contributed to this year, whoever has them now."""
    registries = person.model.registries
    accounts = registries.traditional_iras if kind == "traditional" else registries.roth_iras
    held = accounts.get_all_items() if person.is_deceased else accounts.get_items(person)
    return [account for account in held if account.contributions_of(person) > 0]


def money_of(ira: Any) -> Any:
    """The account that has the money of ``ira`` now: the inherited one after it passed to an heir other than the
    spouse, else itself."""
    return ira if ira.passed_to is None else ira.passed_to


def own_iras(person: "Person") -> "list[Any]":
    """The traditional IRAs of ``person`` without those somebody other than a spouse left them, now empty: the inherited
    account that has the money has a Form 8606 of its own."""
    return [ira for ira in person.traditional_iras if not ira.left_to_heir]


def add_basis(ira: Any, amount: float) -> None:
    """Add ``amount`` (dollars) of nondeductible contributions to the basis in ``ira``, or in the inherited account that has
    its money. What was paid out to an heir at once is so much less income of theirs. A negative amount takes it off."""
    if ira.paid_out is None:
        money_of(ira).form_8606.contribute(from_dollars(ira.model, amount, ira.currency))
        return
    heir, entry = ira.paid_out
    amount = min(from_dollars(ira.model, amount, entry.currency or ira.currency), entry.amount)
    entry.amount -= amount
    currency = entry.currency if ira.model.multi_currency else None
    heir.income.add_memo(OTHER_UNTAXED_DISTRIBUTIONS, amount, currency=currency)
    heir.income.touch()


def add_nondeductible(person: "Person", amount: float) -> None:
    """Record ``amount`` dollars of ``person``'s traditional IRA contributions of the year as nondeductible (Form 8606 line 1):
    basis in the IRAs they went to, or in whatever has their money, and in what a spouse had who took them over and died this
    year too. The basis of somebody who died is divided among their IRAs by value (:meth:`IRAsAtDeath.share_of`)."""
    from .profile import us_profile

    record = us_profile(person).ira_year
    remaining = amount
    if record.at_death is not None and sum(record.at_death.values) > 0:
        for ira in record.at_death.iras:
            add_basis(ira, amount * record.at_death.share_of([ira]))
        remaining = 0.0
    for ira in contributed_iras(person, "traditional"):
        take = min(remaining, in_dollars(ira.model, ira.contributions_of(person), ira.currency))
        if take > 0:
            add_basis(ira, take)
            remaining -= take
    if record.at_death is not None:
        for later in _with_later_owners(person, record.at_death.iras):
            later.basis += amount
    record.nondeductible += amount


def return_basis(iras: "list[Any]", amount: float, year: int) -> None:
    """Take ``amount`` (dollars) off the nondeductible basis in ``iras``, in proportion to each one's, as recovered in
    ``year``; a negative amount gives it back."""
    if not iras:
        return
    model = iras[0].model
    held = [in_dollars(model, _basis_of(ira), ira.currency) for ira in iras]
    total = sum(held)
    if total <= 0 and amount > 0:
        return
    if total <= _NOTHING and amount <= 0:
        # It goes back to where it was recovered this year, or without that to the first with money left in it.
        held = [in_dollars(model, ira.form_8606.recovered.get(year, 0.0), ira.currency) for ira in iras]
        total = sum(held)
        if total <= 0:
            chosen = next((ira for ira in iras if money_of(ira).balance > 0), iras[0])
            held = [float(ira is chosen) for ira in iras]
            total = 1.0
    for ira, basis in zip(iras, held, strict=True):
        if basis <= 0:
            continue
        part = from_dollars(model, amount * basis / total, ira.currency)
        holder = money_of(ira)
        if holder is ira:
            ira.form_8606.recover(part, year)
        else:
            part = min(part, holder.form_8606.amount)
            holder.form_8606.amount -= part
            ira.form_8606.recovered[year] = ira.form_8606.recovered.get(year, 0.0) + part


def _basis_of(ira: Any) -> float:
    return money_of(ira).form_8606.amount


@dataclass(eq=False)
class IRADistribution:
    """One distribution from a person's traditional IRAs, or one conversion of their money to a Roth IRA."""

    person: "Person"
    #: What came out, in :attr:`currency` (the IRA's).
    amount: float
    currency: str
    #: The source of its income entry: ``"ira"``, ``"rmd"``, ``"roth_conversion"``, ...
    source: str
    #: The ledger memo that takes the untaxed part.
    memo: str
    #: The IRA it came from, None for a conversion.
    origin: Any = None
    #: The rate (a fraction) of the additional tax on the taxable part.
    penalty_rate: float = 0.0
    #: The part of :attr:`amount` that recovers basis, as the income ledger has it.
    untaxed: float = 0.0
    #: The month it was made in.
    month: int = 0
    #: Its entry on the income ledger, None while nothing of it is taxed.
    entry: IncomeEntry | None = None
    #: A conversion's lot in the Roth IRA, and the ledger entries that moved it (their ``seq``).
    lot: Any = None
    transfers: "set[int]" = field(default_factory=set)

    @property
    def income(self) -> float:
        """The taxable part of it on the U.S. return, in dollars."""
        return 0.0 if self.entry is None else self.entry.amount_in(US_TAX_CURRENCY, self.person.model.fx)

    def book(self, untaxed: float) -> None:
        """Post it to the owner's income ledger with ``untaxed`` of it recovering basis, and note it for the year end. The
        caller posts the additional tax."""
        from .profile import us_profile

        model = self.person.model
        recovered = in_dollars(model, untaxed, self.currency)
        if untaxed > 0:
            return_basis(own_iras(self.person), recovered, model.year)
        self.post(untaxed)
        year = us_profile(self.person).ira_year
        year.distributions.append(self)
        year.recovered += recovered

    def post(self, untaxed: float) -> None:
        """Post it to the owner's income ledger with ``untaxed`` of it recovering basis."""
        self.month = self.person.model.month
        if untaxed > 0:
            self._add_memo(untaxed)
        self.untaxed = untaxed
        taxable = self.amount - untaxed
        if taxable > 0:
            self._enter(taxable)

    def _add_memo(self, amount: float) -> None:
        currency = self.currency if self.person.model.multi_currency else None
        self.person.income.add_memo(self.memo, amount, currency=currency)

    def _enter(self, taxable: float) -> None:
        income = self.person.income
        currency = self.currency if self.origin is None else None
        income.add(IncomeType.PRETAX_DISTRIBUTION, taxable, source=self.source, origin=self.origin, currency=currency)
        self.entry = income.entries[-1]
        self.entry.month = self.month

    def tax(self, untaxed: float) -> None:
        """Figure it again with ``untaxed`` of it recovering basis: its income in the month it was made, the additional
        tax, and what the Roth IRA remembers of a conversion. The basis itself stays as it is."""
        change = untaxed - self.untaxed
        taxable = self.amount - untaxed
        booked = 0.0 if self.entry is None else self.entry.amount
        if abs(change) < _NOTHING and abs(taxable - booked) < _NOTHING:
            return
        income = self.person.income
        before, self.untaxed = self.untaxed, untaxed
        self._add_memo(untaxed - before)
        if self.entry is not None:
            self.entry.amount = taxable
        elif taxable > 0:
            self._enter(taxable)
        if self.penalty_rate:
            _add_penalty(income, "early_withdrawal", (taxable - booked) * self.penalty_rate)
        if self.lot is not None:
            self._tax_lot(taxable / self.amount if self.amount > 0 else 0.0)
        income.touch()

    def _tax_lot(self, share: float) -> None:
        """Set the taxed ``share`` of the conversion in the Roth IRA, and of what was drawn from it with the additional
        tax."""
        lot, income = self.lot, self.person.income
        if lot.drawn_early > 0 and income.penalties_by_source.get(RECAPTURE_SOURCE, 0.0) > 0:
            rate = self.person.model.config.retirement.early_withdrawal_penalty_rate / 100
            _add_penalty(income, RECAPTURE_SOURCE, lot.drawn_early * (share - lot.taxed_share) * rate)
        lot.taxed_share = share
        lot.taxable = lot.amount * share

    def shrink(self, amount: float) -> None:
        """Count ``amount`` of a conversion as never made: the contribution it was is returned. The Roth IRA's lot loses it
        too."""
        kept = 1 - amount / self.amount
        self.lot.amount = max(0.0, self.lot.amount - amount)
        self.lot.taxable = self.lot.amount * self.lot.taxed_share
        self.amount -= amount
        self.tax(self.untaxed * kept)


def _add_penalty(income: Any, source: str, amount: float) -> None:
    """Add ``amount``, or take a negative one off, the additional tax ``income`` has from ``source``."""
    total = income.penalties_by_source.get(source, 0.0) + amount
    if total > _NOTHING:
        income.penalties_by_source[source] = total
    else:
        income.penalties_by_source.pop(source, None)


@dataclass
class IRAsAtDeath:
    """The traditional IRAs of somebody who died, as they were at the death."""

    iras: "list[Any]"
    #: What they were worth together, and the nondeductible basis in them, in dollars.
    value: float
    basis: float
    #: The position of the death in the model's money ledger.
    seq: int
    #: What each of them was worth, in dollars.
    values: "list[float]"
    #: Whether the year-end adjustments of the last return were made ahead of its turn, for the returns of whoever has the
    #: IRAs now (:func:`~life_model.countries.us.tax.household.post_year_end_adjustments`).
    adjusted: bool = False

    def share_of(self, iras: Iterable[Any]) -> float:
        """The part of what the year adds to the basis that is ``iras``': by their value, as the basis itself is divided at the
        death (:func:`~life_model.countries.us.person_rules.divide_ira_basis`)."""
        chosen, whole = {id(ira) for ira in iras}, sum(self.values)
        if len(self.iras) < 2 or whole <= 0:
            return float(any(id(ira) in chosen for ira in self.iras))
        return sum(value for ira, value in zip(self.iras, self.values, strict=True) if id(ira) in chosen) / whole


@dataclass(eq=False)
class InheritedIRAYear:
    """The year of the pre-tax accounts one person inherited from another, not the spouse: a Form 8606 of their own, in the
    accounts' currency. The basis at the start of the year over the value of the accounts at the year end with the year's
    distributions is the share of each of them that is not taxed, as for the owner's own IRAs."""

    #: The accounts that held the money this year, with those that ended in it.
    accounts: "list[Any]" = field(default_factory=list)
    distributions: list[IRADistribution] = field(default_factory=list)
    #: What the distributions have recovered of the basis.
    recovered: float = 0.0
    #: The part of it that came off each account, by its ``id``. What an earlier holder's form took off it is not in it.
    from_each: "dict[int, float]" = field(default_factory=dict)
    #: What the accounts were worth at the death of the heir, None for the living.
    value_at_death: float | None = None

    @property
    def basis(self) -> float:
        """The basis at the start of the year (line 2), as long as a later holder's form has recovered nothing."""
        return sum(account.basis for account in self.accounts) + self.recovered

    @property
    def value(self) -> float:
        """What the accounts are worth, or were at the heir's death (line 6)."""
        if self.value_at_death is not None:
            return self.value_at_death
        return sum(account.balance for account in self.accounts)

    def hold(self, accounts: "list[Any]") -> None:
        """Count ``accounts`` among those of the form."""
        self.accounts += [account for account in accounts if not any(account is known for known in self.accounts)]

    def book(self, distribution: IRADistribution, untaxed: float) -> None:
        """Post ``distribution`` from one of the accounts with ``untaxed`` of it recovering basis, until :meth:`figure`."""
        distribution.post(untaxed)
        self.distributions.append(distribution)
        self._recover(untaxed)

    def figure(self) -> None:
        """Tax the distributions by the form as the accounts stand now, and take what they recover off the basis."""
        out = sum(distribution.amount for distribution in self.distributions)
        if out <= 0:
            return
        share = min(1.0, self.basis / (self.value + out))
        for distribution in self.distributions:
            distribution.tax(distribution.amount * share)
        change = min(self.basis, sum(distribution.untaxed for distribution in self.distributions)) - self.recovered
        if abs(change) >= _NOTHING:
            self._recover(change)

    def give_back(self) -> None:
        """Put what the distributions have recovered back into the accounts, until :meth:`figure`."""
        self._recover(-self.recovered)

    def _recover(self, amount: float) -> None:
        """Take ``amount`` off the basis of the accounts, in proportion to each one's; a negative amount goes back where this
        form took it."""
        if amount == 0:
            return
        year = self.accounts[0].model.year
        if amount > 0:
            held = [account.basis for account in self.accounts]
        else:
            held = [self.from_each.get(id(account), 0.0) for account in self.accounts]
        total = sum(held)
        if total > 0:
            for account, part in zip(self.accounts, held, strict=True):
                before = account.basis
                account.form_8606.recover(amount * part / total, year)
                self.from_each[id(account)] = self.from_each.get(id(account), 0.0) + before - account.basis
            self.recovered += amount


class ReturnedContribution(NamedTuple):
    """A contribution returned in the month ``period`` (the model's), with its net income. ``seq``: the position in the money
    ledger after its entries."""

    period: int
    amount: float
    income: float
    seq: int = 0


@dataclass(eq=False)
class IRAYear:
    """What a person's U.S. record notes of the year in their IRAs (``USProfile.ira_year``)."""

    #: The year's distributions and conversions from the person's traditional IRAs, in order.
    distributions: list[IRADistribution] = field(default_factory=list)
    #: What they have recovered of the basis in the IRAs, in dollars.
    recovered: float = 0.0
    #: The year's nondeductible contributions added to the basis (Form 8606 line 1), in dollars.
    nondeductible: float = 0.0
    #: The income entries of the year's gifts straight from the IRAs to charities: each has the gift as its gross, and what
    #: is taxed of it as its amount.
    gifts: list[IncomeEntry] = field(default_factory=list)
    #: The year's contributions that the return deducts, when the person attains 70½ by its end, in dollars. None before
    #: the year end.
    deducted_after_70_half: float | None = None
    #: What of the year's contributions was returned, by IRA (``unique_id``).
    returned: "dict[int, list[ReturnedContribution]]" = field(default_factory=dict)
    #: The person's traditional IRAs at their death, None for the living.
    at_death: IRAsAtDeath | None = None
    #: The pre-tax accounts the person inherited, by whom from and their currency.
    inherited: "dict[tuple[str, str], InheritedIRAYear]" = field(default_factory=dict)

    def figure_inherited(self, person: "Person") -> None:
        """Figure the forms of what ``person`` inherited (:meth:`InheritedIRAYear.figure`), each with every account they have from
        the same owner now: one that came to them in the year, from a late spouse who had inherited it too, pays its share of
        the basis also when nothing was drawn since."""
        held = person.model.registries.inherited_pretax_accounts.get_items(person)
        for (left_by, currency), form in self.inherited.items():
            form.hold([a for a in held if (a.decedent_name, a.currency) == (left_by, currency)])
            form.figure()

    def note_death(self, person: "Person") -> None:
        """Keep the traditional IRAs of ``person``, who is dying, and what they inherited, which passes on as it is, as they
        are now."""
        self.figure_inherited(person)
        for inherited in self.inherited.values():
            inherited.value_at_death = inherited.value
            for account in inherited.accounts:
                account.left_by.append(person)
        iras = own_iras(person)
        basis = sum(in_dollars(ira.model, ira.nondeductible_basis, ira.currency) for ira in iras)
        values = [in_dollars(ira.model, ira.balance, ira.currency) for ira in iras]
        self.at_death = IRAsAtDeath(iras, sum(values), basis, len(person.model.ledger.entries), values)


def _value(iras: "list[Any]") -> float:
    return sum(in_dollars(ira.model, ira.balance, ira.currency) for ira in iras)


class Form8606:
    """Part I of one person's Form 8606 in dollars: for the current year, or the one of which ``record`` is the note."""

    def __init__(self, person: "Person", record: IRAYear | None = None):
        from .profile import us_profile

        self.person = person
        self.record = us_profile(person).ira_year if record is None else record
        #: What the form of a late spouse, whose IRAs the person has, will still add to the basis in them, in dollars: for a
        #: year that is being figured and changes no account (:meth:`leaves`).
        self.arriving = 0.0

    @property
    def distributed(self) -> float:
        """The year's distributions and conversions (lines 7 and 8)."""
        model = self.person.model
        return sum(in_dollars(model, d.amount, d.currency) for d in self.record.distributions)

    @property
    def given(self) -> float:
        """The year's gifts straight from the IRAs to charities, in dollars."""
        return sum(self._gross(entry) for entry in self.record.gifts)

    def _gross(self, gift: IncomeEntry) -> float:
        return gift.amount_in(US_TAX_CURRENCY, self.person.model.fx, field="gross")

    @property
    def iras(self) -> "list[Any]":
        """The person's traditional IRAs: at the death, for somebody who died."""
        return own_iras(self.person) if self.record.at_death is None else self.record.at_death.iras

    @property
    def value(self) -> float:
        """The value of all the traditional IRAs at the year end (line 6), or at the person's death."""
        return (
            _value(self.person.traditional_iras)
            if self.record.at_death is None
            else max(0.0, self.record.at_death.value)
        )

    @property
    def basis(self) -> float:
        """The basis before the year's distributions, with the nondeductible contributions noted so far (line 3)."""
        if self.record.at_death is None:
            model = self.person.model
            left = sum(in_dollars(model, i.nondeductible_basis, i.currency) for i in self.iras)
        else:
            left = self.record.at_death.basis + self.record.nondeductible
        return left + self.record.recovered + self.arriving

    def _given_from_basis(self, basis: float, to_come: float = 0.0) -> float:
        """The part of the gifts to charities (:attr:`given`) that is no qualified charitable distribution: what is over the
        taxable amount had all the IRAs been distributed in the year (IRC §408(d)(8)(B), last sentence, and (D))."""
        given = self.given
        if given <= 0 or basis <= 0:
            return 0.0
        taxable = max(0.0, self.value + self.distributed + given + to_come - basis)
        return max(0.0, given - taxable)

    def _untaxed(self, basis: float, more: float = 0.0, to_come: float = 0.0) -> float:
        """The part of :attr:`distributed`, with a conversion of ``more`` still to come, that a ``basis`` makes untaxed
        (lines 10 to 13). ``to_come``: contributions that the IRAs do not have yet. A gift that is no qualified charitable
        distribution is one of the distributions of line 7; there is one only when nothing else is taxed either."""
        out = self.distributed
        whole = self.value + out + to_come + self._given_from_basis(basis, to_come)
        return (out + more) * min(1.0, basis / whole) if whole > 0 else 0.0

    def _untaxed_by_the_worksheet(self, basis: float, more: float = 0.0, to_come: float = 0.0) -> float:
        """:meth:`_untaxed` by Pub. 590-B, Worksheet 1-1, whose distributions (line 5), unlike those of Form 8606 (line 7),
        include the qualified charitable ones. Those come out of what would be taxed (IRC §408(d)(8)(D)), so the untaxed
        part (line 8) is all in the others."""
        given = self.given
        out = self.distributed
        whole = self.value + out + to_come + given
        return min(out + more, (out + more + given) * min(1.0, basis / whole)) if whole > 0 else 0.0

    def untaxed(
        self,
        *,
        contributed: float | None = None,
        nondeductible: float | None = None,
        more: float = 0.0,
        to_come: float = 0.0,
    ) -> float:
        """The untaxed part of the year's distributions by the form, as :meth:`figure` posts it: also with other
        ``nondeductible`` contributions than those noted, and with a conversion of ``more`` and, among those
        ``contributed``, contributions of ``to_come`` still to come."""
        noted = self.record.nondeductible
        nondeductible = noted if nondeductible is None else nondeductible
        before = self.basis - noted
        untaxed = self._untaxed(before + nondeductible, more, to_come)
        if contributed is not None and nondeductible > 0:
            worksheet = self._untaxed_by_the_worksheet(before + contributed, more, to_come)
            untaxed = worksheet if before + nondeductible >= worksheet else untaxed
        return untaxed

    def figure(self, *, contributed: float | None = None) -> None:
        """Tax the year's distributions by the form, on the income ledger and in the Roth IRAs.

        ``contributed``: the year's contributions, deductible or not, when their deduction depends on the income. With some
        of them nondeductible the untaxed part is then that of Pub. 590-B, Worksheet 1-1, which counts them all as basis
        (line 8), unless the form's basis is less: then it is the form's."""
        if self.record.distributions:
            self._tax(self.untaxed(contributed=contributed))

    def untaxed_before_the_deduction(self, contributed: float, more: float = 0.0, to_come: float = 0.0) -> float:
        """The untaxed part of the year's distributions as the income that limits the deduction counts them: with all of the
        year's contributions, ``contributed``, as basis (Pub. 590-B, Worksheet 1-1). See :meth:`untaxed`."""
        return self._untaxed_by_the_worksheet(self.basis - self.record.nondeductible + contributed, more, to_come)

    def figure_before_the_deduction(self, contributed: float) -> None:
        """Tax the year's distributions as :meth:`untaxed_before_the_deduction` has them."""
        self._tax(self.untaxed_before_the_deduction(contributed))

    def _tax(self, untaxed: float) -> None:
        out = self.distributed
        for distribution in self.record.distributions:
            distribution.tax(distribution.amount * (untaxed / out) if out > 0 else 0.0)

    def tax_gifts(self, deducted: float = 0.0, *, nondeductible: float | None = None, to_come: float = 0.0) -> None:
        """Tax what the contributions deducted since the age of 70½ offset of the year's qualified charitable distributions
        (IRC §408(d)(8)(A); Pub. 590-B, Appendix D): those of earlier years that have not offset any yet, and ``deducted``
        this year. Only the income ledger changes. ``nondeductible`` and ``to_come``: see :meth:`untaxed`."""
        from .profile import us_profile

        if not self.record.gifts:
            return
        noted = self.record.nondeductible
        basis = self.basis - noted + (noted if nondeductible is None else nondeductible)
        from_basis = self._given_from_basis(basis, to_come)
        left = min(self.given - from_basis, us_profile(self.person).deducted_after_70_half + deducted)
        self.person.income.memos[GIFTS_FROM_BASIS] = from_basis
        for entry in self.record.gifts:
            gross = self._gross(entry)
            taxed = min(left, gross)
            entry.amount = taxed if gross == entry.gross else entry.gross * taxed / gross
            left -= taxed
        self.person.income.touch()

    @property
    def gifts_taxed(self) -> float:
        """What the ledger has as taxed of the gifts to charities, in dollars."""
        return sum(entry.amount_in(US_TAX_CURRENCY, self.person.model.fx) for entry in self.record.gifts)

    def finish(self) -> None:
        """Take what the distributions, as they are taxed now, and the gifts to charities recover off the basis in the IRAs
        (line 14)."""
        model = self.person.model
        basis = self.basis
        untaxed = sum(in_dollars(model, d.untaxed, d.currency) for d in self.record.distributions)
        self._recover(self._recovered_by(untaxed, basis))

    def leaves(self, untaxed: float, nondeductible: float | None = None) -> float:
        """How much more basis than now the IRAs have once the distributions, with ``untaxed`` not taxed, are posted
        (:meth:`finish`) and ``nondeductible`` contributions are recorded, in place of those noted."""
        noted = self.record.nondeductible
        basis = self.basis - noted + (noted if nondeductible is None else nondeductible)
        return basis - self._recovered_by(untaxed, basis) - (self.basis - self.record.recovered)

    def _recovered_by(self, untaxed: float, basis: float) -> float:
        """What distributions with ``untaxed`` not taxed, and the gifts to charities, recover of a ``basis``: at most all of
        it, which distributions that are each right to half a cent (:meth:`IRADistribution.tax`) can be over together."""
        return min(untaxed + self._given_from_basis(basis), max(0.0, basis))

    def give_back(self) -> None:
        """Put what the distributions have recovered back into the IRAs, until :meth:`finish`."""
        self._recover(0.0)

    def _recover(self, recovered: float) -> None:
        """Have the basis in the IRAs less by what the distributions recover, ``recovered``."""
        change = recovered - self.record.recovered
        if abs(change) < _NOTHING:
            return
        year, death = self.person.model.year, self.record.at_death
        if death is None:
            return_basis(self.iras, change, year)
        else:
            death.basis -= change
            for later in _with_later_owners(self.person, death.iras):
                later.basis -= change
            paid_out = next((ira for ira in death.iras if ira.paid_out is not None), None)
            if paid_out is None:
                # Off the basis in these first; the rest is in the others of a surviving spouse.
                left = sum(in_dollars(ira.model, _basis_of(ira), ira.currency) for ira in death.iras)
                return_basis(death.iras, min(change, left), year)
                if change > left:
                    return_basis(_others_of_the_spouse(self.person, death.iras), change - left, year)
            else:
                add_basis(paid_out, -change)
        self.record.recovered = recovered

    def make_way(self) -> None:
        """Give back what whoever had the IRAs of this person, who died, or the accounts they inherited, has recovered of
        their basis since. Their forms come after this one, with what it leaves."""
        from .profile import us_profile

        assert self.record.at_death is not None
        year, person = self.person.model.year, self.person
        iras = self.record.at_death.iras
        survivors = [ira.person for ira in iras if not ira.left_to_heir and not ira.person.is_deceased]
        for owner in dict.fromkeys([*later_owners(person, iras), *survivors]):
            if year not in us_profile(owner).tax_returns:
                Form8606(owner).give_back()
        passed = [ira.passed_to for ira in self.record.at_death.iras if ira.passed_to is not None]
        for account in [*passed, *(account for form in self.record.inherited.values() for account in form.accounts)]:
            holders = [*account.left_by, account.person]
            later = holders[holders.index(person) + 1 :] if person in holders else holders
            for holder in later:
                if year in us_profile(holder).tax_returns:
                    continue  # a form that is closed
                for inherited in us_profile(holder).ira_year.inherited.values():
                    if any(held is account for held in inherited.accounts):
                        inherited.give_back()


def in_order_of_their_forms(people: "Iterable[Person]") -> "list[Person]":
    """``people`` in the order in which their Forms 8606 are figured: those who died first, by when they did, and the living
    last, since whoever has somebody's IRAs, or an account they inherited, has the basis that their form leaves. Everything
    that figures, finishes or adds to the forms of several people goes through them in this order."""

    def turn(person: "Person") -> int:
        dead = person.model.deceased_people
        # Somebody who leaves nobody to inherit is not on that list yet when their last return is figured: they are the last.
        return dead.index(person) if person in dead else len(dead) + (not person.is_deceased)

    return sorted(people, key=turn)


def later_owners(person: "Person", iras: "list[Any]") -> "list[Person]":
    """Whoever had ``iras``, ``person``'s at their death, after them and died this year too: the spouse."""
    from .profile import us_profile

    if not person.is_deceased:
        return []
    mine, year = {id(ira) for ira in iras}, person.model.year
    dying = {ira.person for ira in iras if ira.person.is_deceased}
    died = [p for p in person.model.deceased_people if p.death_period[0] == year]
    order = in_order_of_their_forms({*died, *dying, person})
    late = order[order.index(person) + 1 :]
    deaths = [(p, us_profile(p).ira_year.at_death) for p in late]
    return [p for p, death in deaths if death is not None and any(id(ira) in mine for ira in death.iras)]


def _with_later_owners(person: "Person", iras: "list[Any]") -> "list[IRAsAtDeath]":
    """What was noted of the IRAs of the :func:`later_owners` at their deaths."""
    from .profile import us_profile

    return [us_profile(owner).ira_year.at_death for owner in later_owners(person, iras)]  # type: ignore[misc]


def _others_of_the_spouse(person: "Person", iras: "list[Any]") -> "list[Any]":
    """The other IRAs of the surviving spouse who got ``iras``, ``person``'s at their death: their basis is in one form. Those
    at the spouse's own death, when they died this year too."""
    later = _with_later_owners(person, iras)
    if later:
        held = later[-1].iras
    else:
        spouse = next((ira.person for ira in iras if not ira.left_to_heir), None)
        held = [] if spouse is None else own_iras(spouse)
    known = {id(ira) for ira in iras}
    return [ira for ira in held if id(ira) not in known]
