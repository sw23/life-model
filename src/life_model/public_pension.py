# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The public-pension protocol and its records.

A country pack lists its public pension programs in ``Country.public_pensions``. Each is a
:class:`PublicPension`: a program (``"social_security"``) of one country, paying in one currency, with its
eligibility, claim-age range and adjustment, benefit, spousal and survivor rules, indexation and a per-person
record. :class:`PublicPensionDefaults` supplies the optional parts.

**Records** are per program and per person, kept in the program country's
:class:`~life_model.people.country_profile.CountryProfile` (``profile.pension_records[program]``):

* a :class:`CoverageRecord` holds covered earnings by year and, where the program counts them, contribution
  months. Jobs write it: each payment's covered earnings go to the record of every program the job's own country's
  tax system says covers it (:meth:`TaxSystem.covered_earnings <life_model.tax_system.TaxSystem.covered_earnings>`),
  whether or not the job withholds;
* a :class:`ResidenceRecord` is derived from the residence timeline (``Person.residence_years``).

A person's claim on a program is an agent that pays the benefit: U.S. Social Security's is
:class:`~life_model.countries.us.agents.social_security.SocialSecurity`, any other program's a generic
:class:`~life_model.insurance.public_pension.PublicPensionClaim`. Both register in
``person.public_pension_claims`` under the program, and ``person.claim_public_pension(program)`` claims now.

**Totalization.** A treaty may link two programs (``Treaty.totalization``, a :class:`Totalization`):
:meth:`PublicPensionDefaults.eligible` then counts the other program's periods when the program's own are short
(:func:`totalized_periods`), and the benefit of a person eligible only that way is the program's benefit on the
combined periods times its own share of them (:meth:`PublicPensionDefaults.payable_benefit`; a program overrides
:meth:`~PublicPensionDefaults.benefit_for_periods` when its formula is not proportional to its periods). No packaged
treaty carries the data; without it a program counts only its own record.

**Payment abroad** is the program's rule (:meth:`PublicPensionDefaults.payable_abroad`): with
``abroad_minimum_years``, a person living outside the program's country is paid only on that many years of its own
record.

