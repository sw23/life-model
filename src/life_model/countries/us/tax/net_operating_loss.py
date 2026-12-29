# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Net operating losses (IRC §172; Form 172): what a losing year carries to later returns, and what they deduct.

A loss from the model's businesses, or an itemized deduction the law treats as one's (after-tax annuity money a guarantee
never returned to an heir, §72(b)(3)(C)), first offsets the year's wages and other business profits. What is left is a net
operating loss, carried forward without a time limit (there is no carryback for losses after 2020) and deducted from
later income on Schedule 1 line 8a. It lowers income tax only: self-employment tax is on the year's own profit.

Not modeled: the limit on a very large loss in the year it happens (§461(l), an excess business loss, which is carried
forward instead of offsetting that year's other income).
"""

__all__ = ["LIMIT_PCT", "SOURCE", "net_operating_loss", "net_operating_loss_deduction"]

#: The ``source`` of the deduction's income entry.
SOURCE = "net_operating_loss"

#: The most a year's deduction may be, as a percent of taxable income before it (§172(a)(2)(B), losses after 2017).
LIMIT_PCT = 80


def net_operating_loss(
    business_income: float, nonbusiness_income: float = 0.0, nonbusiness_deductions: float = 0.0
) -> float:
    """The year's net operating loss (0 without one).

    Args:
        business_income: Wages and business profits and losses, less the deductible half of self-employment tax.
        nonbusiness_income: Everything else: interest, dividends, pensions, withdrawals, net capital gains.
        nonbusiness_deductions: The standard or itemized deduction and the adjustments that are not the business's, a
            self-employed person's own plan contributions included (§172(d)(4)(D)). They count only up to
            ``nonbusiness_income`` (§172(d)(4)), so an unused standard deduction is not carried forward.
    """
    return max(0.0, -(business_income + max(0.0, nonbusiness_income - nonbusiness_deductions)))


def net_operating_loss_deduction(carryforward: float, taxable_income_before: float) -> float:
    """What a year deducts of ``carryforward``: at most :data:`LIMIT_PCT` percent of ``taxable_income_before``, the
    taxable income without this deduction and the qualified business income deduction (§172(a)(2)(B)(ii))."""
    return max(0.0, min(carryforward, taxable_income_before * LIMIT_PCT / 100))
