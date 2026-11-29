# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Treatment classes (Plan 38-D2): the household waterfall's sources, their aliases, and each account's class.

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
kind whose treatment is Plan 40's) does not vote; when no taxing system has a view, the kind's own country's
treatment decides. Bank, brokerage and fixed-income holdings have no kind: they are ``cash``, ``taxable``,
``fixed_income`` (or ``reserve``).
"""

from typing import TYPE_CHECKING, Any

from ..tax_system import TREATMENT_CLASSES

if TYPE_CHECKING:
    from ..tax_system import AccountTreatment, TaxSystem

__all__ = [
    "FLOOR_ALIASES",
    "FLOOR_CLASSES",
    "SOURCE_ALIASES",
    "TREATMENT_CLASSES",
    "account_classes",
    "canonical_floor",
    "canonical_source",
    "combine_classes",
    "floor_class",
    "kind_classes",
    "kind_treatments",
    "legacy_source_name",
    "taxing_systems",
]

#: The waterfall sources' older names -> their treatment classes (Plan 38-D2).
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
    """Every registered tax system connected to ``person`` in ``year``, in registry order."""
    from ..countries import known_countries

    systems = []
    for country in known_countries():
        system = country.tax_system
        if system is not None and tuple(system.connections(person, year)):
            systems.append(system)
    return systems


def _view(system: "TaxSystem", kind: Any, person: Any, year: int) -> "AccountTreatment | None":
    try:
        return system.treatment(kind, person, year)
    except NotImplementedError:  # a foreign kind's treatment in that system is a later plan's (Plan 40)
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
