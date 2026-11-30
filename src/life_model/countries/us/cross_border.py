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

from ...cross_border import (
    ForeignIncomeExclusion,
    ForeignTaxCredit,
    NonresidentWithholding,
    SeenEntry,
    income_category,
    tax_by_source,
)
from ...tax.income import US_TAX_CURRENCY, IncomeEntry, IncomeType
from ...tax_system import CITIZEN_ABROAD, NONRESIDENT, RESIDENT, ConnectionKind, TaxInputs
from .profile import us_profile

if TYPE_CHECKING:
    from ...cross_border import NonresidentTax

__all__ = [
    "NONRESIDENT_RATE_PCT",
    "SOCIAL_SECURITY_INCLUSION_PCT",
    "US_FOREIGN_TAX_CREDIT",
    "US_NONRESIDENT",
    "US_PERSON_KINDS",
    "USIncomeView",
    "USReturnAbroad",
    "feie",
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

#: The U.S. foreign tax credit (Form 1116): the passive category (dividends, interest, capital gains) and the general
#: category (everything else, wages and pensions among it), each limited to the U.S. tax times its share of foreign
#: income; an excess goes back one year and forward ten.
# vintage: statutory, source: IRC §904(c) (1 year back, 10 forward), §904(d)(1) (separate categories)
US_FOREIGN_TAX_CREDIT = ForeignTaxCredit(
    {"passive": frozenset({"dividends", "interest", "capital_gains"}), "general": None}, carryback=1, carryforward=10
)
#: The election name of the foreign earned income exclusion (Form 2555), in ``people[].us`` or the U.S. profile.
FEIE_ELECTION = "feie"
#: The income source of the exclusion's adjustment entry (Form 2555 line 45, Schedule 1 line 8d).
EXCLUSION_SOURCE = "foreign_earned_income_exclusion"


def feie(model: Any, year: int) -> "ForeignIncomeExclusion | None":
    """The year's foreign earned income exclusion (IRC §911): foreign wages and self-employment income up to the
    year's maximum (``tax_years.<year>.foreign_earned_income_exclusion``), prorated by the months abroad (Form 2555
    prorates by qualifying days), the rest taxed with stacking (§911(f)). None without the year's maximum."""
    limit = model.tax_params_for_year(year).foreign_earned_income_exclusion
    if limit is None:
        return None
    return ForeignIncomeExclusion(float(limit), election=FEIE_ELECTION, categories=frozenset({"wages"}))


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
        earned_abroad = 0.0
        for entry in entries:
            if not self.keeps(entry):
                continue
            month = entry.month if entry.month is not None else person.model.month
            if (
                entry.fica_wages
                and entry.income_type is IncomeType.WAGES
                and not fica_covered(person, entry, year, month)
            ):
                entry = replace(entry, fica_wages=0.0)
            if (
                entry.income_type in _EFFECTIVELY_CONNECTED
                and entry.source_country not in (None, US)
                and self.kind_in(month) is CITIZEN_ABROAD
            ):
                earned_abroad += entry.amount
            seen.append(entry)
        self.excluded = self._exclusion(earned_abroad)
        if self.excluded > 0:
            seen.append(
                IncomeEntry(
                    IncomeType.ORDINARY,
                    -self.excluded,
                    source=EXCLUSION_SOURCE,
                    month=12,
                    currency=US_TAX_CURRENCY,
                )
            )
        return seen

    #: The foreign earned income excluded the last time the entries were read (Form 2555 line 43).
    excluded = 0.0

    def _exclusion(self, earned_abroad: float) -> float:
        """The foreign earned income the person's Form 2555 election excludes: the foreign-source wages and
        self-employment income of the months abroad, up to the year's limit prorated by those months (0 without the
        election, or without the year's limit in the config)."""
        if earned_abroad <= 0 or not us_setting(self.person, FEIE_ELECTION, False):
            return 0.0
        exclusion = feie(self.person.model, self.person.model.year)
        if exclusion is None:
            return 0.0
        return exclusion.excluded(earned_abroad, self.person.model.year, self.abroad_months)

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
        #: The coordinator's inputs for the return (foreign tax, re-sourced income), set by the tax system before
        #: each computation.
        self.inputs = TaxInputs()
        #: The foreign tax credit of the last computation (:class:`~life_model.cross_border.CreditFigures`).
        self.credit = None

    @classmethod
    def for_unit(cls, unit: Any) -> "USReturnAbroad":
        return cls(unit)

    def views(self) -> "list[USIncomeView]":
        return [view for view in (view_of(member) for member in self.unit.members) if view is not None]

    @property
    def dual_status(self) -> bool:
        """Whether a member is a non-resident alien in some month of the year (no standard deduction)."""
        return any(view.nonresident_months for view in self.views())

    @property
    def excluded(self) -> float:
        """The members' foreign earned income excluded (Form 2555)."""
        return sum(view.excluded for view in self.views())

    @staticmethod
    def taxable_compensation(member: Any) -> float:
        """``member``'s compensation the U.S. taxes this year: wages and self-employment income the return sees,
        less what the exclusion leaves out (an IRA contribution's limit, §219(b)(1)(B), §911(d)(9))."""
        ledger = member.income
        view = view_of(member)
        compensation = ledger.wages + max(0.0, ledger.self_employment_income)
        return max(0.0, compensation - (view.excluded if view is not None else 0.0))

    def foreign_income(self) -> "dict[str, float]":
        """The return's foreign-source income by income category, in dollars, as the return sees it (before the
        exclusion)."""
        income: dict[str, float] = {}
        for member in self.unit.members:
            for entry in member.income.usd_entries():
                if entry.source_country in (None, US):
                    continue
                category = income_category(entry)
                income[category] = income.get(category, 0.0) + entry.amount
        return income

    def by_source(self) -> "dict[tuple[str, str], float]":
        """The return's income by ``(income category, source country)``, in dollars (the exclusion out)."""
        income: dict[tuple[str, str], float] = {}
        for member in self.unit.members:
            for entry in member.income.usd_entries():
                if entry.source == EXCLUSION_SOURCE:
                    continue
                key = (income_category(entry), entry.source_country or US)
                income[key] = income.get(key, 0.0) + entry.amount
        excluded = self.excluded
        if excluded:
            wages = {key: amount for key, amount in income.items() if key[0] == "wages" and key[1] != US}
            whole = sum(amount for amount in wages.values() if amount > 0)
            for key, amount in wages.items():
                if whole > 0 and amount > 0:
                    income[key] = amount - excluded * amount / whole
        return income

    def stack(self, taxes: Any, filing_status: Any, config: Any) -> None:
        """The regular tax with the exclusion's stacking (IRC §911(f)): the tax on the taxable income plus the
        excluded amount, less the tax on the excluded amount, the gains stacked on top as usual."""
        excluded = self.excluded
        if excluded <= 0:
            return
        from ...tax.federal import capital_gains_tax, federal_income_tax

        ordinary = taxes.taxable_ordinary
        stacked_ordinary = federal_income_tax(ordinary + excluded, filing_status, config) - federal_income_tax(
            excluded, filing_status, config
        )
        stacked_preferential = capital_gains_tax(ordinary + excluded, taxes.taxable_preferential, filing_status, config)
        taxes.federal += stacked_ordinary + stacked_preferential - taxes.ordinary_tax - taxes.preferential_tax
        taxes.ordinary_tax = stacked_ordinary
        taxes.preferential_tax = stacked_preferential
        taxes.foreign_earned_income_excluded = excluded

    def foreign_tax_credit(self, tax: float, income: float) -> Any:
        """The year's Form 1116 credit against ``tax`` (the regular tax and the AMT) on ``income`` (the return's
        total income): by category, the foreign tax passed in (the part on excluded income disallowed, §911(d)(6))
        up to the U.S. tax on the foreign-source share, the income a treaty re-sources counted as foreign-source, with
        the head's carryovers. None without foreign tax or carryovers."""
        head = us_profile(self.unit.members[0])
        inputs = self.inputs
        if not inputs.foreign_tax and not head.foreign_tax_carryovers and not head.foreign_tax_unused_limits:
            return None
        ftc = US_FOREIGN_TAX_CREDIT
        before = self.foreign_income()
        excluded = self.excluded
        baskets = ftc.by_category(before.items())
        if excluded:
            basket = ftc.category_of("wages")
            baskets[basket] = baskets.get(basket, 0.0) - excluded
        for category, amount in inputs.resourced.items():
            basket = ftc.category_of(category)
            baskets[basket] = baskets.get(basket, 0.0) + amount
        paid = [(category, amount) for (_country, category), amount in inputs.foreign_tax.items()]
        exclusion = feie(self.unit.members[0].model, self.unit.members[0].model.year) if excluded else None
        if exclusion is not None:
            paid = exclusion.creditable(paid, before, excluded, ftc.category_of)
        self.credit = ftc.figure(
            tax=tax, income=income, foreign_income=baskets, foreign_tax=ftc.by_category(paid), profile=head,
            year=self.unit.members[0].model.year,
        )  # fmt: skip
        return self.credit

    def taxed_by_source(self, tax: float) -> "dict[tuple[str, str], tuple[float, float]]":
        """The return's ``tax`` (federal income tax before the foreign tax credit) by ``(income category, source
        country)``, less the credit on each category's foreign income: what a citizenship system credits."""
        income = self.by_source()
        credits: dict[tuple[str, str], float] = {}
        figures = self.credit
        if figures is not None:
            ftc = US_FOREIGN_TAX_CREDIT
            foreign: dict[tuple[str, str], float] = {}
            for (category, source), amount in income.items():
                if source != US and amount > 0:
                    key = (ftc.category_of(category), source)
                    foreign[key] = foreign.get(key, 0.0) + amount
            for (basket, source), amount in foreign.items():
                credit = figures.category(basket)
                if credit.foreign_income > 0:
                    used = credit.credit + credit.carryforward_used
                    credits[(basket, source)] = used * min(1.0, amount / credit.foreign_income)
        return tax_by_source(tax, income, credits, US_FOREIGN_TAX_CREDIT.category_of)

    def record(self, year: int) -> None:
        """Write the settled year's credit carryovers to the head's U.S. profile."""
        if self.credit is not None:
            US_FOREIGN_TAX_CREDIT.record(us_profile(self.unit.members[0]), year, self.credit)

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
