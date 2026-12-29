# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""U.S. payroll: FICA and income tax withheld from a job's pay, behind ``USTaxSystem``.

A job asks its work country's system for the payroll contributions on each payment and its owner's residence
system for the income tax withheld (:class:`~life_model.tax_system.Pay` in). For the U.S. both are the job's
withholding policy (``PayrollDeductions(withholding=...)``, :mod:`life_model.countries.us.tax.payments`):

* :func:`fica` is Social Security (6.2% of the employer's wages up to the year's wage base, paying into Social
  Security) and Medicare (1.45%, plus the Additional Medicare Tax on the employer's wages over the withholding
  threshold, inside the Medicare item as its ``"additional_medicare"`` part);
* :func:`income_tax_withheld` is federal income tax by IRS Pub. 15-T (the regular wages by the percentage
  method, supplemental wages at the flat rates, or by the aggregate method where the flat rate is not allowed) and state
  income tax by the state pack.

A job without a withholding policy has nothing withheld (:func:`withholds_from`): its FICA and income tax are
settled on the return. :func:`record` adds what was withheld to the owner's year of payments
(:class:`~life_model.countries.us.tax.payments.TaxPayments`), and :func:`payroll_checks` gives the ``payroll_maximums``
invariant each worker's Social Security and Medicare tax on the year's returns.

A job paid in another currency than the dollar has its pay converted to dollars at the month's rate, the tax figured
on the dollars and each item converted back into the job's currency, which the job posts it in; :func:`record`
converts the items to dollars again for the W-2.
"""

from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, Any

from ...tax_system import Pay, PayrollCheck, PayrollItem, WithheldTax

if TYPE_CHECKING:
    from ...work.job import Job

__all__ = ["fica", "income_tax_withheld", "payroll_checks", "record", "withholds_from"]

#: The names of the U.S. items withheld from pay, in posting order.
FEDERAL, SOCIAL_SECURITY, MEDICARE, STATE = "federal_income_tax", "social_security", "medicare", "state_income_tax"
#: The Additional Medicare Tax part of the Medicare item.
ADDITIONAL_MEDICARE = "additional_medicare"
#: The part of the federal income tax item withheld from regular wages.
ON_REGULAR_WAGES = "regular_wages"
#: The currency U.S. payroll amounts are figured in.
USD = "USD"
#: Less than this is rounding, not tax withheld.
_CENT = 0.005


def _foreign(pay: Pay) -> bool:
    """Whether ``pay`` is in another currency than the dollar (None is the dollar)."""
    return pay.currency is not None and pay.currency != USD


def _pay_in_usd(job: "Job", pay: Pay) -> Pay:
    """``pay``'s amounts in dollars at the month's rate (the earlier amounts too: the year's and the month's wages and
    supplemental wages so far)."""
    rate = job.model.fx.rate(pay.currency, USD)
    return Pay(
        pay.regular * rate,
        pay.supplemental * rate,
        pay.payroll_wages * rate,
        pay.prior_payroll_wages * rate,
        pay.prior_supplemental * rate,
        USD,
        separate=pay.separate,
        month_regular=pay.month_regular * rate,
        month_supplemental=pay.month_supplemental * rate,
    )


def _in_pay_currency(job: "Job", pay: Pay, items: list[PayrollItem]) -> list[PayrollItem]:
    """``items`` figured in dollars, converted into ``pay``'s currency at the month's rate."""
    rate = job.model.fx.rate(USD, pay.currency)
    return [
        replace(
            item,
            employee=item.employee * rate,
            employer=item.employer * rate,
            parts={name: value * rate for name, value in item.parts.items()},
            wages=item.wages * rate,
        )
        for item in items
    ]


def withholds_from(job: "Job") -> bool:
    """Whether the job withholds: a withholding policy (FICA without one is settled on the return)."""
    return job.withholding is not None


def fica(job: "Job", pay: Pay) -> list[PayrollItem]:
    """Social Security and Medicare withheld from ``pay`` by ``job``'s employer (per employer: two employers can
    over-withhold Social Security, credited on the return), in ``pay``'s currency; none for pay they do not cover
    (:func:`~life_model.countries.us.cross_border.job_covered`, in a model with more than one country)."""
    if job.model.multi_country:
        from .cross_border import job_covered

        if not job_covered(job):
            return []
    if _foreign(pay):
        return _in_pay_currency(job, pay, _fica_usd(job, _pay_in_usd(job, pay)))
    return _fica_usd(job, pay)


def _fica_usd(job: "Job", pay: Pay) -> list[PayrollItem]:
    config = job.model.year_config
    rates = config.tax.fica
    base = rates.social_security_max_income
    prior, wages = pay.prior_payroll_wages, pay.payroll_wages
    ss = (min(base, prior + wages) - min(base, prior)) * rates.social_security_rate / 100
    threshold = (
        config.tax.federal.withholding.additional_medicare_threshold if config.tax.federal.withholding else 200000
    )
    over = max(0.0, prior + wages - threshold) - max(0.0, prior - threshold)
    additional = over * rates.medicare_additional_rate / 100
    medicare = wages * rates.medicare_rate / 100 + additional
    return [
        PayrollItem(
            SOCIAL_SECURITY,
            ss,
            program="social_security",
            system="US",
            sink="IRS: social security tax",
            description="social security tax withheld",
            wages=min(base, prior + wages) - min(base, prior),
        ),
        PayrollItem(
            MEDICARE,
            medicare,
            program="medicare",
            system="US",
            sink="IRS: medicare tax",
            description="medicare tax withheld",
            parts={ADDITIONAL_MEDICARE: additional},
            wages=wages,
        ),
    ]


def income_tax_withheld(job: "Job", pay: Pay) -> WithheldTax:
    """Federal (Pub. 15-T) and state income tax withheld from ``pay`` under the job's withholding policy, the W-4
    status taken from the owner's return status (head of household or qualifying surviving spouse for an
    unmarried owner who qualifies), in ``pay``'s currency."""
    if _foreign(pay):
        taxes = _income_tax_withheld_usd(job, _pay_in_usd(job, pay))
        national, regional = _in_pay_currency(job, pay, [taxes.national, taxes.regional])
        return WithheldTax(national=national, regional=regional)
    return _income_tax_withheld_usd(job, pay)


