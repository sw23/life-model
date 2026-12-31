# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""U.S. Social Security as a public pension program, and the taxation of its benefits (§86).

:class:`USSocialSecurity` is the U.S. pack's one ``Country.public_pensions`` program, ``"social_security"``. A
person's claim on it is :class:`~life_model.countries.us.agents.social_security.SocialSecurity`, whose constructor and spec
fields (``people[].social_security``) are the program's U.S. spelling: the claim age, the earnings history
(the coverage record's statement years), and ``pia_override_monthly``, the program's statement estimate. The
benefit math (the AIME and PIA, the early reduction and delayed credits, the spousal and survivor benefits,
the earnings test and the COLAs) stays on the claim; the program reads it from there.

**The coverage record** is a :class:`~life_model.public_pension.CoverageRecord` of
:class:`~life_model.countries.us.agents.social_security.Income` years in the person's U.S. profile, each year clamped to the
year's Social Security wage base. The U.S. tax system writes it (:func:`covered_earnings`): a U.S. job's FICA
wages, an RSU vest or option spread, and the net earnings from self-employment, on every payment, whether or not
the job withholds FICA (``SocialSecurity.earnings_history`` and ``income_history`` are views of it).

**Taxation.** Benefits are booked as ``IncomeType.SS_BENEFIT``; the U.S. filing unit includes the taxable part by
:func:`taxable_social_security` (IRC §86).
"""

from typing import TYPE_CHECKING, Any

from ...config.financial_config import resolve_financial_config as _fin
from ...public_pension import CoverageRecord, PublicPensionDefaults, totalized_periods
from ...tax_system import CoveredEarnings
from .profile import us_profile
from .tax.federal import FilingStatus

if TYPE_CHECKING:
    from ...config.financial_config import FinancialConfig

__all__ = ["PROGRAM", "US_SOCIAL_SECURITY", "USSocialSecurity", "covered_earnings", "taxable_social_security"]

#: The program's name (``PayrollItem.program`` of FICA's OASDI part).
PROGRAM = "social_security"


def taxable_social_security(
    benefits: float, other_income: float, filing_status: FilingStatus, config: "FinancialConfig | None" = None
) -> float:
    """Taxable portion of a return's Social Security ``benefits`` (IRC §86, IRS Pub. 915 worksheet).

    Args:
        benefits: Gross benefits on the return (both spouses on a joint return).
        other_income: Modified AGI excluding Social Security: ordinary and preferential income plus
            tax-exempt interest.
        filing_status: The return's filing status (head of household uses the single thresholds).
        config: Per-model config. Defaults to the packaged defaults.

    Returns:
        The taxable amount, rounded to the cent: 0 below the lower base amount, 50% of the excess
        between the bases, 85% above the upper base, never more than 85% of the benefits.
    """
    if benefits <= 0:
        return 0.0

    bt = _fin(config).social_security.benefit_taxation
    if filing_status == FilingStatus.MARRIED_FILING_JOINTLY:
        lower = bt.lower_threshold_married_filing_jointly
        upper = bt.upper_threshold_married_filing_jointly
    elif filing_status == FilingStatus.MARRIED_FILING_SEPARATELY:
        lower = bt.lower_threshold_married_filing_separately
        upper = bt.upper_threshold_married_filing_separately
    else:
        lower = bt.lower_threshold_single
        upper = bt.upper_threshold_single

    provisional = other_income + bt.lower_inclusion_rate * benefits
    if provisional <= lower:
        return 0.0

    lower_band_taxable = bt.lower_inclusion_rate * min(benefits, provisional - lower)
    if provisional <= upper:
        return round(lower_band_taxable, 2)

    # Above the upper threshold: the lower band is capped at half the (upper-lower) spread.
    capped_lower_band = bt.lower_inclusion_rate * min(benefits, upper - lower)
    taxable = bt.upper_inclusion_rate * (provisional - upper) + capped_lower_band
    taxable = min(taxable, bt.upper_inclusion_rate * benefits)
    return round(taxable, 2)


def covered_earnings(job: Any, wages: float, *, kind: str = "wages") -> list[CoveredEarnings]:
    """The Social Security earnings one payment by a U.S. job adds: its FICA wages (``wages``), or for
    self-employment the net earnings (``max(0, profit)`` times the configured net-earnings percent). The same on
    every path: with a withholding policy the FICA payroll items name this program too, but the record takes the
    wages before the per-employer wage base (the record clamps the person's year to the base). In a model with more
    than one country, nothing for pay U.S. Social Security does not cover
    (:func:`~life_model.countries.us.cross_border.job_covered`)."""
    if job.model.multi_country:
        from .cross_border import job_covered

        if not job_covered(job):
            return []
    if kind == "self_employment":
        se = job.model.year_config.tax.self_employment
        wages = max(0.0, wages) * se.net_earnings_percent / 100
    return [CoveredEarnings(PROGRAM, wages)]


class USSocialSecurity(PublicPensionDefaults):
    """U.S. Social Security (Old-Age and Survivors Insurance), as a :class:`~life_model.public_pension.PublicPension`.

    ``claim`` arguments are :class:`~life_model.countries.us.agents.social_security.SocialSecurity` agents.
    """

    program = PROGRAM
    country = "US"
    currency = "USD"
    name = "Social Security"

    # -- the record -----------------------------------------------------------------------------------

    def new_record(self, person: Any, entries: Any = ()) -> CoverageRecord:
        """A coverage record of ``Income`` years, each clamped to the year's wage base (the FICA base: one
        source, including inflation-projected years)."""
        from .agents.social_security import Income

        model = person.model

        def wage_base(year: int) -> float:
            return model.config_for_year(year).tax.fica.social_security_max_income

        return CoverageRecord(PROGRAM, self.country, entries=entries, entry_type=Income, cap=wage_base)

    def record_for(self, person: Any) -> CoverageRecord:
        """The person's record, in their U.S. profile (kept aside for a person the U.S. never connected to)."""
        records = us_profile(person).pension_records
        record = records.get(PROGRAM)
        if record is None:
            record = records[PROGRAM] = self.new_record(person)
        return record

    def attach(self, person: Any, entries: Any) -> CoverageRecord:
        """Start the person's record afresh with the statement's ``entries`` (a ``SocialSecurity`` being built)."""
        record = us_profile(person).pension_records[PROGRAM] = self.new_record(person, entries)
        return record

    # -- the program's rules (the benefit math is the claim's) ----------------------------------------

    def credits(self, person: Any, year: int | None = None) -> int:
        """The quarters of coverage on the person's record (through ``year``, when given)."""
        from .agents.social_security import get_credits_by_year

        model = person.model
        earned = get_credits_by_year(self.record_for(person).entries, model.config, economy=model.economy)
        return sum(credits for earned_in, credits in earned.items() if year is None or earned_in <= year)

    def periods(self, person: Any, year: int) -> float:
        """Years of coverage: the credits through ``year`` over the four a year can earn."""
        from .agents.social_security import get_max_credits_per_year

        return self.credits(person, year) / get_max_credits_per_year(person.model.config)

    def eligible(self, person: Any, year: int) -> bool:
        """Fully insured: the minimum credits (40), counting a totalized program's periods when short."""
        from .agents.social_security import get_max_credits_per_year, get_min_eligible_credits

        config = person.model.config
        needed = get_min_eligible_credits(config)
        own = self.credits(person, year)
        if own >= needed:
            return True
        return own + totalized_periods(self, person, year) * get_max_credits_per_year(config) >= needed

    def claim_range(self, person: Any) -> tuple[float, float]:
        """The earliest retirement age (62) to the last delayed-credit age (70)."""
        from .agents.social_security import get_max_delayed_retirement_credit_age, get_min_early_retirement_age

        config = person.model.config
        return float(get_min_early_retirement_age(config)), float(get_max_delayed_retirement_credit_age(config))

    def claim_ages(self, config: Any) -> tuple[float, float]:
        """The same ages from ``config`` (a ``FinancialConfig``)."""
        from .agents.social_security import get_max_delayed_retirement_credit_age, get_min_early_retirement_age

        return float(get_min_early_retirement_age(config)), float(get_max_delayed_retirement_credit_age(config))

    def adjustment(self, claim: Any) -> float:
        """The early-reduction or delayed-credit factor for the claim's age."""
        return claim.claim_adjustment()

    def benefit(self, claim: Any) -> float:
        """The claimant's own benefit this month: the year's PIA adjusted for the claim age, with COLAs."""
        return claim.own_benefit()

    def spousal(self, claim: Any) -> float:
        """The spousal benefit this month (``SocialSecurity.spousal_amount``)."""
        return claim.spousal_amount()

    def survivor(self, deceased: Any) -> float:
        """The widow(er)'s benefit this month for a survivor at full retirement age, for a death this month
        (``SocialSecurity.survivor_amounts``), in whole dollars."""
        from .agents.social_security import _to_the_dollar

        model = deceased.person.model
        now = (model.year, model.month)
        pia = deceased.survivor_pia(model.year, now, now)
        return _to_the_dollar(min(deceased.survivor_amounts(pia, now)))

    def grant_survivor(self, claim: Any, deceased: Any) -> None:
        """Start the widow(er)'s benefit on the deceased's record, figured each month from then on
        (:class:`~life_model.countries.us.agents.social_security.SurvivorBenefit`), after the deceased's last earnings test.
        A deceased with no benefit but a widow(er)'s leaves none, and so does one married for less than nine months
        (``SocialSecurity.is_widowed_of``)."""
        deceased.settle_at_death()
        if deceased.is_survivor_only:
            return
        if claim.is_widowed_of(deceased):
            claim.add_survivor_benefit(deceased)
        else:
            from ...model import Event

            who, late = claim.person.name, deceased.person.name
            message = (
                f"{who} was married to {late} for less than nine months: no widow(er)'s benefit from Social Security"
            )
            claim.model.event_log.add(Event(message))

    def survivor_claim(self, survivor: Any, deceased: Any) -> Any:
        """The claim of a widow(er) who had none: to the benefit on the deceased's record only, which takes no record of
        their own (42 U.S.C. 402(e)(1), (f)(1)). It goes by the birth year's full retirement age and has the earnings
        test, as the law does. The earnings record of the run is kept."""
        import math

        from .agents.social_security import SocialSecurity

        if deceased.is_survivor_only:
            return None
        history = list(self.record_for(survivor).entries)
        return SocialSecurity(
            survivor, claim_age=math.inf, earnings_history=history, fra_from_birth_year=True, earnings_test=True
        )

    def indexation(self, year: int, currency: str | None = None, *, model: Any = None) -> float:
        """The COLA (percent) that applies from ``year``'s December benefit (from the model's economy, when
        given)."""
        from .agents.social_security import get_cost_of_living_adj

        if model is None:
            return get_cost_of_living_adj(year)
        return get_cost_of_living_adj(year, model.config, economy=model.economy)

    def statement_estimate(self, claim: Any) -> float | None:
        """The SSA statement's monthly benefit at full retirement age (``pia_override_monthly``)."""
        return claim.pia_override


#: The U.S. pack's Social Security program.
US_SOCIAL_SECURITY = USSocialSecurity()
