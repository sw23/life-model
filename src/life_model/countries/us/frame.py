# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. model-frame columns: the columns that name U.S. forms, programs or products.

They are the U.S. pack's ``Country.frame_columns`` (:func:`us_frame_columns`): agent stats, each a
:class:`~life_model.frame_columns.FrameColumn` holding its :class:`~life_model.model.Stat` and the column it follows,
so a model that involves the U.S. has them in their places among the core columns (``LifeModel.STATS`` and
``EXTRA_STATS``). The U.S. sets ``frame_replaces_neutral``: a model whose only country is the U.S. writes these
columns and not the neutral ones.
"""

#: The titles of the U.S. columns of the model frame, in frame order.
US_FRAME_COLUMNS: tuple[str, ...] = (
    "401k Balance",
    "Useable Balance",
    "Taxes",
    "401k Contrib",
    "401k Match",
    "SS Income",
    "Federal Taxes",
    "State Taxes",
    "SS Taxes",
    "Medicare Taxes",
    "NIIT",
    "Itemized Deductions",
    "Credits",
    "Penalties",
    "Traditional IRA Balance",
    "Roth IRA Balance",
    "HSA Balance",
    "529 Balance",
    "Inherited IRA Balance",
    "AGI",
    "Taxable Income",
    "Marginal Rate",
    "Standard Deduction Taken",
    "Pre-tax Withdrawals",
)


#: The neutral agent classes that report the U.S. columns (``FrameColumn.owners``), by name.
PERSON, JOB, BANK = ("Person",), ("Job",), ("BankAccount",)


def us_frame_columns() -> tuple:
    """The U.S. columns, in frame order: each a :class:`~life_model.frame_columns.FrameColumn` with its stat, the
    column it follows, whether it is one of ``get_yearly_stat_df``'s default columns (``LifeModel.STATS``) and the
    neutral agent classes that report it (the U.S. account classes declare theirs in their ``STATS_OWNED``)."""
    from ...frame_columns import FrameColumn
    from ...model import MoneyStat, Stat

    def money(
        name: str,
        title: str,
        description: str,
        *,
        after: str,
        flow: bool = False,
        default: bool = False,
        owners: tuple[str, ...] = (),
    ):
        stat = MoneyStat(name, title, description, flow=flow, country="US")
        return FrameColumn.of_stat(stat, after=after, default_column=default, owners=owners)

    return (
        money(
            "stat_401k_balance",
            "401k Balance",
            "401k balances (pre-tax plus Roth) at year end.",
            after="Brokerage Balance",
            default=True,
        ),
        money(
            "stat_useable_balance",
            "Useable Balance",
            "Balances usable without penalty (banks, 401ks past 59.5).",
            after="401k Balance",
            default=True,
            owners=BANK,
        ),
        money(
            "stat_taxes_paid",
            "Taxes",
            "All taxes on the year's returns: federal (with penalties), state, payroll, NIIT, net of credits.",
            after="Debt",
            flow=True,
            default=True,
            owners=PERSON,
        ),
        money(
            "stat_retirement_contrib",
            "401k Contrib",
            "Employee 401k deferrals (pre-tax and Roth) in the year.",
            after="Spending",
            flow=True,
            default=True,
            owners=JOB,
        ),
        money(
            "stat_retirement_match",
            "401k Match",
            "Employer 401k match in the year.",
            after="401k Contrib",
            flow=True,
            default=True,
            owners=JOB,
        ),
        money(
            "stat_ss_income",
            "SS Income",
            "Social Security benefits received in the year, less those an estate paid back.",
            after="Interest Paid",
            flow=True,
            default=True,
            owners=PERSON,
        ),
        money(
            "stat_taxes_paid_federal",
            "Federal Taxes",
            "Federal income tax, including penalties.",
            after="Charity",
            flow=True,
            owners=PERSON,
        ),
        money(
            "stat_taxes_paid_state", "State Taxes", "State income tax.", after="Federal Taxes", flow=True, owners=PERSON
        ),
        money(
            "stat_taxes_paid_ss",
            "SS Taxes",
            "Social Security payroll tax.",
            after="State Taxes",
            flow=True,
            owners=PERSON,
        ),
        money(
            "stat_taxes_paid_medicare",
            "Medicare Taxes",
            "Medicare payroll tax (incl. the additional tax).",
            after="SS Taxes",
            flow=True,
            owners=PERSON,
        ),
        money(
            "stat_taxes_paid_niit",
            "NIIT",
            "Net investment income tax.",
            after="Pension Income",
            flow=True,
            owners=PERSON,
        ),
        money(
            "stat_itemized_deductions",
            "Itemized Deductions",
            "Itemized deductions claimed (0 when standard was taken).",
            after="Stock Unvested",
            flow=True,
            owners=PERSON,
        ),
        money(
            "stat_tax_credits",
            "Credits",
            "Tax credits (child tax credit, ...) claimed.",
            after="Itemized Deductions",
            flow=True,
            owners=PERSON,
        ),
        money(
            "stat_tax_penalties",
            "Penalties",
            "Additional taxes (early-withdrawal penalties) and the estimated tax penalty; part of Federal Taxes.",
            after="Credits",
            flow=True,
            owners=PERSON,
        ),
        money(
            "stat_traditional_ira_balance",
            "Traditional IRA Balance",
            "Traditional IRA balances at year end.",
            after="Net Worth",
        ),
        money(
            "stat_roth_ira_balance",
            "Roth IRA Balance",
            "Roth IRA balances at year end.",
            after="Traditional IRA Balance",
        ),
        money(
            "stat_hsa_balance", "HSA Balance", "Health savings account balances at year end.", after="Roth IRA Balance"
        ),
        money("stat_529_balance", "529 Balance", "529 education plan balances at year end.", after="HSA Balance"),
        money(
            "stat_inherited_ira_balance",
            "Inherited IRA Balance",
            "Balances of accounts inherited from someone other than a spouse (10-year rule), pre-tax and Roth.",
            after="Fixed Income Balance",
        ),
        money(
            "stat_agi",
            "AGI",
            "Adjusted gross income on the year's returns.",
            after="Mortgage Principal",
            flow=True,
            owners=PERSON,
        ),
        money(
            "stat_taxable_income",
            "Taxable Income",
            "Taxable income on the year's returns.",
            after="AGI",
            flow=True,
            owners=PERSON,
        ),
        FrameColumn.of_stat(
            Stat(
                "stat_marginal_rate",
                "Marginal Rate",
                "{:.0f}%",
                max,
                description="Federal ordinary bracket rate (percent) of the last taxable dollar (max across returns).",
                country="US",
            ),
            after="Taxable Income",
            owners=PERSON,
        ),
        FrameColumn.of_stat(
            Stat(
                "stat_standard_deduction_taken",
                "Standard Deduction Taken",
                None,
                max,
                description="Whether a return took the standard deduction (True if any did).",
                default=False,
                country="US",
            ),
            after="Marginal Rate",
            owners=PERSON,
        ),
        money(
            "stat_pretax_withdrawals",
            "Pre-tax Withdrawals",
            "401k/IRA/HSA money the payment waterfall withdrew to pay bills and taxes (RMDs excluded).",
            after="Forced Sales",
            flow=True,
            owners=PERSON,
        ),
    )
