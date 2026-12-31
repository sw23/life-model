# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How a tax system treats another country's account kinds: :func:`foreign_treatment`.

A system asked for its treatment of a foreign kind (``TaxSystem.treatment``) answers, in order:

1. its own rule for the kind, when it has one;
2. otherwise, when the treaty between the two countries recognizes the kind's ``account_class`` for this country
   (:attr:`~life_model.countries.treaties.Treaty.deferral_recognition`, with the owner's election when the
   recognition needs one), a deferred treatment (:data:`TREATY_DEFERRED`: growth not taxed, withdrawals of
   earnings ordinary income);
3. otherwise its :class:`ForeignAccountDefault`, when it declares one: growth taxed each year, and withdrawals of
   the already-taxed amounts free.

:func:`annual_growth` is the year's growth of an account a system taxes under its default. The validator warns
``foreign_account_default_treatment`` once per kind a system treats by its default
(``TaxSystemDefaults.treatment_source``).

**Withdrawals.** A withdrawal books its income by the kind's own country's treatment. A system whose treatment of
the kind taxes a withdrawal's contributions or earnings differently (a treaty's deferral of a kind its country
leaves tax-free, or a default that leaves withdrawals free) books it by its own treatment instead:
:func:`withdrawal_entries` gives the kinds whose booked entries the system sets aside and the entries its own
treatment books from the year's withdrawals (``RegisteredAccount.distributions``). A withdrawal the waterfall is
still sizing is booked the same way: its hypothetical entries carry the :class:`ProspectiveWithdrawal` as their
``origin``, and :func:`prospective_entries_for` gives a system those entries as it would book them.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from ..tax.income import IncomeEntry, IncomeType
from ..tax_system import CAPITAL_GAIN, EXEMPT, ORDINARY, AccountTreatment, WithdrawalTax

__all__ = [
    "TREATY_DEFERRED",
    "ForeignAccountDefault",
    "ProspectiveWithdrawal",
    "accounts_of_the_year",
    "annual_growth",
    "foreign_treatment",
    "prospective_entries_for",
    "prospective_entries_of",
    "withdrawal_entries",
]

#: The withdrawal of an account a treaty makes deferred: the contributions come out free, the earnings as income.
TREATY_DEFERRED = WithdrawalTax(basis=EXEMPT, earnings=ORDINARY)
_FREE = WithdrawalTax(basis=EXEMPT, earnings=EXEMPT)


@dataclass(frozen=True)
class ForeignAccountDefault:
    """A system's treatment of a foreign account it has no rule for and no treaty recognizes: growth taxed each year
    as ordinary income, withdrawals free (a taxable account in the waterfall)."""

    def treatment(self, system: str, kind: Any) -> AccountTreatment:
        return AccountTreatment(
            system,
            kind.code,
            ("taxable",),
            contribution_deductible=False,
            growth_taxed_annually=True,
            withdrawal=_FREE,
        )


def _treaty_deferred(system: str, kind: Any) -> AccountTreatment:
    return AccountTreatment(
        system,
        kind.code,
        ("tax_deferred",),
        contribution_deductible=False,
        growth_taxed_annually=False,
        withdrawal=TREATY_DEFERRED,
    )


def foreign_treatment(
    system: str, kind: Any, person: Any, own: "AccountTreatment | None", default: "ForeignAccountDefault | None"
) -> "tuple[AccountTreatment | None, str | None]":
    """System ``system``'s treatment of ``kind`` for ``person`` and where it comes from (``"own"``, ``"treaty"``,
    ``"default"``, or None with no view): ``own`` (the system's own rule, or None), the treaty's recognition, then
    ``default``. A kind of the system's own country is only its own rule."""
    if own is not None:
        return own, "own"
    if kind.country == system:
        return None, None
    from ..countries.treaties import treaty_for

    treaty = treaty_for(system, kind.country)
    account_class = getattr(kind, "account_class", None)
    if treaty is not None and account_class is not None:
        for recognition in treaty.recognized(system):
            if recognition.account_class != account_class:
                continue
            if recognition.requires_election is not None and not _elected(person, system, recognition):
                continue
            return _treaty_deferred(system, kind), "treaty"
    if default is not None:
        return default.treatment(system, kind), "default"
    return None, None


