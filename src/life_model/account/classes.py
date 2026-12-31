# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Treatment classes: the household waterfall's sources, their aliases, and each account's class.

The waterfall draws by **treatment class** (:data:`~life_model.tax_system.TREATMENT_CLASSES`): ``cash`` (bank
accounts), ``fixed_income``, ``taxable`` (brokerage), ``tax_free_basis``, ``tax_deferred``, ``tax_free_earnings``
and ``reserve``. The U.S.-flavored names the engine used before are aliases, accepted everywhere a source is named
(:data:`SOURCE_ALIASES`; floors: :data:`FLOOR_ALIASES`).

**The classification rule.** An account of a kind falls in the classes each tax system taxing its owner this year
gives it (``TaxSystem.treatment(kind, person, year)`` → :meth:`AccountTreatment.classes_for
<life_model.tax_system.AccountTreatment.classes_for>`), combined so that **the most-taxed treatment wins**
(:func:`combine_classes`): if any system draws ordinary income from it, it is ``tax_deferred``; else if any taxes
its gains, ``taxable``; else it is tax-free, with a separate ``tax_free_basis`` class only when every system lets
the basis out free before the earnings. A system with no view of the kind (``treatment`` returns None, or a foreign
kind whose treatment it does not model) does not vote; when no taxing system has a view, the kind's own country's
treatment decides. Bank, brokerage and fixed-income holdings have no kind: they are ``cash``, ``taxable``,
``fixed_income`` (or ``reserve``).