Taxing a benefit is each tax system's job (the U.S. §86 is in the U.S. filing unit): a benefit is booked as
``IncomeType.SS_BENEFIT`` ("public pension benefit"), in the program's currency, sourced in its country.
"""

import math
from collections.abc import Callable, Iterable, Mapping
from copy import copy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from .people.person import Person

__all__ = [
    "CoverageRecord",
    "CoverageRules",
    "CoveredYear",
    "PublicPension",
    "PublicPensionDefaults",
    "ResidenceRecord",
    "Totalization",
    "UnknownPublicPensionError",
    "get_public_pension",
    "public_pension_programs",
    "record_covered_earnings",
    "totalization_between",
    "totalized_periods",
]

YearMonth = tuple[int, int]


class UnknownPublicPensionError(ValueError):
    """A program name no registered country lists in ``Country.public_pensions``."""


# --------------------------------------------------------------------------------------------------
# Records
# --------------------------------------------------------------------------------------------------


class CoveredYear:
    """One year of a :class:`CoverageRecord`: the covered ``amount`` (the program's currency) and, for a program
    that counts them, the contribution ``months`` (None otherwise)."""

    months: int | None = None

    def __init__(self, year: int, amount: float, months: int | None = None):
        self.year = year
        self.amount = amount
        if months is not None:
            self.months = months

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.year}, {self.amount!r})"


class CoverageRecord:
    """A person's covered earnings in one program, by year (and contribution months, where counted).

    ``entries`` is the list of year records (``entry_type``, :class:`CoveredYear` by default), in the order they
    were added: the history a statement gave first, then the simulated years. ``cap(year)``, when given, is the
    most a year can hold (the U.S. wage base): it clamps the given entries (copied where that changes them) and
    re-clamps the year's total after every addition.
    """

    kind = "coverage"

    def __init__(
        self,
        program: str,
        country: str,
        *,
        entries: Iterable[Any] = (),
        entry_type: type = CoveredYear,
        cap: Callable[[int], float] | None = None,
    ):
        self.program = program
        self.country = country
        self.entry_type = entry_type
        self.cap = cap
        #: The year records, in the order added.
        self.entries: list = list(entries) if cap is None else self._capped(entries, cap)

    @staticmethod
    def _capped(entries: Iterable[Any], cap: Callable[[int], float]) -> list:
        """``entries`` with each year's total held to ``cap(year)``."""
        capped: list = []
        room: dict[int, float] = {}
        for entry in entries:
            left = room[entry.year] if entry.year in room else cap(entry.year)
            if entry.amount > left:
                entry = copy(entry)
                entry.amount = left
            room[entry.year] = left - entry.amount
            capped.append(entry)
        return capped

    def __repr__(self) -> str:
        return f"CoverageRecord({self.program!r}, {len(self.entries)} years)"

    def entry(self, year: int):
        """The (first) record of ``year``, or None."""
        return next((e for e in self.entries if e.year == year), None)

    def add(self, amount: float, year: int, *, months: int | None = None):
        """Add ``amount`` of covered earnings (and ``months`` of contributions) to ``year`` and return its record.

        A year without a record gets one; the year's total is then clamped to ``cap(year)``. A negative amount (a
        paycheck clawed back) lowers the year.
        """
        entry = self.entry(year)
        if entry is None:
            entry = self.entry_type(year, amount)
            self.entries.append(entry)
        else:
            entry.amount += amount
        if self.cap is not None:
            entry.amount = min(entry.amount, self.cap(year))
        if months:
            entry.months = min(12, (entry.months or 0) + months)
        return entry

    def earnings(self, year: int) -> float:
        """The covered earnings of ``year`` (0 without a record)."""
        return sum(e.amount for e in self.entries if e.year == year)

    def by_year(self) -> dict[int, float]:
        """``{year: covered earnings}``, in the order the years were added."""
        out: dict[int, float] = {}
        for e in self.entries:
            out[e.year] = out.get(e.year, 0.0) + e.amount
        return out

    def total(self, through: int | None = None) -> float:
        """The covered earnings of every year (through ``through``, when given)."""
        return sum(e.amount for e in self.entries if through is None or e.year <= through)

    def years_covered(self, through: int | None = None) -> int:
        """The years (through ``through``, when given) with covered earnings above zero."""
        return sum(1 for amount in self._through(through).values() if amount > 0)

    def contribution_months(self, through: int | None = None) -> int:
        """The contribution months recorded (through ``through``, when given)."""
        return sum(e.months or 0 for e in self.entries if through is None or e.year <= through)

    def _through(self, through: int | None) -> dict[int, float]:
        return {year: amount for year, amount in self.by_year().items() if through is None or year <= through}


class ResidenceRecord:
    """A person's residence in a program's country, derived from the residence timeline.

    ``years(through)`` is ``prior_years`` (residence before the run, which the timeline does not hold) plus the
    years lived in ``country`` since the person reached ``from_age`` (``Person.residence_years``), through the
    month ``through`` (default the current month).
    """

    kind = "residence"

    def __init__(
        self, program: str, country: str, person: "Person", *, from_age: float | None = None, prior_years: float = 0.0
    ):
        self.program = program
        self.country = country
        self.person = person
        self.from_age = from_age
        self.prior_years = prior_years

    def __repr__(self) -> str:
        return f"ResidenceRecord({self.program!r}, {self.country!r}, from_age={self.from_age!r})"

    def years(self, through: YearMonth | None = None) -> float:
        """The years of residence counted (months / 12)."""
        lived = self.person.residence_years(self.country, from_age=self.from_age, through=through)
        return self.prior_years + lived


# --------------------------------------------------------------------------------------------------
# The protocol
# --------------------------------------------------------------------------------------------------


@runtime_checkable
class PublicPension(Protocol):
    """A country's public pension program. Packs implement it with plain classes.

    ``claim`` is a person's claim on the program: an agent with ``person``, ``claim_age``, ``claim_period``
    (the first benefit's ``(year, month)``), ``statement_estimate`` and ``survivor_floor``.
    """

    #: The program's name, unique across countries (``"social_security"``).
    program: str
    #: The country code of the program.
    country: str
    #: The ISO 4217 code benefits are paid in.
    currency: str
    #: The display name (``"Social Security"``): the source of its benefit payments.
    name: str

    def record_for(self, person: Any) -> Any:
        """The person's record in this program (a :class:`CoverageRecord` or :class:`ResidenceRecord`), created
        the first time it is asked for."""
        ...

    def eligible(self, person: Any, year: int) -> bool:
        """Whether ``person`` qualifies for a benefit in ``year`` (their record, or with a totalization agreement,
        the periods of a linked program)."""
        ...

    def claim_range(self, person: Any) -> tuple[float, float]:
        """The earliest and latest claim ages."""
        ...

    def claim_ages(self, config: Any) -> "tuple[float, float] | None":
        """The earliest and latest claim ages from ``config`` (a ``FinancialConfig``) alone, without a person: what
        the validator checks a spec's claim against. None when they depend on the person (the validator then leaves
        the claim age to the build). A pack whose rule is not filled in raises
        :class:`~life_model.countries.CountryRuleMissing`."""
        ...

    def adjustment(self, claim: Any) -> float:
        """The factor on the benefit for claiming at ``claim.claim_age`` (early reduction, delayed credit)."""
        ...

    def benefit(self, claim: Any) -> float:
        """The claimant's own monthly benefit this month, in the program's currency, before the spousal benefit
        and the survivor floor."""
        ...

    def spousal(self, claim: Any) -> float:
        """The monthly spousal benefit paid on top of the claimant's own this month."""
        ...

    def survivor(self, deceased: Any) -> float:
        """The monthly floor a surviving spouse's benefit gets from the deceased's claim."""
        ...

    def indexation(self, year: int, currency: str | None = None, *, model: Any = None) -> float:
        """The percent benefits rise by from ``year`` to the next (the U.S. COLA), from ``model``'s economy when
        given."""
        ...

    def statement_estimate(self, claim: Any) -> float | None:
        """The program's own estimate of the monthly benefit (an SSA statement's), or None."""
        ...


class PublicPensionDefaults:
    """The protocol's optional parts, for a program class to inherit.

    The record is a :class:`CoverageRecord` (:meth:`new_record`) in the person's profile for the program's country;
    a person is eligible with ``minimum_years`` of record (0 by default), counting a linked program's periods under
    a totalization agreement; claims are allowed from ``earliest_claim_age`` to ``latest_claim_age`` with no
    adjustment; there is no spousal or survivor benefit and no indexation; the statement estimate is the claim's.
    """

    #: Years of record (covered years, or years of residence) needed for a benefit.
    minimum_years: float = 0.0
    #: Years of the program's own record needed for it to pay a person living outside its country (None: it pays
    #: abroad on any record).
    abroad_minimum_years: float | None = None
    earliest_claim_age: float = 0.0
    latest_claim_age: float = math.inf

    def new_record(self, person: Any) -> Any:
        return CoverageRecord(self.program, self.country)  # type: ignore[attr-defined]

    def record_for(self, person: Any) -> Any:
        records = person.connect_country(self.country).pension_records  # type: ignore[attr-defined]
        record = records.get(self.program)  # type: ignore[attr-defined]
        if record is None:
            record = records[self.program] = self.new_record(person)  # type: ignore[attr-defined]
        return record

    def periods(self, person: Any, year: int) -> float:
        """The years of record ``person`` has in ``year``: covered years, or years of residence (to the year's
        end, or the current month in the current year)."""
        record = self.record_for(person)
        if isinstance(record, ResidenceRecord):
            model = person.model
            through = None if year >= model.year else (year, 12)
            return record.years(through)
        return float(record.years_covered(year))

    def eligible(self, person: Any, year: int) -> bool:
        own = self.periods(person, year)
        if own >= self.minimum_years:
            return True
        return own + totalized_periods(self, person, year) >= self.minimum_years  # type: ignore[arg-type]

    def grant_survivor(self, claim: Any, deceased: Any) -> None:
        """Give ``claim``, the surviving spouse's, its survivor benefit at the death of ``deceased``'s owner: by default a
        floor on the monthly benefit once it starts, fixed at :meth:`survivor`. A program whose survivor benefit changes
        later, or starts on its own, overrides this."""
        claim.survivor_floor = max(claim.survivor_floor, self.survivor(deceased))  # type: ignore[attr-defined]

    def survivor_claim(self, survivor: Any, deceased: Any) -> Any:
        """The claim made at a death for ``survivor``, a spouse who has none on the program, so that
        :meth:`grant_survivor` can give it the benefit on the record of ``deceased`` (the claim of the one who died).
        By default none is made (None), and the survivor gets nothing."""
        return None

    def benefit_for_periods(self, claim: Any, periods: float) -> float | None:
        """The program's monthly benefit for ``claim`` had the person ``periods`` years of record, for a totalized
        benefit; None: the program's formula is proportional to its own periods (the benefit on the combined periods,
        prorated, is the benefit on its own)."""
        return None

    def payable_benefit(self, claim: Any) -> float:
        """The claimant's own monthly benefit: :meth:`benefit`, or, for a person eligible only through a
        totalization agreement, the program's benefit on the combined periods times its own share of them (the
        default pro-rata, through :meth:`benefit_for_periods`)."""
        own_benefit = self.benefit(claim)  # type: ignore[attr-defined]
        person = claim.person
        year = person.model.year
        own = self.periods(person, year)
        if own >= self.minimum_years:
            return own_benefit
        combined = own + totalized_periods(self, person, year)  # type: ignore[arg-type]
        theoretical = self.benefit_for_periods(claim, combined)
        if theoretical is None or combined <= 0:
            return own_benefit
        return theoretical * own / combined

    def payable_abroad(self, person: Any, year: int) -> bool:
        """Whether the program pays ``person`` while they live outside its country this month: with
        ``abroad_minimum_years``, only on that many years of its own record; without, always."""
        if self.abroad_minimum_years is None:
            return True
        return self.periods(person, year) >= self.abroad_minimum_years

    def claim_range(self, person: Any) -> tuple[float, float]:
        return self.earliest_claim_age, self.latest_claim_age

    def claim_ages(self, config: Any) -> "tuple[float, float] | None":
        return self.earliest_claim_age, self.latest_claim_age

    def adjustment(self, claim: Any) -> float:
        return 1.0

    def spousal(self, claim: Any) -> float:
        return 0.0

    def survivor(self, deceased: Any) -> float:
        return 0.0

    def indexation(self, year: int, currency: str | None = None, *, model: Any = None) -> float:
        return 0.0

    def statement_estimate(self, claim: Any) -> float | None:
        return getattr(claim, "statement_estimate", None)


# --------------------------------------------------------------------------------------------------
# The registry and coverage
# --------------------------------------------------------------------------------------------------


def public_pension_programs() -> tuple[PublicPension, ...]:
    """Every registered country's programs, in registry order."""
    from .countries import known_countries

    return tuple(program for country in known_countries() for program in (country.public_pensions or ()))


def get_public_pension(program: "str | PublicPension") -> PublicPension:
    """The registered program named ``program`` (a program object is returned as is).

    Raises :class:`UnknownPublicPensionError` for a name no registered country lists.
    """
    if not isinstance(program, str):
        return program
    for found in public_pension_programs():
        if found.program == program:
            return found
    known = ", ".join(p.program for p in public_pension_programs()) or "none"
    raise UnknownPublicPensionError(f"unknown public pension program {program!r} (known: {known})")


def record_covered_earnings(person: Any, credits: Iterable[Any], year: int) -> None:
    """Add each :class:`~life_model.tax_system.CoveredEarnings` in ``credits`` to ``person``'s record in its
    program, for ``year``."""
    for credit in credits:
        get_public_pension(credit.program).record_for(person).add(credit.amount, year, months=credit.months)


#: Where :class:`CoverageRules` put a self-employed person: the country of residence, or where the work is performed.
SELF_EMPLOYMENT_COVERAGE = ("residence", "work")


@dataclass(frozen=True)
class CoverageRules:
    """A totalization agreement's rules for work both countries' social security would cover: which one country's
    alone covers it, the other exempting it (each agreement has its own; the defaults are the usual pattern):

    * an employee is covered where the work is performed (territoriality), except a detached worker, an employee
      their employer sent to work in the other country (``Job(detached=True)``), who stays covered by the
      employer's country for the first ``detached_years`` of the posting (None: the agreement has no such rule);
    * a self-employed person is covered by the country of residence (``self_employment="residence"``) or where the
      work is performed (``"work"``).

    Work the rules do not place in either country (lived or performed in a third country) is left to each country's
    own law. The payroll systems read it (:meth:`covering_country`).
    """

    detached_years: float | None = 5.0
    self_employment: str = "residence"

    def __post_init__(self) -> None:
        if self.detached_years is not None and self.detached_years < 0:
            raise ValueError(f"CoverageRules.detached_years must be non-negative, got {self.detached_years!r}")
        if self.self_employment not in SELF_EMPLOYMENT_COVERAGE:
            raise ValueError(
                f"CoverageRules.self_employment must be one of {SELF_EMPLOYMENT_COVERAGE}, got {self.self_employment!r}"
            )

    def covering_country(
        self,
        pair: "frozenset[str]",
        *,
        self_employed: bool,
        work: str,
        employer: str,
        residence: str,
        posted_months: int | None = None,
    ) -> str | None:
        """The country of ``pair`` whose social security alone covers one month's work, or None when the rules do
        not place it in the pair: ``work`` is the country the work is performed in, ``employer`` the employer's (the
        business's, for self-employment), ``residence`` the worker's, and ``posted_months`` the months of a detached
        worker's posting so far, this one included (None: not a detached worker)."""
        if self_employed:
            country = residence if self.self_employment == "residence" else work
        elif (
            posted_months is not None
            and self.detached_years is not None
            and employer != work
            and posted_months <= self.detached_years * 12
        ):
            country = employer
        else:
            country = work
        return country if country in pair else None


@dataclass(frozen=True)
class Totalization:
    """A totalization agreement's data on a :class:`~life_model.countries.treaties.Treaty` (no packaged treaty
    carries one).

    ``programs`` lists the linked program pairs (each pair order-free). A program short of its own minimum then
    counts the linked program's periods for eligibility; the benefit is prorated by the program's own rule.

    ``coverage`` is the agreement's :class:`CoverageRules` (a mapping of its fields is accepted): which country's
    social security covers work both would cover. None: the agreement assigns none, and each country applies its own
    law.
    """

    programs: frozenset[frozenset[str]] = frozenset()
    coverage: "CoverageRules | None" = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "programs", frozenset(frozenset(pair) for pair in self.programs))
        coverage = self.coverage
        if isinstance(coverage, Mapping):
            coverage = CoverageRules(**dict(coverage))
            object.__setattr__(self, "coverage", coverage)
        if coverage is not None and not isinstance(coverage, CoverageRules):
            raise TypeError(
                f"Totalization.coverage must be a CoverageRules (or a mapping of its fields), got {coverage!r}"
            )

    def links(self, program_a: str, program_b: str) -> bool:
        """Whether the agreement links the two programs."""
        return frozenset((program_a, program_b)) in self.programs


def totalization_between(program_a: PublicPension, program_b: PublicPension) -> Totalization | None:
    """The totalization agreement linking two programs of different countries, or None (the default:
    no packaged treaty carries one)."""
    if program_a.country == program_b.country:
        return None
    from .countries.treaties import treaty_for

    treaty = treaty_for(program_a.country, program_b.country)
    agreement = treaty.totalization if treaty is not None else None
    if agreement is None or not agreement.links(program_a.program, program_b.program):
        return None
    return agreement


def totalized_periods(program: PublicPensionDefaults, person: Any, year: int) -> float:
    """The periods ``person`` has in ``year`` in the programs a totalization agreement links to ``program``."""
    total = 0.0
    for other in public_pension_programs():
        if other is program or totalization_between(program, other) is None:  # type: ignore[arg-type]
            continue
        periods = getattr(other, "periods", None)
        if periods is not None:
            total += periods(person, year)
    return total