def _elected(person: Any, system: str, recognition: Any) -> bool:
    profiles = getattr(person, "profiles", None)
    profile = profiles.get(system) if profiles is not None else None
    return bool(profile is not None and profile.election(recognition.requires_election, person.model.year))


def accounts_of_the_year(person: Any) -> list:
    """``person``'s registered accounts, with those that ended at their death this year."""
    registries = person.model.registries
    return [
        *registries.registered_accounts.get_items(person),
        *registries.ended_registered_accounts.get_items(person),
    ]


def annual_growth(account: Any) -> float:
    """The account's growth so far this year: its balance less its balance at the year's start (its opening balance,
    for an account opened during the year), plus the year's withdrawals, less the year's contributions and net
    transfers in (in the account's currency)."""
    start = getattr(account, "balance_at_year_start", account.balance)
    growth = account.balance - start + account.withdrawals_ytd - account.contributions_ytd
    transferred = getattr(account, "transferred_ytd", 0.0)
    return growth - transferred if transferred else growth


#: The income type a withdrawal's part is booked as, by how it is taxed (an exempt part books nothing).
_INCOME_TYPES = {ORDINARY: IncomeType.PRETAX_DISTRIBUTION, CAPITAL_GAIN: IncomeType.LONG_TERM_CAPITAL_GAIN}
_PERIODIC = {"payment": "periodic"}
_LUMP_SUM = {"payment": "lump_sum"}


def _withdrawal_taxes(treatment: "AccountTreatment | None", person: Any, year: int) -> tuple[str, str]:
    """How a treatment taxes a withdrawal's contributions and its earnings (no treatment: neither)."""
    if treatment is None:
        return EXEMPT, EXEMPT
    return treatment.withdrawal.basis, treatment.withdrawal.earnings_tax(person, year)


@dataclass(frozen=True, eq=False)
class ProspectiveWithdrawal:
    """A withdrawal the waterfall is sizing: from ``account``, ``amount`` (in its currency), of which ``basis`` comes
    out of contributions and ``withheld`` is the tax withheld from it at payment. The ``origin`` of the hypothetical
    entries it would book."""

    account: Any
    amount: float
    basis: float
    withheld: float = 0.0

    @property
    def earnings(self) -> float:
        """The part of the withdrawal beyond its contributions."""
        return self.amount - self.basis


@dataclass(frozen=True)
class ProspectiveSale:
    """A sale the waterfall is sizing from ``person``'s brokerage accounts, to bring ``amount`` into their bank (in the bank's
    currency): the ``origin`` of the hypothetical long-term gain entry that has the engine's gain on it (the short-term one
    follows it)."""

    person: Any
    amount: float
    #: The accounts the sale takes, in order, each with the most to take from it (None: all of the person's).
    accounts: "list[tuple[Any, float]] | None" = None
    #: Whether ``accounts`` has just what is sold from each.
    exact: bool = False

    def parts(self) -> "list[tuple[Any, float]]":
        """``(account, amount)`` as the sale takes them (``Person.withdraw_from_brokerage_accounts``), each in the account's
        currency: in a multi-currency model the accounts in the bank's currency come first, and any other gives what converts
        into the money still wanted."""
        person, model = self.person, self.person.model
        if self.exact:
            return list(self.accounts or ())
        ledger, bank = model.ledger, person.cash_destination
        limits = self.accounts
        if limits is None:
            limits = [(account, account.balance) for account in person.brokerage_accounts]
        converting = model.multi_currency
        if converting:
            home = ledger.currency_of(bank)
            limits = sorted(limits, key=lambda one: (ledger.currency_of(one[0]) or home) != home)
        parts, remaining = [], self.amount
        for account, most in limits:
            if remaining <= 0:
                break
            take = min(ledger.source_amount_for(remaining, account, bank) if converting else remaining, most)
            if take > 0:
                parts.append((account, take))
                remaining -= ledger.received_for(take, account, bank) if converting else take
        return parts