**Drawing a class.** An account type the waterfall draws from offers ``waterfall_draws(person, accounts,
treatment_class)``, a classmethod given the person's accounts of that type: its :class:`ClassDraw` steps in
that class. A step is one part of one kind (a kind's whole balance, or one bucket of it) for one person, drawn in one
go across the person's accounts of the part. :func:`class_draws` gathers a person's steps from every account type
they hold and orders them by rank: the kind's ``draw_rank`` (:data:`DEFAULT_DRAW_RANK` without one), then the part.
A household's members take turns (:func:`draw_turns`): member by member, after the kinds that are ``drawn_first``.
:func:`withdraw_from_class` draws them in that order; :func:`class_balance`, :func:`class_value` and
:func:`class_accounts` read them, and :func:`prospective_taxable` and :func:`prospective_entries` walk their
sizing sources (:class:`DrawSource`).
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple

from ..tax_system import TREATMENT_CLASSES

if TYPE_CHECKING:
    from ..tax_system import AccountTreatment, TaxSystem

__all__ = [
    "DEFAULT_DRAW_RANK",
    "FLOOR_ALIASES",
    "FLOOR_CLASSES",
    "SOURCE_ALIASES",
    "TREATMENT_CLASSES",
    "ClassDraw",
    "DrawSource",
    "account_classes",
    "canonical_floor",
    "canonical_source",
    "class_accounts",
    "class_balance",
    "class_draws",
    "class_value",
    "combine_classes",
    "draw_penalty",
    "draw_rank",
    "draw_turns",
    "floor_class",
    "in_class",
    "kind_classes",
    "kind_penalty_rate",
    "kind_treatments",
    "legacy_source_name",
    "prospective_entries",
    "prospective_taxable",
    "sizes_as_one_entry",
    "steps_arriving",
    "steps_balance",
    "taxing_systems",
    "withdraw_from_class",
]

#: The waterfall sources' legacy names -> their treatment classes.
SOURCE_ALIASES: dict[str, str] = {
    "bank": "cash",
    "brokerage": "taxable",
    "roth_basis": "tax_free_basis",
    "pretax": "tax_deferred",
    "roth_earnings": "tax_free_earnings",
}
_LEGACY_NAMES = {canonical: alias for alias, canonical in SOURCE_ALIASES.items()}

#: The non-cash classes a household withdrawal floor can name: ``tax_free`` covers both tax-free classes against
#: their combined balance.
FLOOR_CLASSES: tuple[str, ...] = ("fixed_income", "taxable", "tax_deferred", "tax_free", "reserve")
#: Floor names' older spellings -> their floor classes.
FLOOR_ALIASES: dict[str, str] = {"brokerage": "taxable", "pretax": "tax_deferred", "roth": "tax_free"}

# How taxed a class's withdrawal is, for "the most-taxed treatment wins".
_TAX_RANK = {"tax_free_basis": 0, "tax_free_earnings": 1, "taxable": 2, "tax_deferred": 3}


def canonical_source(name: str) -> str:
    """The treatment class a waterfall source name means (an alias's class, a class itself); other names unchanged
    (the caller reports them)."""
    return SOURCE_ALIASES.get(name, name)


def legacy_source_name(source: str) -> str:
    """A class's older source name (``taxable`` -> ``brokerage``): the name the waterfall's draw events and outputs
    keep, so their bytes do not change."""
    return _LEGACY_NAMES.get(source, source)


def canonical_floor(name: str) -> str:
    """The floor class a ``withdrawal_floors`` key means (``roth`` -> ``tax_free``); other names unchanged."""
    return FLOOR_ALIASES.get(name, name)


def floor_class(source: str) -> str:
    """The floor class that caps waterfall source ``source`` (either tax-free class -> ``tax_free``)."""
    source = canonical_source(source)
    return "tax_free" if source in ("tax_free_basis", "tax_free_earnings") else source


def taxing_systems(person: Any, year: int) -> "list[TaxSystem]":
    """The tax systems taxing ``person`` in ``year``, in registry order: those of the countries the model involves
    (:func:`~life_model.tax_coordinator.involved_tax_systems`) whose ``connections`` to the person are not empty.
    These are the systems neutral code asks a question on every system's behalf (a gift's exclusion, a pension's
    basis exclusion)."""
    from ..tax_coordinator import involved_tax_systems

    return [system for system in involved_tax_systems(person.model) if tuple(system.connections(person, year))]


def _view(system: "TaxSystem", kind: Any, person: Any, year: int) -> "AccountTreatment | None":
    try:
        return system.treatment(kind, person, year)
    except NotImplementedError:  # the system does not model a foreign kind's treatment
        return None


def kind_treatments(
    kind: Any, person: Any, year: int, *, systems: "list[TaxSystem] | tuple[TaxSystem, ...] | None" = None
) -> "list[AccountTreatment]":
    """The treatments of ``kind`` for ``person`` in ``year`` by every system taxing them (``systems``, default
    :func:`taxing_systems`); the kind's own country's treatment when none of them has a view; ``[]`` when that has
    none either."""
    if systems is None:
        systems = taxing_systems(person, year)
    found = [t for t in (_view(system, kind, person, year) for system in systems) if t is not None]
    if found:
        return found
    from ..countries import get_country

    own = get_country(kind.country).tax_system
    if own is None:
        return []
    treatment = _view(own, kind, person, year)
    return [] if treatment is None else [treatment]


def combine_classes(treatments: "list[AccountTreatment]", person: Any, year: int) -> tuple[str, ...]:
    """The classes of an account the ``treatments`` describe: the most-taxed treatment wins (module docstring).

    No treatment, or one that makes the kind no waterfall source (no classes: a 529 plan), gives ``()``."""
    if not treatments:
        return ()
    views = [treatment.classes_for(person, year) for treatment in treatments]
    if len(views) == 1:
        return views[0]
    if any(not classes for classes in views):
        return ()
    top = max(_TAX_RANK.get(c, 0) for classes in views for c in classes)
    if top >= _TAX_RANK["taxable"]:
        return ("tax_deferred",) if top == _TAX_RANK["tax_deferred"] else ("taxable",)
    if all("tax_free_basis" in classes for classes in views):
        return ("tax_free_basis", "tax_free_earnings")
    return ("tax_free_earnings",)


def kind_classes(
    kind: Any, person: Any, year: int, *, systems: "list[TaxSystem] | tuple[TaxSystem, ...] | None" = None
) -> tuple[str, ...]:
    """The classes ``person``'s money in ``kind`` falls in, in ``year`` and this month (:func:`combine_classes` of
    :func:`kind_treatments`)."""
    return combine_classes(kind_treatments(kind, person, year, systems=systems), person, year)


def account_classes(
    account: Any, year: int | None = None, *, systems: "list[TaxSystem] | tuple[TaxSystem, ...] | None" = None
) -> tuple[str, ...]:
    """The classes a kinded ``account`` (``account.kind``) falls in for its owner now (``()`` without a kind)."""
    kind = getattr(account, "kind", None)
    if kind is None:
        return ()
    person = account.person
    return kind_classes(kind, person, person.model.year if year is None else year, systems=systems)


# --------------------------------------------------------------------------------------------------
# Drawing a class
# --------------------------------------------------------------------------------------------------

#: The draw rank of a kind that declares none: after every kind that does.
DEFAULT_DRAW_RANK = 1000


def _no_parts() -> list:
    return []


class DrawSource(NamedTuple):
    """One ``tax_deferred`` sizing source of a step: its ``balance``, the ``fraction`` of a draw that is taxable and
    the ``penalty`` rate (percent) on it, and ``entries(take)``: the ``(person, IncomeEntry)`` pairs a draw of
    ``take`` (in ``currency``) from it would book (its kind's code as the source, its country, its currency). None:
    the draw is sized as plain pre-tax income, folded with the person's other such sources into one entry (the U.S.
    kinds, whose system figures their penalties itself)."""

    balance: float
    fraction: float
    penalty: float
    entries: "Callable[[float], list] | None" = None
    currency: str | None = None
    #: ``arriving(amount)``: what a draw asked for ``amount`` brings, for a source that may have tax withheld from it (None: the
    #: amount, up to the ``balance``). The next source is asked for the rest.
    arriving: "Callable[[float], float] | None" = None

    def brings(self, amount: float) -> float:
        """What a draw asked for ``amount`` brings."""
        most = min(amount, self.balance)
        return most if self.arriving is None else min(most, self.arriving(most))


@dataclass
class ClassDraw:
    """One step of a waterfall class for one person: their money in one part of one kind, drawn in one go.

    ``rank`` orders the steps of a class (``(draw rank, part)``). Every reading is a zero-argument callable, so a step
    reads the accounts when asked:

    * ``draw(amount)`` moves up to ``amount`` into the person's bank, booking the income and any penalty, and returns
      what arrived (0.0 when the part is not drawn in the class now);
    * ``accounts()`` the accounts holding the part;
    * ``balances()`` what the part holds, as the class's balance adds it up (one number per sizing source);
    * ``sources()`` the sizing sources (:class:`DrawSource`), in draw order;
    * ``held()`` ``(balance, currency)`` per account, for the class's value in another currency (an account whose
      parts are several steps of one class is held by the first).

    ``first``: the step comes before the other steps of every member of the household (the kind is ``drawn_first``).
    """

    rank: tuple[int, int]
    draw: Callable[[float], float]
    accounts: Callable[[], list]
    balances: Callable[[], list[float]]
    sources: Callable[[], list[DrawSource]] = field(default=_no_parts)
    held: Callable[[], list[tuple[float, str]]] = field(default=_no_parts)
    first: bool = False


def draw_rank(kind: Any) -> int:
    """The rank ``kind``'s money is drawn at within a class (:data:`DEFAULT_DRAW_RANK` when it declares none)."""
    rank = getattr(kind, "draw_rank", None)
    return DEFAULT_DRAW_RANK if rank is None else rank


def in_class(kind: Any, person: Any, treatment_class: str) -> bool:
    """Whether ``person``'s money in ``kind`` is drawn in ``treatment_class`` now, by every system taxing them
    (:func:`kind_classes`): the test a registered account's classes also make."""
    return treatment_class in kind_classes(kind, person, person.model.year)


def kind_penalty_rate(kind: Any, person: Any, year: int) -> float:
    """The penalty rate (percent) on ``person``'s withdrawal from ``kind`` in ``year``, by the kind's own country's
    treatment (0.0 without one)."""
    from ..countries import get_country

    system = get_country(kind.country).tax_system
    treatment = None if system is None else system.treatment(kind, person, year)
    return 0.0 if treatment is None else treatment.penalty_rate_pct(person, year)


def class_draws(person: Any, treatment_class: str) -> list[ClassDraw]:
    """``person``'s steps in ``treatment_class`` (a treatment class, or ``"tax_free"`` for both tax-free classes, which
    is read but not drawn), by rank: each account type's ``waterfall_draws`` over the person's accounts of that type,
    in the order they became the person's."""
    steps: list[ClassDraw] = []
    for accounts in person.model.registries.held_by(person):
        provider = getattr(type(accounts[0]), "waterfall_draws", None)
        if provider is not None:
            steps.extend(provider(person, list(accounts), treatment_class))
    steps.sort(key=lambda step: step.rank)
    return steps


def draw_turns(members: "Iterable[Any]", treatment_class: str) -> "list[tuple[Any, list[ClassDraw]]]":
    """The turns a household's ``members`` (in the order given) are drawn in for ``treatment_class``, as ``(member,
    steps)``: first each member's steps of kinds that are ``drawn_first``, then each member's other steps. Without such
    a kind every member has one turn."""
    first, others = [], []
    for member in members:
        steps = class_draws(member, treatment_class)
        early = [step for step in steps if step.first]
        if early:
            first.append((member, early))
            steps = [step for step in steps if not step.first]
        others.append((member, steps))
    return first + others


def steps_balance(steps: "list[ClassDraw]") -> float:
    """What the ``tax_deferred`` ``steps`` hold, in each account's currency."""
    return sum([balance for step in steps for balance in step.balances()])


def steps_arriving(steps: "list[ClassDraw]", amount: float) -> float:
    """What a draw of ``amount`` by the ``tax_deferred`` ``steps`` brings, in each account's currency: at most their balance, less
    any tax withheld from it (:meth:`DrawSource.brings`)."""
    sources = [source for step in steps for source in step.sources()]
    if all(source.arriving is None for source in sources):
        return min(amount, steps_balance(steps))
    remaining = amount
    for source in sources:
        remaining -= source.brings(remaining)
    return amount - remaining


def withdraw_from_class(
    person: Any, treatment_class: str, amount: float, *, steps: "list[ClassDraw] | None" = None
) -> float:
    """Draw up to ``amount`` from ``person``'s money in ``treatment_class`` into their bank, step by step in rank
    order (``steps``: only these, one of their turns), each step asked for what the earlier ones did not raise. Returns
    the amount that arrived."""
    withdrawn = 0.0
    for step in class_draws(person, treatment_class) if steps is None else steps:
        if amount - withdrawn > 0:
            withdrawn += step.draw(amount - withdrawn)
    return withdrawn


def class_balance(person: Any, treatment_class: str) -> float:
    """What ``person`` holds in ``treatment_class`` (``"tax_free"``: both tax-free classes), in each account's
    currency. The ``tax_deferred`` sizing sources are added in one ``sum`` (compensated), the other classes' step
    balances one after another."""
    parts = [balance for step in class_draws(person, treatment_class) for balance in step.balances()]
    if treatment_class == "tax_deferred":
        return sum(parts)
    total = 0
    for balance in parts:
        total += balance
    return total


def class_value(person: Any, treatment_class: str, value: Callable[[float, str], float]) -> float:
    """What ``person`` holds in ``treatment_class``, each account's balance converted by ``value(balance,
    currency)``."""
    held = [pair for step in class_draws(person, treatment_class) for pair in step.held()]
    return sum(value(balance, currency) for balance, currency in held)


def class_accounts(person: Any, treatment_class: str) -> list:
    """The accounts holding ``person``'s money in ``treatment_class``, each once, in rank order."""
    seen: dict[int, Any] = {}
    for step in class_draws(person, treatment_class):
        for account in step.accounts():
            seen.setdefault(id(account), account)
    return list(seen.values())


def prospective_taxable(person: Any, amount: float, *, steps: "list[ClassDraw] | None" = None) -> float:
    """The taxable income a ``tax_deferred`` draw of ``amount`` from ``person`` (``steps``: from one of their turns)
    would produce, walking the sizing sources in draw order (side-effect free): ``amount`` itself unless a source holds
    basis."""
    taxable = 0.0
    remaining = amount
    for step in class_draws(person, "tax_deferred") if steps is None else steps:
        for source in step.sources():
            if remaining <= 0:
                break
            take = min(remaining, source.balance)
            taxable += take * source.fraction
            remaining -= take
    return taxable + max(0.0, remaining)


def sizes_as_one_entry(person: Any) -> bool:
    """Whether every ``tax_deferred`` sizing source of ``person`` is sized as plain pre-tax income (none books its
    own entries)."""
    return all(source.entries is None for step in class_draws(person, "tax_deferred") for source in step.sources())


def prospective_entries(
    person: Any, amount: float, *, currency: str | None = None, steps: "list[ClassDraw] | None" = None
) -> list:
    """The ``(person, IncomeEntry)`` pairs a ``tax_deferred`` draw of ``amount`` from ``person`` (``steps``: from one of
    their turns) would book, walking the sizing sources in draw order (side-effect free): the sources sized as plain
    pre-tax income folded into one pre-tax entry in ``currency`` (with any part beyond every balance), then each other
    source's own entries (its part converted from ``currency`` into the source's at this month's rate). The one entry is
    left out when it is zero and other entries were booked."""
    from ..tax.income import IncomeEntry, IncomeType

    taxable = 0.0
    # What the later sources are asked for, and what no balance has: a source brings less than its balance when tax is withheld.
    remaining = beyond = amount
    booked: list = []
    for step in class_draws(person, "tax_deferred") if steps is None else steps:
        for source in step.sources():
            if remaining <= 0:
                break
            take = min(remaining, source.balance)
            if source.entries is None:
                taxable += take * source.fraction
            elif currency is None or source.currency in (None, currency):
                booked.extend(source.entries(take))
            else:
                booked.extend(source.entries(person.model.fx.convert(take, currency, source.currency)))
            remaining -= source.brings(remaining)
            beyond -= take
    plain = taxable + max(0.0, beyond)
    if booked and plain == 0:
        return booked
    return [(person, IncomeEntry(IncomeType.PRETAX_DISTRIBUTION, plain, currency=currency)), *booked]


def draw_penalty(person: Any, amount: float = 100.0) -> float:
    """The penalty on a ``tax_deferred`` withdrawal of ``amount`` by ``person`` now, by the rule of the first-ranked
    ``tax_deferred`` kind of their country of residence that is not ``drawn_first`` (its own treatment); 0.0 when that
    country has none. The
    waterfall takes first the members whose withdrawal carries no penalty. A kind whose treatment the pack has not
    filled in yet is passed over (only an ordering is asked here)."""
    from ..countries import CountryRuleMissing, get_country
    from .rules import account_kinds

    country = person.residence.country
    system = get_country(country).tax_system
    if system is None:
        return 0.0
    year = person.model.year
    for kind in sorted(account_kinds(country), key=draw_rank):
        if kind.drawn_first:
            continue
        try:
            treatment = system.treatment(kind, person, year)
        except CountryRuleMissing:
            continue
        if treatment is not None and "tax_deferred" in treatment.classes_for(person, year):
            return treatment.penalty(amount, person, year)
    return 0.0
