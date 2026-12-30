# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Canada's public pensions: the Canada Pension Plan (``ca_cpp``) and Old Age Security (``ca_oas``).

Both are :class:`~life_model.public_pension.PublicPension` programs paid in CAD through the generic
``PublicPensionClaim``. A pension starts the month after the birthday month of the claim age (Canada Pension Plan,
s.2(2); Old Age Security Act, s.8(1)): claiming in the month of the 65th birthday, the first payment is the next
month's and carries no adjustment.

* **CPP** is a coverage pension: its record is a :class:`~life_model.public_pension.CoverageRecord` of pensionable
  earnings, which jobs in Canada write through the tax system, each year up to its maximum. The arithmetic is
  :mod:`~life_model.countries.ca.cpp`'s; :class:`CanadaPensionPlan` applies it to a person. The pension comes from the
  first of these the person has (:class:`~life_model.countries.ca.profile.CPPStanding`): the amount already paid when
  the run starts, a statement's pension at 65 (which grows with the average of the yearly maximums until the pension
  starts), or the record (the years before the run and the simulated ones). Work after the pension starts adds a
  post-retirement benefit each January, whichever it is.
* **The survivor's pension** is paid by an agent of its own
  (:class:`~life_model.countries.ca.survivor_pension.CPPSurvivorPension`), from the month after the death, whether or not either spouse had claimed (:func:`settle_cpp_at_death`).
* **Indexation.** A CPP benefit in payment rises each January by the published increase, and past the last published
  year by the CAD inflation of the year before (never less than zero).
* **OAS** is a residence pension: its record is a :class:`~life_model.public_pension.ResidenceRecord` of years
  lived in Canada, with the years before the run (``Person.prior_residence``) as ``prior_years``. The arithmetic is
  :mod:`~life_model.countries.ca.oas`'s; :class:`OldAgeSecurity` applies it. The full pension changes each quarter, as the
  law has it: the published quarters, then a quarter's worth of the CAD inflation each time. Part of it is recovered on
  the return of someone with a high income (:func:`~life_model.countries.ca.t1.federal_return`, line 42200), and withheld
  from the payments by an earlier year's return (:meth:`OldAgeSecurity.recovery_withheld`). It ends with the month of
  death, and leaves nothing to a survivor.
* **Not modeled for OAS:** the Guaranteed Income Supplement and the Allowances, which a household that would get them is
  warned of (:mod:`~life_model.countries.ca.supplements`); the full pension the transitional rules give someone who lived
  in Canada before July 1977 with fewer than 40 years (s.3(1)(b): state 40 years at the claim); payment for months before the application;
  and a pension for someone short of ten years under a social security agreement.