def _income_tax_withheld_usd(job: "Job", pay: Pay) -> WithheldTax:
    from .filing_unit import unmarried_status
    from .profile import us_filing_status
    from .tax.payments import (
        aggregate_withholding,
        federal_withholding,
        state_withholding_monthly,
        supplemental_withholding,
        w4_status,
    )

    policy = job.withholding
    config = job.model.year_config
    owner = job.owner
    status = us_filing_status(owner)
    if status.name == "SINGLE":
        status = unmarried_status(owner) or status
    w4 = w4_status(status)
    # A payment beside the paycheck has no regular wages: the Form W-4's monthly amounts are the paycheck's.
    on_regular = 0.0 if pay.separate else federal_withholding(pay.regular, policy, w4, config)
    aggregate = None
    if pay.supplemental > 0 and not _flat_rate_allowed(job, pay, on_regular):
        month_wages = pay.regular + pay.month_regular + pay.month_supplemental
        aggregate = partial(aggregate_withholding, month_wages=month_wages, policy=policy, status=w4, config=config)
    federal = on_regular + supplemental_withholding(
        pay.supplemental, pay.prior_supplemental, config, aggregate=aggregate
    )
    state = owner.state
    on_state = partial(state_withholding_monthly, filing_status=status, state=state, config=config)
    if pay.separate:
        # At the marginal rate of the month's regular wages, whose own tax the paycheck withheld.
        state_tax = on_state(pay.month_regular, pay.supplemental) - on_state(pay.month_regular, 0.0)
    else:
        # A deferral is payroll wages but not taxable wages; everything else is both or neither.
        deferred = max(0.0, pay.payroll_wages - pay.regular - pay.supplemental)
        state_tax = on_state(pay.regular, pay.supplemental, deferred=deferred)
    return WithheldTax(
        national=PayrollItem(
            FEDERAL,
            federal,
            system="US",
            sink="IRS: federal income tax",
            description="federal income tax withheld",
            parts={ON_REGULAR_WAGES: on_regular},
        ),
        regional=PayrollItem(
            STATE, state_tax, system="US", sink=f"state income tax ({state})", description="state income tax withheld"
        ),
    )