def _sales_as_booked(system: Any, entries: Any) -> Any:
    """The hypothetical ``entries`` with the gains on a :class:`ProspectiveSale` from ``system``'s own record of basis
    (:meth:`~life_model.tax_system.TaxSystem.prospective_gain`), each owner of an account with their share, in place of the
    engine's; ``entries`` itself when nothing is replaced."""
    if not getattr(system, "keeps_basis", False):
        return entries
    out: list = []
    sold: set[int] = set()
    for member, entry in entries:
        if isinstance(entry.origin, ProspectiveSale):
            gains = [(account, system.prospective_gain(account, amount)) for account, amount in entry.origin.parts()]
            if all(gain is not None for _, gain in gains):
                sold.add(id(member))
                out += [
                    (who, IncomeEntry(entry.income_type, gain * share, currency=system.currency))
                    for account, gain in gains
                    for who, share in account.income_owners()
                ]
                continue
        elif id(member) in sold and entry.income_type is IncomeType.SHORT_TERM_CAPITAL_GAIN:
            continue
        out.append((member, entry))
    return out if sold else entries


def prospective_entries_for(system: Any, entries: Any) -> Any:
    """The hypothetical ``(person, IncomeEntry)`` pairs ``entries`` as ``system`` books them: a prospective withdrawal
    (an entry whose ``origin`` is a :class:`ProspectiveWithdrawal`) from another country's kind that the system taxes
    differently from the kind's own country is booked by the system's own treatment, one entry per taxed part, in
    place of the entries the kind's country books (:func:`withdrawal_entries`' rule). ``entries`` itself when nothing
    changes. The gain on a prospective sale is the system's own where it keeps a record of basis
    (:func:`_sales_as_booked`)."""
    entries = _sales_as_booked(system, entries)
    if not any(isinstance(entry.origin, ProspectiveWithdrawal) for _, entry in entries):
        return entries
    from ..countries import get_country

    out: list = []
    done: set[int] = set()
    changed = False
    for member, entry in entries:
        withdrawal = entry.origin
        if not isinstance(withdrawal, ProspectiveWithdrawal):
            out.append((member, entry))
            continue
        account = withdrawal.account
        kind = account.kind
        person = account.person
        year = person.model.year
        own = None
        if kind.country != system.country:
            try:
                own = system.treatment(kind, person, year)
            except NotImplementedError:
                own = None
        if own is None:
            out.append((member, entry))
            continue
        home = get_country(kind.country).tax_system
        taxes = _withdrawal_taxes(own, person, year)
        if taxes == _withdrawal_taxes(None if home is None else home.treatment(kind, person, year), person, year):
            out.append((member, entry))
            continue
        changed = True
        if id(withdrawal) in done:
            continue
        done.add(id(withdrawal))
        parts: dict[str, float] = {}
        for tax, part in zip(taxes, (withdrawal.basis, withdrawal.earnings), strict=True):
            if part > 0 and tax in _INCOME_TYPES:
                parts[tax] = parts.get(tax, 0.0) + part
        for tax, part in parts.items():
            out.append(
                (
                    person,
                    IncomeEntry(
                        _INCOME_TYPES[tax],
                        part,
                        source=kind.code,
                        currency=account.currency,
                        source_country=account.jurisdiction.country,
                        attributes=_LUMP_SUM,
                        origin=withdrawal,
                    ),
                )
            )
    return tuple(out) if changed else entries


def prospective_entries_of(members: "Sequence[Any]", entries: Any) -> tuple:
    """The hypothetical ``(person, IncomeEntry)`` pairs ``entries`` that are on the return of ``members``. A sale from an
    account that one of them owns jointly with somebody on another return is on both: each has their share of the gain,
    whoever the account is titled to."""
    out: list = []
    split: set[int] = set()

    def ours(person: Any) -> bool:
        return any(person is member for member in members)

    for person, entry in entries:
        if isinstance(entry.origin, ProspectiveSale):
            parts = entry.origin.parts()
            sides = [{ours(owner) for owner, _ in account.income_owners()} for account, _ in parts]
            if any(len(side) == 2 for side in sides):
                split.add(id(person))
                out += _gains_by_owner(members, entry, parts)
                continue
        elif id(person) in split and entry.income_type is IncomeType.SHORT_TERM_CAPITAL_GAIN:
            continue
        if ours(person):
            out.append((person, entry))
    return tuple(out)