"""

import math
from collections.abc import Callable
from typing import Any

from ...ledger import FlowKind
from ...public_pension import CoverageRecord, PublicPensionDefaults, ResidenceRecord
from ...tax.income import IncomeType
from .calendar import BENEFIT_YEAR
from .config import CAPensionsYear
from .cpp import (
    MONTHS,
    CPPYears,
    Parts,
    age_factor,
    month_reached,
    post_retirement,
    qualifies,
    retirement_parts,
    survivor_amount,
)
from .estate import heir_of
from .facts import year_law
from .oas import first_qualified, pension_share, whole_years
from .payroll import pensionable_months
from .profile import CPPSpouse, CPPStanding, OASStanding, ca_profile
from .t1 import pct, recovery_tax

__all__ = [
    "CA_CPP",
    "CA_OAS",
    "CanadaPensionPlan",
    "OldAgeSecurity",
    "cpp_years",
    "pensions_law",
    "settle_cpp_at_death",
]


def pensions_law(person: Any, year: int) -> CAPensionsYear:
    """The CPP and OAS values of ``year``."""
    law = year_law(person, year).pensions
    if law is None:
        raise LookupError(f"Canada's tax_years table has no pensions values for {year}")
    return law


def _now(model: Any) -> int:
    return model.year * MONTHS + model.month - 1


def _birth(person: Any) -> int:
    return person.birth_year * MONTHS + person.birth_month - 1


def _run_start(model: Any) -> int:
    return model.start_year * MONTHS + model.start_month - 1


def _price_increase(model: Any, year: int) -> float:
    """The CAD inflation, percent, an amount rises by from ``year`` to the next, past the published ones."""
    return max(0.0, model.economy.inflation(year, currency="CAD"))


def cpp_years(person: Any) -> CPPYears:
    """The CPP's yearly figures for ``person``'s model: the history's, then the year table's (projected past its end)."""
    config = person.model.country_config("CA")
    history, first = config.cpp_history, config.published_years()[0]

    def payroll(year: int):
        return year_law(person, year).payroll

    def ympe(year: int) -> float:
        # An average reaching back before the plan's first year has that year's maximum.
        return history.ympe[max(year, min(history.ympe))] if year < first else payroll(year).cpp_ympe

    def yampe(year: int) -> float | None:
        return history.yampe.get(year) if year < first else payroll(year).cpp2_yampe

    def exemption(year: int) -> float:
        return history.basic_exemption[year] if year < first else payroll(year).cpp_basic_exemption

    counted = history.first_additional_counted_pct

    def first_counted(year: int) -> float:
        return 0.0 if year < min(counted) else pct(counted[year]) if year in counted else 1.0

    return CPPYears(ympe, yampe, exemption, first_counted, min(history.ympe))


class CanadaPensionPlan(PublicPensionDefaults):
    """The Canada Pension Plan (see the module docstring)."""

    program = "ca_cpp"
    country = "CA"
    currency = "CAD"
    name = "Canada Pension Plan"
    feature = "cpp"

    # -- the record -----------------------------------------------------------------------------------

    def new_record(self, person: Any) -> CoverageRecord:
        """A coverage record of pensionable earnings by year, each up to the year's highest maximum."""
        years = cpp_years(person)

        def most(year: int) -> float:
            additional = years.yampe(year)
            return years.ympe(year) if additional is None else additional

        return CoverageRecord(self.program, self.country, cap=most)

    @staticmethod
    def standing(person: Any) -> CPPStanding:
        """What the person's CPP is figured on besides the record."""
        return ca_profile(person).cpp

    # -- eligibility and claim ages --------------------------------------------------------------------

    def eligible(self, person: Any, year: int) -> bool:
        """Anyone with a year of contributions (s.44(1)(a)); a statement or a pension in payment says so itself."""
        standing = self.standing(person)
        claim = person.public_pension(self.program)
        if standing.paid_monthly is not None or self._statement(person, claim) is not None:
            return True
        years = cpp_years(person)
        return any(amount > years.basic_exemption(y) for y, amount in self.record_for(person).by_year().items())

    def claim_range(self, person: Any) -> tuple[float, float]:
        """From 60 to 70: waiting longer adds nothing."""
        law = pensions_law(person, person.model.year)
        return float(law.cpp_earliest_age), float(law.cpp_latest_age)

    def claim_ages(self, config: Any) -> tuple[float, float]:
        """The same ages from ``config`` (a ``FinancialConfig``)."""
        law = _first_law(config)
        return float(law.cpp_earliest_age), float(law.cpp_latest_age)

    def first_payment(self, claim: Any) -> int:
        """The month (counted from year 0) of the first payment: the one after the claim age is reached."""
        year, month = claim.claim_period
        return year * MONTHS + month

    def adjustment(self, claim: Any) -> float:
        """The early or late factor on the pension at 65 (:func:`~life_model.countries.ca.cpp.age_factor`), at the rates of
        the year the pension started."""
        person = claim.person
        start = self.first_payment(claim)
        year = start // MONTHS
        law = pensions_law(person, max(year, person.model.start_year))
        config = person.model.country_config(self.country)
        if year < config.published_years()[0]:
            history = config.cpp_history
            rates = {
                "cpp_early_reduction_pct_per_month": history.rate_in(history.early_reduction_pct_per_month, year),
                "cpp_late_increase_pct_per_month": history.rate_in(history.late_increase_pct_per_month, year),
            }
            law = law.model_copy(update=rates)
        return age_factor(start - month_reached(_birth(person), law.cpp_normal_age), law)

    def indexation(self, year: int, currency: str | None = None, *, model: Any = None) -> float:
        """The increase, percent, of benefits in payment in January of the year after ``year``: the published one, or
        ``model``'s CAD inflation of ``year``.

        Raises:
            LookupError: the increase is not published and there is no ``model``."""
        config = _packaged() if model is None else model.country_config("CA")
        entry = config.tax_years.get(year + 1)
        if entry is not None and entry.pensions is not None and entry.pensions.cpp_indexation_pct is not None:
            return entry.pensions.cpp_indexation_pct
        if model is None:
            raise LookupError(f"the CPP increase of January {year + 1} is not in Canada's tax_years table")
        return _price_increase(model, year)

    def index_ratio(self, model: Any, since: int, year: int) -> float:
        """What a benefit in payment in ``since`` has grown by in ``year`` (the ratio of the Pension Indexes, s.45(2))."""
        ratio = 1.0
        for before in range(since, year):
            ratio *= 1 + pct(self.indexation(before, model=model))
        return ratio

    # -- the retirement pension ------------------------------------------------------------------------

    def _statement(self, person: Any, claim: Any) -> float | None:
        stated = getattr(claim, "statement_estimate", None)
        return self.standing(person).statement_monthly if stated is None else stated

    def statement_estimate(self, claim: Any) -> float | None:
        return self._statement(claim.person, claim)

    def _average(self, person: Any, year: int) -> float:
        law = pensions_law(person, max(year, person.model.start_year))
        return cpp_years(person).average_ympe(year, law.cpp_earnings_average_years)

    def _ages(self, person: Any) -> tuple[int, int]:
        payroll = year_law(person, person.model.year).payroll
        return payroll.cpp_first_age, payroll.cpp_last_age

    def at_normal_age(self, claim: Any) -> tuple[Parts, int]:
        """The claimant's pension before the early or late adjustment, and the year whose money it is in.

        A pension from the record is figured on the earnings so far when it starts, and once more the next January, when
        the year's are complete (the higher amount is not paid back to the start)."""
        person = claim.person
        model, standing = person.model, self.standing(person)
        start = self.first_payment(claim)
        if standing.paid_monthly is not None:
            return Parts(standing.paid_monthly / self.adjustment(claim)), model.start_year
        first = max(start // MONTHS, model.start_year)
        stated = self._statement(person, claim)
        if stated is not None:
            return Parts(stated * self._average(person, first) / self._average(person, model.start_year)), first
        if start < _run_start(model):
            raise ValueError(
                f"{person.name}'s CPP pension started before the run: give what it pays (pension_paid_monthly), which the "
                "record of earnings alone does not say"
            )
        key = (start, model.year > start // MONTHS)
        if key not in standing.figured:
            standing.figured[key] = self._from_record(person, start, start // MONTHS, None)
        return standing.figured[key], start // MONTHS

    def _from_record(self, person: Any, end: int, reference: int, fewest: int | None) -> Parts:
        return retirement_parts(
            self.record_for(person).by_year(),
            birth=_birth(person),
            end=end,
            reference_year=reference,
            years=cpp_years(person),
            law=pensions_law(person, max(reference, person.model.start_year)),
            ages=self._ages(person),
            children=self.standing(person).children,
            fewest_months=fewest,
        )

    def own_parts(self, claim: Any) -> Parts:
        """The claimant's pension before the adjustment, in this year's money."""
        parts, since = self.at_normal_age(claim)
        return parts.times(self.index_ratio(claim.model, since, claim.model.year))

    def post_retirement_benefits(self, claim: Any) -> float:
        """This month's post-retirement benefits: those paid since before the run, when stated apart from the pension, and one
        for each past year of the run with earnings after the pension started."""
        person = claim.person
        model = person.model
        start, birth = self.first_payment(claim), _birth(person)
        since_before = self.standing(person).post_retirement_paid_monthly
        years, total = cpp_years(person), since_before * self.index_ratio(model, model.start_year, model.year)
        for year, earned in self.record_for(person).by_year().items():
            if not max(start // MONTHS, model.start_year) <= year < model.year or earned <= 0:
                continue
            before = max(0, start - year * MONTHS)
            law = pensions_law(person, year + 1)
            months = len(
                pensionable_months(person.birth_year, person.birth_month, year, year_law(person, year).payroll)
            )
            monthly = post_retirement(
                earned, year, birth=birth, months_before=before, years=years, law=law, months=months
            )
            total += monthly * self.index_ratio(model, year + 1, model.year)
        return total

    def benefit(self, claim: Any) -> float:
        """The retirement pension this month, with the post-retirement benefits, and without the survivor's pension
        (an agent of its own pays it). What a survivor's pension lost for the retirement pension is not reduced for an
        early start (s.46(5))."""
        if _now(claim.model) < self.first_payment(claim):
            return 0.0
        pension, factor = self.own_parts(claim).total, self.adjustment(claim)
        kept = 0.0
        if factor < 1:
            _, lost = self.survivor_pension(claim.person)
            kept = min(lost, pension)
        return (pension - kept) * factor + kept + self.post_retirement_benefits(claim)

    # -- survivors -------------------------------------------------------------------------------------

    def _started(self, person: Any) -> Any:
        """The person's claim when it pays a pension this month, else None."""
        claim = person.public_pension(self.program)
        if claim is None or not claim.eligible or _now(claim.model) < self.first_payment(claim):
            return None
        return claim

    def survivor_pension(self, person: Any) -> tuple[float, float]:
        """``person``'s survivor's pension this month, and what their own retirement pension took from it: the larger
        when two spouses died (s.63(6))."""
        model, now = person.model, _now(person.model)
        law = pensions_law(person, model.year)
        senior = now >= month_reached(_birth(person), law.cpp_normal_age)
        claim = self._started(person)
        own = None if claim is None else self.own_parts(claim)
        best = (0.0, 0.0)
        for spouse in self.standing(person).spouses:
            if now < spouse.first:
                continue
            contributor = spouse.parts.times(self.index_ratio(model, spouse.year, model.year))
            most = 0.0
            if claim is not None:
                both = max(spouse.first, self.first_payment(claim)) // MONTHS
                most = pct(law.cpp_base_benefit_pct) * self._average(person, both) / MONTHS
                both = max(both, model.start_year)
                most = max(most, spouse.least_maximum) * self.index_ratio(model, both, model.year)
            best = max(best, survivor_amount(contributor, own, from_normal_age=senior, most=most, law=law))
        return best

    def contributor_parts(self, person: Any) -> tuple[Parts, bool]:
        """The pension at the normal age a survivor's is figured on for ``person``, who dies this month, and whether they
        contributed for long enough: their own pension when it was paid, else the pension of a contributory period that
        ends with the death. A statement or a pension in payment is taken to mean they did."""
        claim, standing, model = self._started(person), self.standing(person), person.model
        stated = self._statement(person, person.public_pension(self.program))
        if claim is not None:
            parts = self.own_parts(claim)
        elif stated is not None:
            parts = Parts(stated * self._average(person, model.year) / self._average(person, model.start_year))
        else:
            fewest = pensions_law(person, model.year).cpp_basic_months_at_death
            parts = self._from_record(person, _now(model) + 1, model.year, fewest)
        if standing.paid_monthly is not None or stated is not None:
            return parts, True
        enough = qualifies(
            self.record_for(person).by_year(),
            birth=_birth(person),
            end=_now(model) + 1 if claim is None else self.first_payment(claim),
            years=cpp_years(person),
            law=pensions_law(person, model.year),
            ages=self._ages(person),
            children=standing.children,
        )
        return parts, enough

    def survivor(self, deceased: Any) -> float:
        """A survivor's pension from 65 on the deceased's record, without a pension of their own."""
        person = deceased.person
        parts, enough = self.contributor_parts(person)
        share = pct(pensions_law(person, person.model.year).cpp_survivor_pct_from_65)
        return parts.total * share if enough else 0.0

    def grant_survivor(self, claim: Any, deceased: Any) -> None:
        """Nothing: the survivor's pension is not a floor on the survivor's own (an agent of its own
        pays it)."""


def settle_cpp_at_death(person: Any) -> None:
    """The CPP benefits ``person``'s death gives: a survivor's pension to the spouse, and the death benefit to whoever
    inherits (taxed as theirs), with the top-up when the person never received a pension and there is no survivor. With no
    one in the model to inherit, the death benefit is not paid."""
    parts, enough = CA_CPP.contributor_parts(person)
    if not enough:
        return
    model = person.model
    spouse = person.spouse
    if spouse is not None and not spouse.is_deceased:
        add_spouse(spouse, CPPSpouse(parts, model.year, _now(model) + 1))
    heir = heir_of(person)
    if heir is None:
        return
    law = pensions_law(person, model.year)
    amount = law.cpp_death_benefit
    if CA_CPP._started(person) is None and (spouse is None or spouse.is_deceased):
        amount += law.cpp_death_benefit_top_up
    heir.income.add(
        IncomeType.ORDINARY, amount, source="cpp_death_benefit", currency=CA_CPP.currency, source_country=CA_CPP.country
    )
    heir.receive_cash(amount, source=CA_CPP.name, kind=FlowKind.BENEFIT, currency=CA_CPP.currency)


def add_spouse(survivor: Any, spouse: CPPSpouse) -> None:
    """Give ``survivor`` the survivor's pension on ``spouse``'s record (with the agent that pays it, the first time)."""
    spouses = CA_CPP.standing(survivor).spouses
    if not spouses:
        from .survivor_pension import CPPSurvivorPension

        CPPSurvivorPension(survivor)
    spouses.append(spouse)


def spouse_paid_since_before(person: Any, amount: float) -> CPPSpouse:
    """The deceased spouse behind a survivor's pension of ``amount`` a month that ``person`` already receives when the run
    starts: the contributor's pension that gives it, by the rules for their age and their own pension (taken as all base
    pension), so that it changes when they reach the normal age or start a pension of their own."""
    model, now = person.model, _now(person.model)
    law = pensions_law(person, model.year)
    senior = now >= month_reached(_birth(person), law.cpp_normal_age)
    share = pct(law.cpp_survivor_pct_from_65 if senior else law.cpp_survivor_pct_before_65)
    earned = amount if senior else max(0.0, amount - law.cpp_survivor_flat_monthly)
    claim = person.public_pension(CA_CPP.program)
    if claim is None or now < CA_CPP.first_payment(claim):
        return CPPSpouse(Parts(earned / share), model.start_year, now)
    # What the person's own pension pays was raised for what the survivor's lost to it (s.46(5)): find the two together,
    # each round a fraction of the last.
    standing, factor = CA_CPP.standing(person), CA_CPP.adjustment(claim)
    stated = standing.paid_monthly
    lost = pct(law.cpp_combined_reduction_pct)
    own = CA_CPP.at_normal_age(claim)[0].total
    for _ in range(100):
        full = earned / (1 - lost)  # the reduction is on the smaller of the two pensions
        if full > own:
            full = earned + lost * own
        if stated is None or factor >= 1:
            break
        own = (stated - min(full - earned, own) * (1 - factor)) / factor
    if stated is not None:
        standing.paid_monthly = own * factor
    return CPPSpouse(Parts(full / share), model.start_year, now, least_maximum=own + earned)


def _packaged() -> Any:
    from .validate import _packaged_config

    return _packaged_config()


def _first_law(config: Any) -> CAPensionsYear:
    """The first published year's CPP and OAS values of ``config`` (a ``FinancialConfig``)."""
    from .validate import _country_config

    table = _country_config(config).tax_years
    return table[min(table)].pensions


class OldAgeSecurity(PublicPensionDefaults):
    """Old Age Security (see the module docstring)."""

    program = "ca_oas"
    country = "CA"
    currency = "CAD"
    name = "Old Age Security"
    feature = "oas"

    # -- the record -----------------------------------------------------------------------------------

    def new_record(self, person: Any) -> ResidenceRecord:
        """The years lived in Canada since the counting age: those of the run, plus ``Person.prior_residence``'s."""
        law = pensions_law(person, person.model.year)
        prior = person.prior_residence.get(self.country, 0.0)
        return ResidenceRecord(
            self.program, self.country, person, from_age=law.oas_residence_from_age, prior_years=prior
        )

    @staticmethod
    def standing(person: Any) -> OASStanding:
        """What the person's pension is figured on besides the record."""
        return ca_profile(person).oas

    def _lives(self, person: Any, month: int) -> bool:
        """Whether ``person`` lives in Canada in ``month``. Before the run, the timeline does not say: they are taken to
        have lived there since the last of the years counted."""
        if month < _run_start(person.model):
            return True
        return person.residence_at(month // MONTHS, month % MONTHS + 1).country == self.country

    def residence(self, claim: Any) -> "Callable[[int], float]":
        """The months the claimant has lived in Canada since the counting age, through a month: counted from the years stated
        at the claim, else from those before the run."""
        person = claim.person
        record, stated = self.record_for(person), self.standing(person).years_at_claim
        counts_from = _birth(person) + record.from_age * MONTHS
        known, months = _run_start(person.model) - 1, record.prior_years * MONTHS
        if stated is not None:
            known, months = self.first_payment(claim) - 1, stated * MONTHS

        def lived(first: int, last: int) -> int:
            return sum(month >= counts_from and self._lives(person, month) for month in range(first, last + 1))

        def through(month: int) -> float:
            if month >= known:
                return months + lived(known + 1, month)
            return max(0.0, months - lived(month + 1, known))

        return through

    # -- eligibility and claim ages --------------------------------------------------------------------

    def eligible(self, person: Any, year: int) -> bool:
        """True: a claim is asked this once, and someone short of the years for a pension is paid from the month after they
        have them (:meth:`award`)."""
        return True

    def claim_range(self, person: Any) -> tuple[float, float]:
        """From 65 to 70: waiting longer adds nothing."""
        law = pensions_law(person, person.model.year)
        return float(law.oas_earliest_age), float(law.oas_latest_age)

    def claim_ages(self, config: Any) -> tuple[float, float]:
        """The same ages from ``config`` (a ``FinancialConfig``)."""
        law = _first_law(config)
        return float(law.oas_earliest_age), float(law.oas_latest_age)

    def first_payment(self, claim: Any) -> int:
        """The month (counted from year 0) of the first payment to someone who has the years: the one after the claim's
        (s.8(1))."""
        year, month = claim.claim_period
        return year * MONTHS + month

    def adjustment(self, claim: Any) -> float:
        """The increase for deferring from the earliest age to the claim age, of someone who had the years at both."""
        law = pensions_law(claim.person, claim.model.year)
        months = self.first_payment(claim) - 1 - _birth(claim.person) - law.oas_earliest_age * MONTHS
        most = (law.oas_latest_age - law.oas_earliest_age) * MONTHS
        return 1 + pct(law.oas_deferral_increase_pct_per_month) * max(0, min(months, most))

    def award(self, claim: Any) -> tuple[int, float] | None:
        """The month the claim is approved and the part of the full pension it gives
        (:func:`~life_model.countries.ca.oas.pension_share`): the month claimed, or the first one after it with the years
        for a pension; None before that. With fewer years than the pension needs abroad, it is approved only while the
        claimant lives in Canada (s.3(1)(c) and (2))."""
        person = claim.person
        claimed, now, awards = self.first_payment(claim) - 1, _now(claim.model), self.standing(person).awards
        if claimed not in awards:
            law, residence = pensions_law(person, claim.model.year), self.residence(claim)
            if now < claimed or whole_years(residence(now)) < law.oas_minimum_years:
                return None
            here = first_qualified(
                residence, years=law.oas_minimum_years, first=claimed, last=now, lives=lambda m: self._lives(person, m)
            )
            anywhere = first_qualified(residence, years=law.oas_abroad_years, first=claimed, last=now)
            approved = min((month for month in (here, anywhere) if month is not None), default=None)
            if approved is None:
                return None
            awards[claimed] = approved, pension_share(residence, birth=_birth(person), approved=approved, law=law)
        return awards[claimed]

    # -- the pension -----------------------------------------------------------------------------------

    def full_pension(self, model: Any, year: int, month: int) -> float:
        """The full pension a month from 65 to 74: the quarter's published amount, or the last published one grown each
        quarter by a quarter's worth of the CAD inflation of the year before the quarter starts in. It never falls
        (s.7(3)), and is rounded to the cent.

        Raises:
            LookupError: the quarter is before the first published one."""
        table = model.country_config(self.country).tax_years
        published = {
            y * 4 + quarter - 1: amount
            for y, entry in table.items()
            if entry.pensions is not None
            for quarter, amount in (entry.pensions.oas_full_monthly_by_quarter or {}).items()
        }
        wanted = year * 4 + (month - 1) // 3
        if not published or wanted < min(published):
            raise LookupError(f"Canada's tax_years table has no OAS pension for {year}-{month:02d}")
        found = model.country_state(self.country).setdefault("oas_full_pension", {})
        last = max(quarter for quarter in published if quarter <= wanted)
        amount = published[last]
        for quarter in range(last + 1, wanted + 1):
            if quarter not in found:
                grown = amount * (1 + pct(_price_increase(model, (quarter - 1) // 4))) ** (1 / 4)
                found[quarter] = round(grown, 2)
            amount = found[quarter]
        return amount

    def indexation(self, year: int, currency: str | None = None, *, model: Any = None) -> float:
        """The increase, percent, of the full pension from January of ``year`` to the next.

        Raises:
            LookupError: there is no ``model``, or a January is before the first published quarter."""
        if model is None:
            raise LookupError("the OAS pension follows the quarters of a run: give its model")
        return 100 * (self.full_pension(model, year + 1, 1) / self.full_pension(model, year, 1) - 1)

    def benefit(self, claim: Any) -> float:
        """The pension this month: the award's part of the full pension, more from the month after the later age is reached
        (s.7(5), s.7.1(5) and (6))."""
        model, now = claim.model, _now(claim.model)
        award = self.award(claim)
        if award is None or now <= award[0]:
            return 0.0
        law = pensions_law(claim.person, model.year)
        senior = now > _birth(claim.person) + law.oas_later_age * MONTHS
        raised = 1 + pct(law.oas_later_age_increase_pct) if senior else 1.0
        return self.full_pension(model, model.year, model.month) * award[1] * raised

    def payable_abroad(self, person: Any, year: int) -> bool:
        """Whether the pension is paid this month to ``person``, who lives abroad (s.9): for good with enough years in Canada
        when they left, else for a few months after the month they left. Someone abroad since before the run needs the
        years."""
        law, now = pensions_law(person, person.model.year), _now(person.model)
        left = now
        while left > _run_start(person.model) and not self._lives(person, left - 1):
            left -= 1
        years = whole_years(self.residence(person.public_pension(self.program))(left - 1))
        if years >= law.oas_abroad_years:
            return True
        return left > _run_start(person.model) and now - left <= law.oas_abroad_months

    # -- the recovery tax ------------------------------------------------------------------------------

    def recovery_withheld(self, person: Any, amount: float) -> float:
        """The recovery tax withheld from this month's payment of ``amount`` (ITA s.180.2(3) and (4)): a twelfth of what an
        earlier year's income gives back, that of the return the benefit year (July to June) follows. Nothing before the run
        has settled that return."""
        year, month = person.model.year, person.model.month
        base = year - 1 if month >= BENEFIT_YEAR[0] else year - 2
        settled = ca_profile(person).returns.get(base)
        figured = None if settled is None else settled.detail.federal.detail
        if figured is None:
            return 0.0
        law = pensions_law(person, base)
        return min(amount, recovery_tax(math.inf, figured.net_income_before_repayment, law) / MONTHS)


#: The Canada Pension Plan.
CA_CPP = CanadaPensionPlan()
#: Old Age Security.
CA_OAS = OldAgeSecurity()
