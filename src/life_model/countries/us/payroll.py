# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""U.S. payroll: FICA and income tax withheld from a job's pay (Plan 37-D7), behind ``USTaxSystem``.

A job asks its work country's system for the payroll contributions on each payment and its owner's residence
system for the income tax withheld (:class:`~life_model.tax_system.Pay` in). For the U.S. both are the job's
withholding policy (``PayrollDeductions(withholding=...)``, :mod:`life_model.tax.payments`):

* :func:`fica` is Social Security (6.2% of the employer's wages up to the year's wage base, paying into Social
  Security) and Medicare (1.45%, plus the Additional Medicare Tax on the employer's wages over the withholding
  threshold, inside the Medicare item as its ``"additional_medicare"`` part);
* :func:`income_tax_withheld` is federal income tax by IRS Pub. 15-T (the regular wages by the percentage
  method, supplemental wages at the flat rates) and state income tax by the state pack.

A job without a withholding policy has nothing withheld (:func:`withholds_from`): its FICA and income tax are
settled on the return. :func:`record` adds what was withheld to the owner's year of payments
(:class:`~life_model.tax.payments.TaxPayments`), and :func:`payroll_checks` gives the ``payroll_maximums``
invariant each worker's Social Security and Medicare tax on the year's returns.
"""

from typing import TYPE_CHECKING, Any

from ...tax_system import Pay, PayrollCheck, PayrollItem, WithheldTax

if TYPE_CHECKING:
    from ...work.job import Job

__all__ = ["fica", "income_tax_withheld", "payroll_checks", "record", "withholds_from"]

#: The names of the U.S. items withheld from pay, in posting order.
FEDERAL, SOCIAL_SECURITY, MEDICARE, STATE = "federal_income_tax", "social_security", "medicare", "state_income_tax"
#: The Additional Medicare Tax part of the Medicare item.
ADDITIONAL_MEDICARE = "additional_medicare"


def withholds_from(job: "Job") -> bool:
    """Whether the job withholds: a withholding policy (FICA without one is settled on the return)."""
    return job.withholding is not None


def fica(job: "Job", pay: Pay) -> list[PayrollItem]:
    """Social Security and Medicare withheld from ``pay`` by ``job``'s employer (per employer: two employers can
    over-withhold Social Security, credited on the return)."""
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
    unmarried owner who qualifies)."""
    from ...tax.payments import federal_withholding, state_withholding_monthly, supplemental_withholding, w4_status
    from .filing_unit import unmarried_status

    policy = job.withholding
    config = job.model.year_config
    owner = job.owner
    status = owner.filing_status
    if status.name == "SINGLE":
        status = unmarried_status(owner) or status
    federal = federal_withholding(pay.regular, policy, w4_status(status), config)
    federal += supplemental_withholding(pay.supplemental, pay.prior_supplemental, config)
    state = owner.state
    state_tax = state_withholding_monthly(pay.regular, pay.supplemental, status, state, config)
    return WithheldTax(
        national=PayrollItem(
            FEDERAL, federal, system="US", sink="IRS: federal income tax", description="federal income tax withheld"
        ),
        regional=PayrollItem(
            STATE, state_tax, system="US", sink=f"state income tax ({state})", description="state income tax withheld"
        ),
    )


def record(job: "Job", items: "tuple[PayrollItem, ...]") -> None:
    """Add the U.S. ``items`` withheld (or a paycheck true-up's differences) to the owner's payments for the year
    (W-2 boxes 2, 4, 6 and 17, by employer)."""
    from ...tax.payments import payments_for

    amounts = {item.name: item for item in items}
    medicare = amounts.get(MEDICARE)
    total_medicare = medicare.employee if medicare is not None else 0.0
    additional = medicare.parts.get(ADDITIONAL_MEDICARE, 0.0) if medicare is not None else 0.0
    payments_for(job.owner, job.model.year).add_withholding(
        job.company,
        federal=_amount(amounts, FEDERAL),
        ss=_amount(amounts, SOCIAL_SECURITY),
        medicare=total_medicare - additional,
        additional=additional,
        state=_amount(amounts, STATE),
    )


def _amount(amounts: dict, name: str) -> float:
    item = amounts.get(name)
    return item.employee if item is not None else 0.0


def payroll_checks(model: Any, year: int) -> list[PayrollCheck]:
    """Each worker's Social Security tax (exactly the rate on the wages up to the wage base) and Medicare tax (at
    least the base rate on all wages, none without wages) on the year's U.S. returns, reported under the
    invariant's pre-Plan-37.4 name ``fica_wage_base``."""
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
