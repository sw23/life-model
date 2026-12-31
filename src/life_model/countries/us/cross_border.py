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
and the closer-connection exception are not modeled. The §6013(g)/(h) election (:data:`RESIDENT_SPOUSE_ELECTION`) treats a
non-resident alien married to a U.S. person as a U.S. person for the year, so the couple can file jointly.

**What the return sees** (:class:`USIncomeView`, installed on each member's income ledger, ``IncomeLedger.view``):

* in a ``RESIDENT`` or ``CITIZEN_ABROAD`` month, every entry;
* in a ``NONRESIDENT`` month, only effectively connected income (wages and self-employment income for work performed
  in the U.S.: pay for services is sourced where they are performed, IRC §861(a)(3), :attr:`Job.work_country
  <life_model.work.job.Job.work_country>`) and the return's own adjustments (entries without a source country).
  The other U.S.-source income of those months is FDAP income, taxed apart at 30% (IRC §871(a)) or the treaty's cap
  (:data:`US_NONRESIDENT`), and foreign-source income is not taxed;
* in a ``RESIDENT`` month, the share of foreign-source income a treaty article has the residence country include
  (``Article.residence_inclusion_pct``, :func:`~life_model.cross_border.residence_inclusion`); not for a U.S. person
  abroad, whom the U.S. taxes as a citizen;
* FICA wages only where FICA applies, and self-employment income for the SECA tax only where it applies
  (:func:`us_covers`): work performed in the U.S. whoever the employer (§3121(b)); work abroad of a U.S. citizen or
  resident for an American employer (a U.S. job) or for a foreign affiliate under a §3121(l) agreement
  (the job's ``covered_by_agreement``); self-employment of anyone but a non-resident alien
  (§1402(b)); in each case unless a totalization agreement assigns the work to the other country
  (:class:`~life_model.public_pension.CoverageRules`, §3101(c), §1401(c)).

**The dual-status return.** A return with a member who is a non-resident alien in any month of the year has no
standard deduction, no head of household status (IRS Pub. 519, "Restrictions for Dual-Status Taxpayers") and no joint
filing: a married couple files separately unless the election is made (:func:`joint_filing_allowed`).

**Non-resident tax.** A non-resident alien's U.S.-source FDAP income of the non-resident months bears 30% of the
gross (IRC §871(a)(1)), dividends, pensions, lump sums and other income alike; Social Security bears 30% of 85% of
the benefit (§871(a)(3)), 25.5%. Interest is exempt (§871(h) portfolio interest, §871(i)(2)(A) deposits) and so are
capital gains (§871(a)(2) reaches only a person present 183 days). A treaty article caps the rate (or exempts the
income) for a resident of the treaty country. A U.S. pension withholds the tax when it pays
(:meth:`~life_model.countries.us.tax_system.USTaxSystem.payment_withholding`), credited on the return as federal
withholding; the rest is due with the return.

``docs/moving-between-countries.md`` lists every simplification.
"""

from collections.abc import Callable, Iterable
from contextlib import contextmanager
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from ...cross_border import (
    ForeignAccountDefault,
    ForeignIncomeExclusion,
    ForeignTaxCredit,
    FxGainRule,
    NonresidentWithholding,
    SeenEntry,
    income_category,
    residence_inclusion,
    tax_by_source,
)
from ...tax.income import IncomeEntry, IncomeType
from ...tax_system import CITIZEN_ABROAD, NONRESIDENT, RESIDENT, ConnectionKind, TaxInputs
from .income_rules import US_TAX_CURRENCY
from .profile import us_profile, us_record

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
    "job_covered",
    "joint_filing_allowed",
    "resourced_category",
    "us_covers",
    "us_election",
    "us_kinds",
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
#: The prefix of a credit category holding income a treaty re-sources (:func:`resourced_category`).
RESOURCED = "resourced"


def resourced_category(category: str, country: str) -> str:
    """The separate credit category of income in ``category`` (``"general"`` or ``"passive"``) that the treaty with
    ``country`` re-sources: IRC §904(d)(6) limits the credit on it apart, aggregated by treaty and category (Treas. Reg.
    §1.904-4(k)), so excess tax on other foreign income does not shelter it."""
    return f"{category}:{RESOURCED}:{country}"


def _foreign_tax_credit(categories: "Iterable[str]") -> ForeignTaxCredit:
    """:data:`US_FOREIGN_TAX_CREDIT` with the re-sourced ``categories`` (:func:`resourced_category`) as well."""
    extra = sorted(set(categories) - set(US_FOREIGN_TAX_CREDIT.categories))
    if not extra:
        return US_FOREIGN_TAX_CREDIT
    return ForeignTaxCredit(
        {**US_FOREIGN_TAX_CREDIT.categories, **{name: frozenset() for name in extra}},
        carryback=US_FOREIGN_TAX_CREDIT.carryback,
        carryforward=US_FOREIGN_TAX_CREDIT.carryforward,
    )


#: The U.S. rule for the exchange gain on repaying an individual's personal loan in another currency (a home
#: mortgage): §988 does not apply to a personal transaction (§988(e)(1)), and its $200 exclusion is for disposing of
#: foreign currency (§988(e)(2)), not repaying a loan, so the gain is ordinary income in full (§61) and a loss is not
#: deductible (§165(c): not a business, profit-seeking or casualty loss).
# vintage: statutory, source: IRC §988(e)(1), (2); §61(a); §165(c)
US_FX_GAIN_RULE = FxGainRule(taxable=True, losses_deductible=False, per="transaction")
#: The U.S. treatment of a foreign account kind it has no rule for and no treaty recognizes: growth taxed each year
#: (as ordinary income: the PFIC mark-to-market default), withdrawals free.
US_FOREIGN_ACCOUNT_DEFAULT = ForeignAccountDefault()
#: The income sources of the entries the U.S. adds for a U.S. person (all ordinary, in December).
PFIC_SOURCE = "pfic_mark_to_market"
GROWTH_SOURCE = "foreign_account_growth"
FX_GAIN_SOURCE = "foreign_currency_loan_gain"
#: The sources of the entries the U.S. adds at the year's end (booked in December).
YEAR_END_SOURCES = frozenset({PFIC_SOURCE, GROWTH_SOURCE, FX_GAIN_SOURCE})
_PASSIVE_ADDITIONS = YEAR_END_SOURCES
#: A foreign fund's income the engine books with preferential character, which the U.S. taxes as ordinary.
_PFIC_TYPES = frozenset(
    {IncomeType.QUALIFIED_DIVIDEND, IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.SHORT_TERM_CAPITAL_GAIN}
)
_PFIC_SOURCES = frozenset({"dividend", "brokerage_sale"})
#: The election of the foreign earned income exclusion (Form 2555).
FEIE_ELECTION = "foreign_earned_income_exclusion"
#: The §6013(g)/(h) election to treat a non-resident alien spouse as a U.S. resident.
RESIDENT_SPOUSE_ELECTION = "nonresident_spouse_as_resident"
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


def us_election(person: Any, name: str, year: int) -> bool:
    """Whether the person made the U.S. election ``name`` for tax year ``year``."""
    profile = us_record(person)
    return profile is not None and bool(profile.election(name, year))


def _holds_us_status(person: Any, year: int, month: int) -> bool:
    return any(
        c.country == US and c.kind in US_PERSON_KINDS and c.held_at(year, month)
        for c in getattr(person, "citizenships", ())
    )


def _elected_resident(person: Any, year: int) -> bool:
    """Whether a non-resident alien married to a U.S. person is treated as a U.S. person for ``year`` by the
    §6013(g)/(h) election (:data:`RESIDENT_SPOUSE_ELECTION`, made by either spouse)."""
    spouse = getattr(person, "spouse", None)
    if spouse is None:
        return False
    if not any(us_election(member, RESIDENT_SPOUSE_ELECTION, year) for member in (person, spouse)):
        return False
    return any(_holds_us_status(spouse, year, m) or spouse.residence_at(year, m).country == US for m in range(1, 13))


def is_us_person(person: Any, year: int, month: int) -> bool:
    """Whether ``person`` is taxed by the U.S. on worldwide income in ``year``-``month`` wherever they live: a citizen,
    a green-card holder, or a spouse under the joint-filing election."""
    return _holds_us_status(person, year, month) or _elected_resident(person, year)


def us_kinds(person: Any, year: int) -> "list[ConnectionKind]":
    """The U.S. connection kind of each month of ``year`` (index 0 is January), see the module docstring."""
    timeline = getattr(person, "_residency", None)
    if timeline is not None and len(timeline) == 1 and timeline[0][1].country == US:
        return [RESIDENT] * 12  # one residence, in the U.S.: resident every month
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


def _coverage_rules(country: str) -> Any:
    """The coverage rules of the totalization agreement between the U.S. and ``country``, or None."""
    from ...countries.treaties import treaty_for

    treaty = treaty_for(US, country)
    agreement = treaty.totalization if treaty is not None else None
    return getattr(agreement, "coverage", None)


def us_covers(
    person: Any,
    *,
    self_employed: bool,
    work: str,
    employer: str,
    year: int,
    month: int,
    posted: "tuple[int, int] | None" = None,
    by_agreement: bool = False,
) -> bool:
    """Whether U.S. Social Security and Medicare (FICA, or the SECA tax) cover ``person``'s work in ``year``-``month``:
    performed in ``work``'s country for an employer (or a business) of ``employer``'s, by a detached worker posted
    since ``posted`` (``(year, month)``; None: not one).

    By U.S. law, an employee's work performed in the U.S. is covered whoever the employer (§3121(b)(A)); work abroad
    only for a U.S. citizen or resident working for an American employer (§3121(b)(B), §3121(h): a U.S. job) or for a
    foreign affiliate of one under a §3121(l) agreement (``by_agreement``: the job's ``covered_by_agreement``).
    Self-employment is covered for anyone but a non-resident alien (§1402(b)). A citizen or resident is a U.S. citizen
    or green-card holder, or a person living in the U.S. that month (the joint-filing election does not reach these
    taxes: Treas. Reg. §1.6013-6(a)(1)). A totalization agreement with the other country concerned (where the work
    is done, the employer's, or the residence) then assigns the work to one country (:class:`~life_model.
    public_pension.CoverageRules`); work it assigns to the other is exempt (§3101(c), §1401(c))."""
    lives = person.residence_at(year, month).country
    citizen_or_resident = lives == US or _holds_us_status(person, year, month)
    if self_employed:
        covered = citizen_or_resident
    elif work == US:
        covered = True
    else:
        covered = citizen_or_resident and (employer == US or by_agreement)
    if not covered:
        return False
    other = next((country for country in (work, employer, lives) if country != US), None)
    rules = _coverage_rules(other) if other is not None else None
    if rules is None:
        return True
    posted_months = None if posted is None else (year - posted[0]) * 12 + month - posted[1] + 1
    country = rules.covering_country(
        frozenset({US, other}), self_employed=self_employed, work=work, employer=employer, residence=lives,
        posted_months=posted_months,
    )  # fmt: skip
    return country in (None, US)


def _entry_work(entry: IncomeEntry) -> "tuple[str, str, tuple[int, int] | None, bool]":
    """``(work country, employer country, posting start, covered by the employer's U.S. agreement)`` of a pay entry (a job's: :meth:`Job.income_source
    <life_model.work.job.Job.income_source>`)."""
    work = entry.source_country or US
    attributes = entry.attributes or {}
    posted = attributes.get("posted")
    start = None if posted is None else (int(posted[:4]), int(posted[5:7]))
    by_agreement = US in attributes.get("covered_by_agreement", "").split()
    return work, attributes.get("employer_country", work), start, by_agreement


def fica_covered(person: Any, entry: IncomeEntry, year: int, month: int) -> bool:
    """Whether FICA applies to the wages ``entry`` books in ``year``-``month`` (:func:`us_covers`)."""
    work, employer, posted, by_agreement = _entry_work(entry)
    return us_covers(
        person, self_employed=False, work=work, employer=employer, year=year, month=month, posted=posted,
        by_agreement=by_agreement,
    )  # fmt: skip


def seca_covered(person: Any, entry: IncomeEntry, year: int, month: int) -> bool:
    """Whether the SECA tax applies to the self-employment income ``entry`` books in ``year``-``month``
    (:func:`us_covers`)."""
    work, employer, _posted, _by_agreement = _entry_work(entry)
    return us_covers(person, self_employed=True, work=work, employer=employer, year=year, month=month)


def job_covered(job: Any) -> bool:
    """Whether U.S. Social Security covers ``job``'s pay this month (:func:`us_covers`), in a model with more than one
    country (always, in a U.S.-only one)."""
    model = job.model
    if not model.multi_country:
        return True
    work, attributes = job.income_source()
    entry = IncomeEntry(IncomeType.WAGES, 0.0, source_country=work, attributes=attributes)
    work, employer, posted, by_agreement = _entry_work(entry)
    return us_covers(
        job.owner, self_employed=job.self_employed, work=work, employer=employer, year=model.year,
        month=model.month, posted=posted, by_agreement=by_agreement,
    )  # fmt: skip


class USIncomeView:
    """What the U.S. return sees of one person's income ledger (see the module docstring), for the model's current
    year. The ledger calls it (``IncomeLedger.view``) on its entries, already in dollars; :meth:`keeps` says whether
    a raw entry is among those seen."""

    def __init__(self, person: Any):
        self.person = person
        self._year: int | None = None
        self._timelines: tuple = (None, None)
        self._kinds: list[ConnectionKind] = []

    @property
    def kinds(self) -> "list[ConnectionKind]":
        """The year's U.S. connection kind of each month (index 0 is January), read again after a change to the
        person's or the spouse's residence timeline (a move replaces the timeline)."""
        person = self.person
        year = person.model.year
        spouse = getattr(person, "spouse", None)
        timelines = (getattr(person, "_residency", None), getattr(spouse, "_residency", None))
        if year != self._year or any(a is not b for a, b in zip(timelines, self._timelines, strict=True)):
            self._year = year
            self._timelines = timelines
            self._kinds = us_kinds(person, year)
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

    def self_employment_covered(self) -> float:
        """The self-employment income of the year the SECA tax applies to (:func:`seca_covered`), in dollars."""
        person = self.person
        year = person.model.year
        total = 0.0
        for entry in person.income.legacy_entries():
            if entry.income_type is not IncomeType.SELF_EMPLOYMENT:
                continue
            month = entry.month if entry.month is not None else person.model.month
            if seca_covered(person, entry, year, month):
                total += entry.amount
        return total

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
        us_person = self.us_person
        set_aside, rebooked = self.withdrawals() if us_person else (frozenset(), [])
        for entry in (*entries, *rebooked) if rebooked else entries:
            if not self.keeps(entry):
                continue
            month = entry.month if entry.month is not None else person.model.month
            if us_person and entry.source_country not in (None, US):
                if entry.source in set_aside and not any(entry is r for r in rebooked):
                    continue  # booked again under the U.S. treatment
                if entry.income_type in _PFIC_TYPES and entry.source in _PFIC_SOURCES:
                    entry = replace(entry, income_type=IncomeType.ORDINARY)
                if self.kind_in(month) is RESIDENT:
                    included = residence_inclusion(US, entry)
                    if included != 1.0:
                        entry = replace(entry, amount=entry.amount * included, gross=entry.gross * included)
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
        if us_person:
            seen.extend(self.added_entries())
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

    # -- a U.S. person's foreign accounts and loans --------------------------------------------------

    @property
    def us_person(self) -> bool:
        """Whether the person is a U.S. person at the year's end (not a non-resident alien in December): the
        foreign-account, PFIC and foreign-currency rules apply to the year."""
        return self.kinds[11] is not NONRESIDENT

    @property
    def taxed_months(self) -> int:
        return sum(1 for kind in self.kinds if kind is not NONRESIDENT)

    def foreign_accounts(self) -> "list[tuple[Any, str]]":
        """The person's registered accounts of another country's kinds, each with the source of its U.S.
        treatment (``"treaty"`` or ``"default"``; accounts with no U.S. view are left out)."""
        from ...cross_border import accounts_of_the_year
        from . import tax_system

        year = self.person.model.year
        found = []
        for account in accounts_of_the_year(self.person):
            if account.kind.country == US:
                continue
            source = tax_system.US_TAX_SYSTEM.treatment_source(account.kind, self.person, year)
            if source in ("treaty", "default"):
                found.append((account, source))
        return found

    def withdrawals(self) -> "tuple[frozenset[str], list[IncomeEntry]]":
        """The U.S. booking of the person's foreign-account withdrawals: the kinds it taxes differently from their
        own country, whose booked entries it sets aside, and the entries in their place, in dollars
        (:func:`~life_model.cross_border.withdrawal_entries` under the U.S. treatment: a treaty-deferred account's
        earnings are income and its contributions come out free, a default-treated account's withdrawals are free).
        A pension's contributions the U.S. gives no basis for (:meth:`excluded_basis_share`) are income too."""
        from ...cross_border import withdrawal_entries
        from . import tax_system
        from .income_rules import entry_in_usd

        model = self.person.model
        codes, entries = withdrawal_entries(tax_system.US_TAX_SYSTEM, self.person, model.year)
        fx = model.fx
        booked = [entry_in_usd(entry, fx) for entry in entries]
        for account, source in self.foreign_accounts():
            share = self.excluded_basis_share(account) if source == "treaty" else 0.0
            if share <= 0:
                continue
            for withdrawal in account.distributions:
                if withdrawal.basis > 0:
                    booked.append(
                        entry_in_usd(
                            IncomeEntry(
                                IncomeType.PRETAX_DISTRIBUTION,
                                withdrawal.basis * share,
                                source=account.kind.code,
                                month=withdrawal.month,
                                currency=account.currency,
                                source_country=account.jurisdiction.country,
                                year=model.year,
                            ),
                            fx,
                        )
                    )
        return codes, booked

    def excluded_basis_share(self, account: Any) -> float:
        """The share of a treaty-deferred foreign pension's contributions the U.S. gives no basis for, set the first
        year the person is a U.S. person: none for a person who was a U.S. person from before the run (every
        contribution was a U.S. person's, which the U.S. did not deduct); for one who became a U.S. person later,
        all of it when the pension's own country deducted the contributions (IRC §72(w): pay that no country taxed
        gives no basis), none otherwise. Contributions made while a U.S. person are taken to share it."""
        profile = us_profile(self.person)
        key = account.unique_id
        if key not in profile.foreign_pension_basis:
            model = self.person.model
            share = 0.0
            if not _holds_us_status(self.person, model.start_year, model.start_month):
                from .. import get_country

                own = get_country(account.kind.country).tax_system
                treatment = own.treatment(account.kind, self.person, model.year) if own is not None else None
                if treatment is not None and treatment.contribution_deductible:
                    share = 1.0
            profile.foreign_pension_basis[key] = share
        return profile.foreign_pension_basis[key]

    def foreign_brokerage(self) -> "list[tuple[Any, float]]":
        """The taxable brokerage accounts outside the U.S. the person owns, each with their share of it (funds: PFICs for a
        U.S. person): their own, and half of one held jointly, whichever owner it is titled to."""
        person = self.person
        if person.is_deceased:
            return []  # what the last return has of them is settled at the death (end_fund_at_death)
        titled = person.brokerage_accounts
        accounts = person.model.registries.brokerage_accounts.get_all_items()
        joint = [a for a in accounts if a.joint_owner is person and not any(a is mine for mine in titled)]
        return [
            (account, sum(share for owner, share in account.income_owners() if owner is person))
            for account in (*titled, *joint)
            if account.jurisdiction.country != US
        ]

    @staticmethod
    def unrealized(account: Any) -> float:
        """The unrealized gain of a foreign fund ``account``, in dollars."""
        from ...cross_border import LotBasis

        if account.currency == US_TAX_CURRENCY:
            return account.balance - account.cost_basis
        value = account.model.fx.convert(account.balance, account.currency, US_TAX_CURRENCY)
        return value - LotBasis(US_TAX_CURRENCY).cost(account)

    def pfic_inclusion(self, account: Any, share: float = 1.0) -> float:
        """The year's mark-to-market inclusion of the person's ``share`` of a foreign fund account (IRC §1296), in dollars:
        the change in its unrealized gain since the last year's end (its value at this month's rate less its dollar
        basis: each lot's cost at the rate of the month it was bought, the run's first month for a lot bought before the
        run), a loss only up to the earlier inclusions not yet reversed. Its dividends and realized gains are ordinary
        income too, so the year's total is the fund's return. The first one of somebody who took the fund over has what a U.S.
        person left untaxed (:func:`end_fund_at_death`)."""
        profile = us_profile(self.person)
        change = self.unrealized(account) * share - profile.pfic_unrealized.get(account.unique_id, 0.0)
        change += _left_untaxed(self.person.model).get(account.unique_id, 0.0)
        if change < 0:
            change = max(change, -profile.pfic_inclusions.get(account.unique_id, 0.0))
        return change

    def fx_gains(self) -> "list[float]":
        """The year's exchange gains, in dollars, on repaying each of the person's loans in another currency
        (:func:`~life_model.cross_border.liability_fx_gain` measured against the year's average rate): the principal
        repaid this year (scheduled payments, extra principal, and a payoff at a sale or refinance) by the month it
        was borrowed, at that month's rate less the year's average rate. Each loan's year is one transaction."""
        from ...base_classes import Loan

        model = self.person.model
        gains = []
        for agent in model.agents:
            if not isinstance(agent, Loan) or agent.person is not self.person:
                continue
            currency = getattr(agent, "currency", None)
            if currency in (None, US_TAX_CURRENCY):
                continue
            average = model.fx.annual_average(currency, US_TAX_CURRENCY, model.year)
            gain = 0.0
            for borrowed, principal in agent.principal_repaid_by_origination.items():
                if principal <= 0:
                    continue
                month = borrowed or (model.start_year, model.start_month)
                gain += principal * (model.fx.rate(currency, US_TAX_CURRENCY, *tuple(month)) - average)
            if gain:
                gains.append(gain)
        return gains

    def added_entries(self) -> "list[IncomeEntry]":
        """The income the U.S. adds for a U.S. person: each foreign fund's mark-to-market inclusion, the growth of a
        default-treated foreign account (prorated by the months the U.S. taxes worldwide income), and the
        taxable exchange gain on repaying a foreign-currency loan (:data:`US_FX_GAIN_RULE`), all ordinary, in
        December."""
        from ...cross_border import annual_growth

        model = self.person.model
        added = []
        for account, share in self.foreign_brokerage():
            inclusion = self.pfic_inclusion(account, share)
            if inclusion:
                added.append(_december(inclusion, PFIC_SOURCE, account.jurisdiction.country))
        for country, amount in us_profile(self.person).pfic_sold_in_last_year:
            added.append(_december(-amount, PFIC_SOURCE, country))
        for account, source in self.foreign_accounts():
            if source != "default":
                continue
            growth = annual_growth(account) * self.taxed_months / 12
            if account.currency != US_TAX_CURRENCY:
                growth = model.fx.convert(growth, account.currency, US_TAX_CURRENCY)
            if growth:
                added.append(_december(growth, GROWTH_SOURCE, account.kind.country))
        gain = US_FX_GAIN_RULE.taxable_amount(self.fx_gains())
        if gain:
            added.append(_december(gain, FX_GAIN_SOURCE, self.person.residence_at(model.year, 12).country))
        return added

    def record(self) -> None:
        """Write the settled year's foreign fund state: each fund's unrealized gain taxed so far and its net
        inclusions."""
        if not self.us_person:
            return
        profile = us_profile(self.person)
        for account, share in self.foreign_brokerage():
            inclusion = self.pfic_inclusion(account, share)
            key = account.unique_id
            left = _left_untaxed(self.person.model).pop(key, 0.0)
            profile.pfic_unrealized[key] = profile.pfic_unrealized.get(key, 0.0) + inclusion - left
            profile.pfic_inclusions[key] = profile.pfic_inclusions.get(key, 0.0) + inclusion
        for account, source in self.foreign_accounts():
            if source == "treaty":
                self.excluded_basis_share(account)

    def _exclusion(self, earned_abroad: float) -> float:
        """The foreign earned income the person's Form 2555 election excludes: the foreign-source wages and
        self-employment income of the months abroad, up to the year's limit prorated by those months (0 without the
        election, or without the year's limit in the config)."""
        year = self.person.model.year
        if earned_abroad <= 0 or not us_election(self.person, FEIE_ELECTION, year):
            return 0.0
        exclusion = feie(self.person.model, year)
        if exclusion is None:
            return 0.0
        return exclusion.excluded(earned_abroad, year, self.abroad_months)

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


def _left_untaxed(model: Any) -> dict[int, float]:
    """What the foreign funds of U.S. persons who died had risen since the last inclusion, in dollars, by the account's
    ``unique_id``, until the taker's first inclusion has it."""
    return model.country_state(US).setdefault("pfic_left_untaxed", {})


def end_fund_at_death(decedent: Any, account: Any, share: float) -> None:
    """End the mark-to-market of the ``share`` of a foreign fund ``account`` that ``decedent``, a U.S. person, leaves, before its
    basis moves to its value (once; nothing for any other account).

    The last return has the gains of the year's sales less what was already included of what was sold: the part of the earlier
    inclusions that the realized gain is of the realized and the unrealized gain (the engine's lots of an account rise alike). The
    fund is not marked at the death. The rest of the adjusted basis is the taker's, unless the value is less (IRC §1296(i), 26 CFR
    §1.1296-1(d)(4)): what the fund had risen since the last inclusion is in the first inclusion of a taker who is a U.S. person."""
    model = decedent.model
    profile, key = us_profile(decedent), account.unique_id
    if key in profile.pfic_ended or account.jurisdiction.country == US or not hasattr(account, "lots"):
        return
    if not is_us_person(decedent, model.year, model.month):
        return
    profile.pfic_ended.add(key)
    included = profile.pfic_unrealized.pop(key, 0.0)
    realized = sum(
        model.fx.convert(entry.amount, entry.currency, US_TAX_CURRENCY, when=(model.year, entry.month or model.month))
        for entry in decedent.income.entries
        if entry.origin is account and entry.income_type in _PFIC_TYPES and entry.source == "brokerage_sale"
    )
    unrealized = USIncomeView.unrealized(account) * share
    whole = realized + unrealized
    part = 0.0 if not realized else min(1.0, max(0.0, realized / whole)) if whole else 1.0
    if included * part:
        profile.pfic_sold_in_last_year.append((account.jurisdiction.country, included * part))
    risen = unrealized - included * (1.0 - part)
    if risen > 0:
        _left_untaxed(model)[key] = risen


def _december(amount: float, source: str, country: str) -> IncomeEntry:
    return IncomeEntry(
        IncomeType.ORDINARY, amount, source=source, month=12, currency=US_TAX_CURRENCY, source_country=country
    )


def us_category(entry: IncomeEntry) -> str:
    """The income category of ``entry`` for the U.S. return: :func:`~life_model.cross_border.income_category`, with
    the U.S. additions in the passive basket (a fund's mark-to-market inclusion, a foreign account's growth, a
    loan's exchange gain) and a foreign fund's sale as capital gains."""
    if entry.source in _PASSIVE_ADDITIONS:
        return "dividends"
    if entry.source == "brokerage_sale" and entry.income_type is IncomeType.ORDINARY:
        return "capital_gains"
    return income_category(entry)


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

    def eitc_allowed(self) -> bool:
        """Whether the return may claim the earned income credit: the head's main home is in the U.S. for more than
        half the year (§32(c)(1)(A)(ii)(I); a qualifying child's too, §32(c)(3)(C), and the children live with the
        head), no member excludes foreign earned income (§32(c)(1)(C)), and none is a non-resident alien in any month
        (§32(c)(1)(D); the joint-filing election makes a spouse a U.S. person)."""
        if self.excluded > 0 or self.dual_status:
            return False
        head = self.unit.members[0]
        year = head.model.year
        return sum(head.residence_at(year, month).country == US for month in range(1, 13)) > 6

    def foreign_income(self) -> "dict[str, float]":
        """The return's foreign-source income by income category, in dollars, as the return sees it (before the
        exclusion)."""
        income: dict[str, float] = {}
        for member in self.unit.members:
            for entry in member.income.legacy_entries():
                if entry.source_country in (None, US):
                    continue
                category = us_category(entry)
                income[category] = income.get(category, 0.0) + entry.amount
        return income

    @contextmanager
    def with_foreign_sale(self, sale: "list[tuple[Any, IncomeEntry]]"):
        """The previewed ``sale`` (long- and short-term gain entries, in dollars) with what it takes from the members'
        foreign funds booked while the context lasts, as settlement will find it: the gain on each lot sold on its owners'
        ledgers, and the fund's lots and balance without what is sold, whose gain its mark-to-market inclusion then no
        longer has. Gives the entries for the rest of the sale: each member's share of the gains the return sees
        (:meth:`USIncomeView.keeps`). A return that sees all of a sale without a foreign fund gets ``sale`` itself."""
        from ...cross_border.accounts import ProspectiveSale
        from ...tax.income import preserved_income

        sales = {id(entry.origin): entry.origin for _, entry in sale if isinstance(entry.origin, ProspectiveSale)}
        parts = [part for one in sales.values() for part in one.parts()]
        views = {id(view.person): view for view in self.views()}
        funds = {id(a) for view in views.values() if view.us_person for a, _ in view.foreign_brokerage()}

        def sees(owner: Any, account: Any) -> bool:
            view, country = views.get(id(owner)), account.jurisdiction.country
            return view is None or view.keeps(
                IncomeEntry(IncomeType.LONG_TERM_CAPITAL_GAIN, 0.0, source_country=country)
            )

        mine = [
            [(owner, share) for owner, share in account.income_owners() if owner in self.unit.members]
            for account, _ in parts
        ]
        if not any(
            id(account) in funds or not all(sees(owner, account) for owner, _ in owners)
            for (account, _), owners in zip(parts, mine, strict=True)
        ):
            yield sale
            return
        fx = self.unit.members[0].model.fx
        rest: list[tuple[Any, IncomeEntry]] = []
        held = []
        owners = {id(who): who for account, _ in parts for who, _ in account.income_owners()}
        with preserved_income([*self.unit.members, *(o for o in owners.values() if o not in self.unit.members)]):
            try:
                for (account, amount), ours in zip(parts, mine, strict=True):
                    kinds = (IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.SHORT_TERM_CAPITAL_GAIN)
                    gains = list(zip(kinds, account.preview_gain(amount), strict=True))
                    if id(account) in funds:
                        for kind, gain in gains:
                            if gain:
                                account.add_income(kind, gain, source="brokerage_sale")
                        held.append((account, account.lots, account.balance))
                        account.lots = account.lots_after(amount)
                        account.balance -= amount
                        continue
                    for owner, share in ours:
                        if not sees(owner, account):
                            continue
                        for kind, gain in gains:
                            dollars = fx.convert(gain * share, account.currency, US_TAX_CURRENCY)
                            rest.append((owner, IncomeEntry(kind, dollars, currency=US_TAX_CURRENCY)))
                yield rest
            finally:
                for account, lots, balance in reversed(held):
                    account.lots, account.balance = lots, balance

    def by_source(self) -> "dict[tuple[str, str], float]":
        """The return's income by ``(income category, source country)``, in dollars (the exclusion out)."""
        income: dict[tuple[str, str], float] = {}
        for member in self.unit.members:
            for entry in member.income.legacy_entries():
                if entry.source == EXCLUSION_SOURCE:
                    continue
                key = (us_category(entry), entry.source_country or US)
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
        from .tax.federal import capital_gains_tax, federal_income_tax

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
        """The year's Form 1116 credit against ``tax`` (the regular tax and the AMT), whose carryovers :meth:`record`
        keeps (:meth:`credit_against`)."""
        figures = self.credit_against(tax, income)
        if figures is not None:
            self.credit = figures
        return figures

    def credit_against(self, tax: float, income: float) -> Any:
        """The foreign tax credit of a return whose tax is ``tax``, on ``income`` (the return's
        total income): by category, the foreign tax passed in (the part on excluded income disallowed, §911(d)(6))
        up to the U.S. tax on the foreign-source share, with the head's carryovers. The income a treaty re-sources is
        foreign-source in a separate category for each treaty and category (:func:`resourced_category`), with the
        residence country's tax on it. None without foreign tax or carryovers."""
        head = us_profile(self.unit.members[0])
        inputs = self.inputs
        if not inputs.foreign_tax and not head.foreign_tax_carryovers and not head.foreign_tax_unused_limits:
            return None
        before = self.foreign_income()
        excluded = self.excluded
        baskets = US_FOREIGN_TAX_CREDIT.by_category(before.items())
        if excluded:
            basket = US_FOREIGN_TAX_CREDIT.category_of("wages")
            baskets[basket] = baskets.get(basket, 0.0) - excluded
        separate: dict[str, float] = {}
        on_resourced: dict[tuple[str, str], float] = {}
        for (country, category), (amount, paid_on) in inputs.resourced_from.items():
            name = resourced_category(US_FOREIGN_TAX_CREDIT.category_of(category), country)
            baskets[name] = baskets.get(name, 0.0) + amount
            separate[name] = separate.get(name, 0.0) + paid_on
            on_resourced[(country, category)] = paid_on
        paid = [
            (category, amount - on_resourced.get((country, category), 0.0))
            for (country, category), amount in inputs.foreign_tax.items()
        ]
        exclusion = feie(self.unit.members[0].model, self.unit.members[0].model.year) if excluded else None
        if exclusion is not None:
            paid = exclusion.creditable(paid, before, excluded, US_FOREIGN_TAX_CREDIT.category_of)
        paid.extend(separate.items())
        carried = (*head.foreign_tax_carryovers, *head.foreign_tax_unused_limits)
        ftc = _foreign_tax_credit((*separate, *(name for name in carried if RESOURCED in name.split(":"))))
        return ftc.figure(
            tax=tax, income=income, foreign_income=baskets, foreign_tax=ftc.by_category(paid), profile=head,
            year=self.unit.members[0].model.year,
        )  # fmt: skip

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
        """Write the settled year's credit carryovers to the head's U.S. profile, and each member's foreign-account
        state (:meth:`USIncomeView.record`)."""
        if self.credit is not None:
            US_FOREIGN_TAX_CREDIT.record(us_profile(self.unit.members[0]), year, self.credit)
        for view in self.views():
            view.record()

    def recorded_once(self, record: "Callable[[], None]") -> "Callable[[], None]":
        """``record``, which writes the return's yearly stats, without the capital gains of a member who lived abroad in the
        year when their residence country's return has reported some (``Person.stat_capital_gains``): the two returns
        have the same gains, and this one has a foreign fund's as ordinary income."""

        def recorded() -> None:
            abroad = [view.person for view in self.views() if view.crosses]
            holders = [who for member in abroad for who in (member, member.settled_by) if who is not None]
            reported = [(who, who.stat_capital_gains) for who in holders if who.stat_capital_gains]
            record()
            for who, gains in reported:
                who.stat_capital_gains = gains

        return recorded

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