def _flat_rate_allowed(job: "Job", pay: Pay, on_regular: float) -> bool:
    """Whether the flat rate may be used on ``pay``'s supplemental wages: the employer has withheld income tax from the
    owner's regular wages this year, this paycheck's ``on_regular`` included, or in the year before (26 CFR
    31.3402(g)-1(a)(7)(i)(C)). Nothing is known of the years before the run."""
    from .tax.payments import payments_of

    year, company = job.model.year, job.company
    this_year, last_year = (
        payments_of(job.owner, y).federal_on_regular_by_employer.get(company, 0.0) for y in (year, year - 1)
    )
    if not pay.separate:
        # A paycheck figured again replaces the one recorded.
        this_year += on_regular - _booked_on_regular(job)
    return this_year > _CENT or last_year > _CENT


def _booked_on_regular(job: "Job") -> float:
    """The federal income tax this month's paycheck, if it is booked, had withheld from regular wages, in dollars."""
    booked = job._booked_this_month()
    if booked is None:
        return 0.0
    amount = sum(i.parts.get(ON_REGULAR_WAGES, 0.0) for i in booked.withheld_items if i.system == "US")
    return amount if job.currency in (None, USD) else amount * job.model.fx.rate(job.currency, USD)


def record(job: "Job", items: "tuple[PayrollItem, ...]") -> None:
    """Add the U.S. ``items`` withheld (or a paycheck true-up's differences), in the job's currency, to the owner's
    payments for the year in dollars (W-2 boxes 2, 4, 6 and 17, by employer)."""
    from .tax.payments import payments_for

    rate = 1.0
    currency = job.currency
    if currency is not None and currency != USD:
        rate = job.model.fx.rate(currency, USD)
    amounts = {item.name: item for item in items}
    federal, medicare = amounts.get(FEDERAL), amounts.get(MEDICARE)
    total_medicare = medicare.employee if medicare is not None else 0.0
    additional = medicare.parts.get(ADDITIONAL_MEDICARE, 0.0) if medicare is not None else 0.0
    payments_for(job.owner, job.model.year).add_withholding(
        job.company,
        federal=_amount(amounts, FEDERAL, rate),
        federal_on_regular=federal.parts.get(ON_REGULAR_WAGES, 0.0) * rate if federal is not None else 0.0,
        ss=_amount(amounts, SOCIAL_SECURITY, rate),
        medicare=(total_medicare - additional) * rate,
        additional=additional * rate,
        state=_amount(amounts, STATE, rate),
    )


def _amount(amounts: dict, name: str, rate: float = 1.0) -> float:
    item = amounts.get(name)
    return item.employee * rate if item is not None else 0.0


def payroll_checks(model: Any, year: int) -> list[PayrollCheck]:
    """Each worker's Social Security tax (exactly the rate on the wages up to the wage base) and Medicare tax (at
    least the base rate on all wages, none without wages) on the year's U.S. returns, reported under the
    invariant name ``fica_wage_base``."""
    rates = model.config_for_year(year).tax.fica
    checks = []
    for tax_return in model.tax_returns.for_year(year):
        for line in tax_return.fica:
            checks.append(
                PayrollCheck(
                    "US",
                    SOCIAL_SECURITY,
                    "Social Security tax",
                    line.person_id,
                    line.name,
                    line.wages,
                    line.social_security,
                    rates.social_security_rate,
                    rates.social_security_max_income,
                    exact=True,
                    rule="fica_wage_base",
                )
            )
            checks.append(
                PayrollCheck(
                    "US",
                    MEDICARE,
                    "Medicare tax",
                    line.person_id,
                    line.name,
                    line.wages,
                    line.medicare,
                    rates.medicare_rate,
                    exact=False,
                    rule="fica_wage_base",
                )
            )
    return checks