def _gains_by_owner(members: "Sequence[Any]", entry: IncomeEntry, parts: "list[tuple[Any, float]]") -> list:
    """The long- and short-term gains of the prospective sale of ``entry``, by its ``parts``, as entries of each of ``members``
    who owns some of what is sold."""
    out = []
    for member in members:
        gains = [0.0, 0.0]
        owns = False
        for account, amount in parts:
            share = sum(part for owner, part in account.income_owners() if owner is member)
            if not share:
                continue
            owns = True
            for i, gain in enumerate(account.preview_gain(amount)):
                currency = entry.currency or account.currency
                gains[i] += member.model.fx.convert(gain * share, account.currency, currency)
        if owns:
            long_term, short_term = gains
            out.append((member, replace(entry, amount=long_term)))
            out.append((member, IncomeEntry(IncomeType.SHORT_TERM_CAPITAL_GAIN, short_term, currency=entry.currency)))
    return out


def withdrawal_entries(system: Any, person: Any, year: int) -> "tuple[frozenset[str], list[IncomeEntry]]":
    """How ``system`` (a tax system) books ``person``'s withdrawals this year (``year``) from accounts of another
    country's kinds that it taxes differently from the kind's own country: the sources of the booked entries that the system
    sets aside (``IncomeEntry.source``: the codes of those kinds, and what their country calls a payment at a death), and the entries its own treatment books in their place,
    one per taxed part and withdrawal, in the account's currency, sourced in the account's country and dated in the
    withdrawal's month. Each withdrawal is judged by the kind it was made under (``Distribution.kind``), the kind its
    entries were booked under, so an account that changes kind during the year is counted once. A kind the system has
    no view of keeps the entries its country booked. So does what ``person`` was booked of an account that is somebody else's by
    now (a spouse's who took it over, or whose plan they paid into; a decedent's who left it to them), unless the
    system leaves the kind's withdrawals free."""
    codes: set[str] = set()
    entries: list[IncomeEntry] = []
    found: dict[str, tuple[str, str] | None] = {}

    def own_taxes(kind: Any) -> "tuple[str, str] | None":
        if kind.code not in found:
            found[kind.code] = _own_withdrawal_taxes(system, kind, person, year)
        return found[kind.code]

    mine = accounts_of_the_year(person)
    for account in mine:
        place = account.jurisdiction.country
        for withdrawal in account.distributions:
            kind = withdrawal.kind if withdrawal.kind is not None else account.kind
            taxes = own_taxes(kind)
            if taxes is None:
                continue
            codes.add(withdrawal.source or kind.code)
            parts: dict[str, float] = {}
            for tax, part in zip(taxes, (withdrawal.basis, withdrawal.earnings), strict=True):
                if part > 0 and tax in _INCOME_TYPES:
                    parts[tax] = parts.get(tax, 0.0) + part
            for tax, part in parts.items():
                entries.append(
                    IncomeEntry(
                        _INCOME_TYPES[tax],
                        part,
                        source=kind.code,
                        month=withdrawal.month,
                        currency=account.currency,
                        source_country=place,
                        year=year,
                        attributes=_PERIODIC if withdrawal.required else _LUMP_SUM,
                    )
                )
    for entry in person.income.entries:
        account = entry.origin
        if entry.source in codes or not hasattr(account, "distributions") or any(one is account for one in mine):
            continue
        taxes = own_taxes(account.kind)
        if taxes is not None and not any(tax in _INCOME_TYPES for tax in taxes):
            codes.add(entry.source)
    return frozenset(codes), entries


def _own_withdrawal_taxes(system: Any, kind: Any, person: Any, year: int) -> "tuple[str, str] | None":
    """How ``system`` taxes a withdrawal from another country's ``kind`` (its contributions, its earnings) where that is not how
    the kind's own country does; None when it is, or the system has no view of the kind."""
    from ..countries import get_country

    if kind.country == system.country:
        return None
    own = system.treatment(kind, person, year)
    if own is None:
        return None
    home = get_country(kind.country).tax_system
    taxes = _withdrawal_taxes(own, person, year)
    theirs = _withdrawal_taxes(None if home is None else home.treatment(kind, person, year), person, year)
    return None if taxes == theirs else taxes
