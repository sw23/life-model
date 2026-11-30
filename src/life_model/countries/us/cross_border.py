# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. side of cross-border tax: whom the U.S. taxes and how, when a person's life crosses its border.

Everything here applies only in a model with more than one country (``model.multi_country``); a U.S.-only household
never reaches it.

**Connections** (:func:`us_kinds`). A U.S. person (a citizen, or a green-card holder: ``Citizenship(kind=
"permanent_resident")``) is ``RESIDENT`` in the months they live in the U.S. and ``CITIZEN_ABROAD`` in the others:
taxed on worldwide income, after the residence country, with a credit for its tax. Anyone else is ``RESIDENT`` in
the months they live in the U.S. and ``NONRESIDENT`` otherwise, so the year of an arrival or a departure is a
dual-status year. The substantial presence test is approximated by the months of residence; the first-year choice
and the closer-connection exception are not modeled. The §6013(g)/(h) election (``us_joint_election``) treats a
non-resident alien married to a U.S. person as a U.S. person for the year, so the couple can file jointly.

**What the return sees** (:class:`USIncomeView`, installed on each member's income ledger, ``IncomeLedger.view``):

* in a ``RESIDENT`` or ``CITIZEN_ABROAD`` month, every entry;
* in a ``NONRESIDENT`` month, only effectively connected income (wages and self-employment income of a U.S. job:
  a job's work is sourced in its country) and the return's own adjustments (entries without a source country).
  The other U.S.-source income of those months is FDAP income, taxed apart at 30% (IRC §871(a)) or the treaty's cap
  (:data:`US_NONRESIDENT`), and foreign-source income is not taxed;
* FICA wages only where FICA applies (:func:`fica_covered`): wages from an American employer (a U.S. job), or from
  a foreign affiliate covered by a §3121(l) agreement (``section_3121l_affiliates``, by the affiliate's country),
  unless a totalization agreement assigns the coverage to the other country (:attr:`Totalization.coverage`).

**The dual-status return.** A return with a member who is a non-resident alien in any month of the year has no
standard deduction (IRS Pub. 519, "Dual-Status Tax Year") and no joint filing: a married couple files separately
unless the election is made (:func:`joint_filing_allowed`).

**Non-resident tax.** A non-resident alien's U.S.-source FDAP income of the non-resident months bears 30% of the
gross (IRC §871(a)(1)), dividends, pensions, lump sums and other income alike; Social Security bears 30% of 85% of
the benefit (§871(a)(3)), 25.5%. Interest is exempt (§871(h) portfolio interest, §871(i)(2)(A) deposits) and so are
capital gains (§871(a)(2) reaches only a person present 183 days). A treaty article caps the rate (or exempts the
income) for a resident of the treaty country. A U.S. pension withholds the tax when it pays
(:meth:`~life_model.countries.us.tax_system.USTaxSystem.payment_withholding`), credited on the return as federal
withholding; the rest is due with the return.

``docs/moving-between-countries.md`` lists every simplification.
"""

from collections.abc import Iterable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from ...cross_border import NonresidentWithholding, SeenEntry, income_category
from ...tax.income import US_TAX_CURRENCY, IncomeEntry, IncomeType
from ...tax_system import CITIZEN_ABROAD, NONRESIDENT, RESIDENT, ConnectionKind
from .profile import us_profile

if TYPE_CHECKING:
    from ...cross_border import NonresidentTax

__all__ = [
    "NONRESIDENT_RATE_PCT",
    "SOCIAL_SECURITY_INCLUSION_PCT",
    "US_NONRESIDENT",
    "US_PERSON_KINDS",
    "USIncomeView",
    "USReturnAbroad",
    "fica_covered",
    "install_views",
    "is_us_person",
    "joint_filing_allowed",
    "us_kinds",
    "us_setting",
    "view_of",
]

US = "US"

#: The citizenship kinds that make a person a U.S. person, taxed on worldwide income wherever they live.
US_PERSON_KINDS = ("citizen", "permanent_resident")

#: The tax on a non-resident alien's U.S.-source FDAP income, percent of the gross.
# vintage: statutory, source: IRC §871(a)(1)
NONRESIDENT_RATE_PCT = 30.0
#: The share of a Social Security benefit paid to a non-resident alien that the 30% tax applies to, percent.
# vintage: statutory, source: IRC §871(a)(3)(A)
SOCIAL_SECURITY_INCLUSION_PCT = 85.0

#: The U.S. tax on non-resident aliens (see the module docstring): withheld by a U.S. pension when it pays, the rest
#: figured on the return. Interest and capital gains are not listed, so they are not taxed.
US_NONRESIDENT = NonresidentWithholding(
    US,
    {
        "dividends": NONRESIDENT_RATE_PCT,
        "pension": NONRESIDENT_RATE_PCT,
        "pension_lump_sum": NONRESIDENT_RATE_PCT,
        "public_pension": NONRESIDENT_RATE_PCT * SOCIAL_SECURITY_INCLUSION_PCT / 100,
        "other": NONRESIDENT_RATE_PCT,
    },
    final=True,
    at_payment=frozenset({"pension"}),
    sink="IRS: nonresident alien tax",
    description="U.S. nonresident alien tax withheld",
)

#: The income types a non-resident alien's U.S. return taxes at graduated rates (effectively connected income).
_EFFECTIVELY_CONNECTED = frozenset({IncomeType.WAGES, IncomeType.SELF_EMPLOYMENT})
#: The return's additional-tax line the non-resident months' FDAP tax is on (1040-NR Schedule NEC).
NONRESIDENT_TAX_LINE = "nonresident_alien_tax"


def us_setting(person: Any, name: str, default: Any = None) -> Any:
    """The person's U.S. setting ``name``: their U.S. profile's election of that name, else the field of their
    ``people[].us`` spec block, else ``default``."""
    profile = us_profile(person)
    if name in profile.elections:
        return profile.elections[name]
    block = profile.spec_block
    value = getattr(block, name, None) if block is not None else None
    return default if value is None else value


def _holds_us_status(person: Any, year: int, month: int) -> bool:
    return any(
        c.country == US and c.kind in US_PERSON_KINDS and c.held_at(year, month)
        for c in getattr(person, "citizenships", ())
    )


def _elected_resident(person: Any, year: int) -> bool:
    """Whether a non-resident alien married to a U.S. person is treated as a U.S. person for ``year`` by the
    §6013(g)/(h) election (``us_joint_election``, made by either spouse)."""
    spouse = getattr(person, "spouse", None)
    if spouse is None:
        return False
    if not (us_setting(person, "us_joint_election", False) or us_setting(spouse, "us_joint_election", False)):
        return False
    return any(_holds_us_status(spouse, year, m) or spouse.residence_at(year, m).country == US for m in range(1, 13))


def is_us_person(person: Any, year: int, month: int) -> bool:
    """Whether ``person`` is taxed by the U.S. on worldwide income in ``year``-``month`` wherever they live: a citizen,
    a green-card holder, or a spouse under the joint-filing election."""
    return _holds_us_status(person, year, month) or _elected_resident(person, year)


def us_kinds(person: Any, year: int) -> "list[ConnectionKind]":
    """The U.S. connection kind of each month of ``year`` (index 0 is January), see the module docstring."""
    elected = None
    kinds = []
    for month in range(1, 13):
        lives_here = person.residence_at(year, month).country == US
        if _holds_us_status(person, year, month):
            kinds.append(RESIDENT if lives_here else CITIZEN_ABROAD)
        elif lives_here:
            kinds.append(RESIDENT)
        else:
            if elected is None:
                elected = _elected_resident(person, year)
            kinds.append(CITIZEN_ABROAD if elected else NONRESIDENT)
    return kinds


def joint_filing_allowed(first: Any, second: Any, year: int) -> bool:
    """Whether two spouses may file a joint U.S. return for ``year``: neither is a non-resident alien in any month
    (the joint-filing election makes a non-resident spouse a U.S. person for the year)."""
    return all(NONRESIDENT not in us_kinds(person, year) for person in (first, second))


def _totalization_coverage(country: str) -> "str | None":
    """How the totalization agreement between the U.S. and ``country`` assigns coverage (``"residence"`` or
    ``"employer"``), or None without one that says."""
    from ...countries.treaties import treaty_for

    treaty = treaty_for(US, country)
    agreement = treaty.totalization if treaty is not None else None
    return getattr(agreement, "coverage", None)


def fica_covered(person: Any, entry: IncomeEntry, year: int, month: int) -> bool:
    """Whether FICA applies to the wages ``entry`` books in ``year``-``month``.

    A U.S. job (an American employer) is covered; a foreign employer's job is covered only for a U.S. person whose
    employer is a foreign affiliate of an American employer under a §3121(l) agreement
    (``section_3121l_affiliates`` lists the affiliates' countries). A totalization agreement whose coverage follows
    the residence (``Totalization.coverage == "residence"``) moves it to the country the person lives in that month:
    a U.S. job worked from the treaty country is not covered, a treaty country's job worked from the U.S. is.
    """
    source = entry.source_country
    lives = person.residence_at(year, month).country
    if source in (None, US):
        return lives == US or _totalization_coverage(lives) != "residence"
    if lives == US and _totalization_coverage(source) == "residence":
        return True
    affiliates = us_setting(person, "section_3121l_affiliates", ()) or ()
    return source in affiliates and is_us_person(person, year, month)


class USIncomeView:
    """What the U.S. return sees of one person's income ledger (see the module docstring), for the model's current
    year. The ledger calls it (``IncomeLedger.view``) on its entries, already in dollars; :meth:`keeps` says whether
    a raw entry is among those seen."""

    def __init__(self, person: Any):
        self.person = person
        self._year: int | None = None
        self._kinds: list[ConnectionKind] = []

    @property
    def kinds(self) -> "list[ConnectionKind]":
        """The year's U.S. connection kind of each month (index 0 is January)."""
        year = self.person.model.year
        if year != self._year:
            self._year = year
            self._kinds = us_kinds(self.person, year)
        return self._kinds

    def kind_in(self, month: "int | None") -> ConnectionKind:
        return self.kinds[(month if month is not None else self.person.model.month) - 1]

    @property
    def nonresident_months(self) -> int:
        return sum(1 for kind in self.kinds if kind is NONRESIDENT)

    @property
    def abroad_months(self) -> int:
        return sum(1 for kind in self.kinds if kind is CITIZEN_ABROAD)

    @property
    def crosses(self) -> bool:
        """Whether the year has a month the person is not a U.S. resident (abroad, or a non-resident alien)."""
        return any(kind is not RESIDENT for kind in self.kinds)

    def keeps(self, entry: IncomeEntry) -> bool:
        """Whether the return sees ``entry`` (in any currency)."""
        if self.kind_in(entry.month) is not NONRESIDENT:
            return True
        source = entry.source_country
        if source is None:
            return True
        return source == US and entry.income_type in _EFFECTIVELY_CONNECTED

    def __call__(self, entries: "list[IncomeEntry]") -> "list[IncomeEntry]":
        person, year = self.person, self.person.model.year
        seen = []
        for entry in entries:
            if not self.keeps(entry):
                continue
            if entry.fica_wages and entry.income_type is IncomeType.WAGES:
                month = entry.month if entry.month is not None else person.model.month
                if not fica_covered(person, entry, year, month):
                    entry = replace(entry, fica_wages=0.0)
            seen.append(entry)
        return seen

    # -- the non-resident months' FDAP income --------------------------------------------------------

    def fdap_entries(self) -> "Iterable[tuple[SeenEntry, float]]":
        """The non-resident months' U.S.-source entries other than effectively connected income, each with its
        amount in dollars (a Social Security benefit's gross)."""
        ledger = self.person.income
        fx = ledger.fx
        for entry in ledger.entries:
            kind = self.kind_in(entry.month)
            if kind is not NONRESIDENT or entry.source_country != US or entry.income_type in _EFFECTIVELY_CONNECTED:
                continue
            field = "gross" if entry.income_type is IncomeType.SS_BENEFIT else "amount"
            amount = entry.amount_in(US_TAX_CURRENCY, fx, field=field)
            month = entry.month if entry.month is not None else self.person.model.month
            yield SeenEntry(entry, month, kind, income_category(entry)), amount

    def nonresident_tax(self) -> "NonresidentTax":
        """The year's tax on the non-resident months' FDAP income (:data:`US_NONRESIDENT`)."""
        return US_NONRESIDENT.tax_on(self.fdap_entries(), self.person, self.person.model.year)


def view_of(person: Any) -> "USIncomeView | None":
    """The person's installed U.S. view, or None."""
    view = getattr(person.income, "view", None)
    return view if isinstance(view, USIncomeView) else None


def install_views(people: "Iterable[Any]") -> None:
    """Give each person's income ledger its U.S. view (once), in a model with more than one country."""
    for person in people:
        if view_of(person) is None:
            person.income.view = USIncomeView(person)


class USReturnAbroad:
    """The cross-border part of one U.S. return (``USFilingUnit.abroad``), in a model with more than one country:
    whether it is a dual-status return, and the non-resident tax it adds (:meth:`finish`)."""

    def __init__(self, unit: Any):
        self.unit = unit

    @classmethod
    def for_unit(cls, unit: Any) -> "USReturnAbroad":
        return cls(unit)

    def views(self) -> "list[USIncomeView]":
        return [view for view in (view_of(member) for member in self.unit.members) if view is not None]

    @property
    def dual_status(self) -> bool:
        """Whether a member is a non-resident alien in some month of the year (no standard deduction)."""
        return any(view.nonresident_months for view in self.views())

    def finish(self, taxes: Any) -> None:
        """Add the non-resident months' FDAP tax to the federal tax as an additional tax (after the credits, which
        it is not reduced by; ``penalties_detail["nonresident_alien_tax"]``): ``taxes.nonresident_tax`` and, by
        income category, ``taxes.nonresident_by_category``."""
        by_category: dict[str, float] = {}
        total = 0.0
        for view in self.views():
            if not view.nonresident_months:
                continue
            figures = view.nonresident_tax()
            total += figures.total
            for category, amount in figures.tax.items():
                by_category[category] = by_category.get(category, 0.0) + amount
        taxes.nonresident_tax = total
        taxes.nonresident_by_category = by_category
        if total:
            taxes.federal += total
            taxes.penalties_detail[NONRESIDENT_TAX_LINE] = total
