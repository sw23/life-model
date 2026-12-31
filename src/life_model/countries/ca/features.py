# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian pack's features: what is filled in, and what each part of the pack still needs.

The pack's *structure* is complete: Canada is registered, its spec fragment, config model, tax system, account
kinds, public pensions and hooks exist, and the structural rules are real (individual returns, the April 30
settlement, residence by month, the CAD currency, the July-to-June benefit year). Every rule that needs Canadian
law or published numbers belongs to one :class:`Feature` below. Until a feature is filled in:

* the code that needs it raises :class:`CountryFeatureMissing` naming it (each such method says so in its
  docstring, and :func:`missing` is the one place the exception is made);
* the validator refuses a household that uses it, with the error ``country_data_incomplete`` naming the feature
  and what in the spec needs it (:mod:`life_model.countries.ca.validate`), so the error normally comes before a
  run starts;
* ``docs/countries.md`` lists it with its status (the table is generated from :data:`FEATURES` by
  ``scripts/generate_country_status.py``, so it cannot drift from this file).

**Filling in a feature** (see "Filling in a country pack" in ``CONTRIBUTING.md``): implement the methods it lists
in :attr:`Feature.methods`, add its values to the config sections in :attr:`Feature.config_keys` (each from a
primary source, with a ``# vintage:`` comment), write its tests and goldens, then set its :attr:`Feature.status`
to :data:`DONE` (or :data:`PARTIAL` with a :attr:`Feature.note` saying what is left) and regenerate the docs.

There are no placeholder numbers anywhere in the pack: a value that looks real but is not is worse than an error.
"""

from dataclasses import dataclass

from .. import CountryRuleMissing

__all__ = [
    "DONE",
    "FEATURES",
    "MISSING",
    "PARTIAL",
    "STATUSES",
    "CountryFeatureMissing",
    "Feature",
    "feature",
    "missing",
    "status_table",
]

#: Nothing is filled in: the validator refuses a household that needs the feature.
MISSING = "missing"
#: Filled in with known gaps (:attr:`Feature.note`): the validator warns ``country_data_partial``.
PARTIAL = "partial"
#: Filled in, tested and matched by its goldens.
DONE = "done"
STATUSES = (MISSING, PARTIAL, DONE)

#: Where a contributor reads how to fill a feature in.
GUIDE = "'Filling in a country pack' in CONTRIBUTING.md"


@dataclass(frozen=True)
class Feature:
    """One part of Canadian law or data the pack needs.

    * ``code``: the feature's name in errors, the docs and :class:`CountryFeatureMissing` (``"tfsa"``);
    * ``title``: a short human name (``"Tax-Free Savings Account"``);
    * ``covers``: what filling it in implements, in a sentence or two;
    * ``needed_by``: what in a household spec makes the validator require it;
    * ``config_keys``: the :class:`~life_model.countries.ca.config.CAConfigModel` sections or fields it fills
      (``<year>`` is each ``tax_years`` year; a last part with ``*`` is the section's fields of that pattern);
    * ``methods``: the protocol methods and parts that raise :class:`CountryFeatureMissing` until it is filled in;
    * ``status``: :data:`MISSING`, :data:`PARTIAL` or :data:`DONE`, and ``note`` for a partial one.
    """

    code: str
    title: str
    covers: str
    needed_by: str
    config_keys: tuple[str, ...]
    methods: tuple[str, ...]
    status: str = MISSING
    note: str = ""

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"feature {self.code}: status must be one of {STATUSES}, got {self.status!r}")
        if self.status == PARTIAL and not self.note:
            raise ValueError(f"feature {self.code}: a partial feature needs a note saying what is left")


#: Every feature of the Canadian pack, in the order the docs list them.
FEATURES: tuple[Feature, ...] = (
    Feature(
        "federal_tax",
        "Federal income tax (T1)",
        "Net and taxable income, the federal brackets, the non-refundable credits at the lowest rate (basic personal "
        "amount and its phase-down, age, spouse, eligible dependant, pension income, Canada employment, home buyers, "
        "CPP and EI), the deduction for child care expenses, charitable gifts and their carry-forward, the top-up tax "
        "credit, the dividend gross-up and credit, the capital-gain inclusion rate, net capital losses carried "
        "forward, the household pass (the spouse amount, transfers of the age and pension amounts, pension splitting) "
        "and the alternative minimum tax with its carryover.",
        "Every Canadian resident.",
        ("tax_years.<year>.federal",),
        ("CATaxSystem.federal_tax", "CATaxSystem.household_pass"),
        DONE,
    ),
    Feature(
        "ontario_tax",
        "Ontario income tax (ON428)",
        "The Ontario brackets and credits on federal taxable income, the surtax, the Ontario dividend credit, the "
        "Ontario Health Premium, the Ontario tax reduction, the low-income (LIFT) credit, the child care tax credit "
        "(CARE) and Ontario's part of the minimum tax.",
        "Every Ontario resident.",
        ("tax_years.<year>.ontario",),
        ("CATaxSystem.ontario_tax",),
        DONE,
    ),
    Feature(
        "payroll",
        "Payroll contributions and withholding",
        "CPP (base and first additional), CPP2 and EI on each paycheque with the employer's share, the refund of "
        "over-contributions and of EI premiums on small earnings on the return, self-employed CPP, income tax "
        "withholding (the T4127 formulas, with the credits a person claims from their own age and income), the payer's "
        "withholding on a pension and a lump sum, and instalments (the prior-year option).",
        "A Canadian resident with a job, self-employment or a pension paid in Canada.",
        ("tax_years.<year>.payroll",),
        (
            "CATaxSystem.withholds_from",
            "CATaxSystem.payroll",
            "CATaxSystem.withholding",
            "CATaxSystem.covered_earnings",
            "CATaxSystem.payroll_settlement",
            "CATaxSystem.payroll_checks",
            "CATaxSystem.pays_instalments",
            "CATaxSystem.instalments",
            "CATaxSystem.payment_withholding (a pension's payment)",
        ),
        DONE,
    ),
    Feature(
        "rrsp",
        "Registered Retirement Savings Plan",
        "RRSP and spousal RRSP room (earned income, the pension adjustment, carry-forward, the over-contribution "
        "allowance and its monthly tax), the deduction in the year of the contribution, withholding on withdrawals, "
        "and the attribution of a spousal plan's withdrawals.",
        "An rrsp or spousal_rrsp account; jobs[].canada.pension_adjustment.",
        ("tax_years.<year>.accounts.rrsp",),
        (
            "accounts: rrsp, spousal_rrsp rules (RRSPRoom, excess_tax)",
            "spousal: spousal_attribution, settle_attribution, settle_at_death",
            "CATaxSystem.treatment",
            "CATaxSystem.withdrawal_withholding",
            "CATaxSystem.registered_plan_taxes",
        ),
        DONE,
    ),
    Feature(
        "rrif",
        "Registered Retirement Income Fund",
        "The conversion of an RRSP by the end of the year the owner reaches the conversion age (or earlier, by an "
        "event), the minimum withdrawal by age (with the younger-spouse election, and by the first owner's age after a "
        "spouse takes the fund over), and withholding on other withdrawals.",
        "An rrif account; an RRSP (which must convert); a convert_rrsp_to_rrif event; a rrif_spouse_age election.",
        ("tax_years.<year>.accounts.rrif",),
        (
            "accounts: rrif rules, RRIFConversion",
            "CATaxSystem.treatment",
            "CATaxSystem.withdrawal_withholding",
            "events.convert_to_rrif (convert_rrsp_to_rrif)",
        ),
        DONE,
    ),
    Feature(
        "group_plans",
        "Group and locked-in pension plans",
        "A group RRSP or a defined-contribution registered pension plan on a job (its contributions within the room or "
        "the money purchase limit, the employer's share, the pension adjustment it reports), and the locked-in LIRA "
        "with its conversion to a LIF and the LIF's maximum withdrawal.",
        "An rpp_dc or lira account.",
        ("tax_years.<year>.accounts.rrsp",),
        (
            "accounts: rpp_dc, lira rules",
            "CAGroupPlan.on_paycheck and apply",
            "CATaxSystem.treatment",
            "CATaxSystem.withdrawal_withholding",
        ),
    ),
    Feature(
        "tfsa",
        "Tax-Free Savings Account",
        "TFSA room from the eligibility age or arrival, carried forward, a withdrawal restored on the next January 1, "
        "and the over-contribution tax.",
        "A tfsa account.",
        ("tax_years.<year>.accounts.tfsa",),
        (
            "accounts: tfsa rules (TFSARoom, excess_tax)",
            "CATaxSystem.treatment",
            "CATaxSystem.withdrawal_withholding",
            "CATaxSystem.registered_plan_taxes",
        ),
        DONE,
    ),
    Feature(
        "fhsa",
        "First Home Savings Account",
        "The annual and lifetime limits with carry-forward, deductible contributions (at once or later), the monthly "
        "tax on an excess, the tax-free qualifying withdrawal for a first home, transfers to and from an RRSP, closure at "
        "the plan's time limit, and what the holder's spouse, heir or estate receives at a death.",
        "An fhsa account; an fhsa_withdrawal or fhsa_transfer event; an fhsa_deduction election.",
        ("tax_years.<year>.accounts.fhsa",),
        (
            "fhsa: the room, the deduction and the closing",
            "events.fhsa_withdraw and fhsa_transfer (fhsa_withdrawal, fhsa_transfer)",
            "accounts.excess_tax",
            "estate.pass_fhsas, pay_out_plans and leave_plans (a death)",
        ),
        DONE,
    ),
    Feature(
        "hbp",
        "Home Buyers' Plan",
        "RRSP withdrawals for a first home up to the limit, the 89-day rule, repayment over the repayment period, a "
        "shortfall added to income, and a death.",
        "An hbp_withdrawal event; an hbp_repayment election; accounts[].canada.hbp_first_withdrawal.",
        ("tax_years.<year>.accounts.hbp",),
        ("events.hbp_withdraw (hbp_withdrawal)", "hbp.HomeBuyersPlan"),
        DONE,
    ),
    Feature(
        "non_registered_acb",
        "Non-registered accounts (adjusted cost base)",
        "Gains on the average cost of identical properties across all of a taxpayer's accounts (the ACB pool), the "
        "superficial-loss rule, and foreign-currency holdings at each transaction's rate.",
        "A brokerage account of a Canadian resident.",
        ("tax_years.<year>.federal.capital_gain_inclusion_pct",),
        (
            "ACBPools.record (CATaxSystem.record_basis)",
            "ACBPools.gain (CATaxSystem.capital_gain)",
        ),
        DONE,
    ),
    Feature(
        "cpp",
        "Canada Pension Plan",
        "The retirement pension from a statement estimate or the contributory record, the early and late "
        "adjustments, the post-retirement benefit, survivor rules, the death benefit and indexation.",
        "A ca_cpp entry in people[].public_pensions; a claim on ca_cpp (by a non-resident too, with cross_border).",
        ("tax_years.<year>.pensions.cpp_*", "cpp_history"),
        ("CanadaPensionPlan (ca_cpp)", "CPPSurvivorPension", "settle_cpp_at_death (CATaxSystem.on_death)"),
        DONE,
    ),
    Feature(
        "oas",
        "Old Age Security",
        "The OAS pension by years of residence, deferral, the increase at the later age, the recovery tax on the "
        "return and its withholding, and the residence rule for payment abroad. The Guaranteed Income Supplement and the "
        "Allowances are not paid: a household whose income would give them is warned.",
        "A ca_oas entry in people[].public_pensions; a claim on ca_oas (by a non-resident too, with cross_border).",
        (
            "tax_years.<year>.pensions.oas_*",
            "tax_years.<year>.pensions.gis_*",
            "tax_years.<year>.pensions.*allowance_*",
        ),
        (
            "OldAgeSecurity (ca_oas)",
            "the OAS recovery tax in federal_return",
            "CATaxSystem.payment_withholding (the recovery tax withheld from OAS)",
            "supplements.warn_missed (CATaxSystem.household_benefits)",
        ),
        DONE,
    ),
    Feature(
        "ccb",
        "Canada Child Benefit",
        "The benefit per child by age band, phased out on adjusted family net income by the number of children, and the "
        "Ontario Child Benefit paid with it, monthly over the July-to-June benefit year, for the children of each month; "
        "figured again when the parents marry or one dies. The child disability benefit and shared custody are left out.",
        "A Canadian resident household with a child.",
        ("tax_years.<year>.benefits.ccb_*", "tax_years.<year>.ontario_benefits.child_benefit*", "earlier_years"),
        ("CATaxSystem.ccb", "CATaxSystem.benefit_recipient (after a recipient's death)"),
        DONE,
    ),
    Feature(
        "gst_credit",
        "GST/HST credit",
        "The credit on adjusted family net income, with the single supplement, paid quarterly over the July-to-June "
        "benefit year. From July 2026 it is the Canada Groceries and Essentials Benefit, 25% higher to the 2029 return, "
        "with a one-time payment in June 2026.",
        "Every Canadian resident household.",
        ("tax_years.<year>.benefits.gst_*", "earlier_years"),
        ("CATaxSystem.gst_credit", "CATaxSystem.benefit_recipient (after a recipient's death)"),
        DONE,
    ),
    Feature(
        "trillium",
        "Ontario Trillium Benefit",
        "The Ontario sales tax credit, and the Ontario energy and property tax credit on the year's rent and property "
        "tax, on adjusted family net income, paid monthly over the July-to-June benefit year (a small one at once). "
        "The Northern Ontario energy credit and the seniors' homeowners' property tax grant are left out.",
        "Every Ontario resident household.",
        ("tax_years.<year>.ontario_benefits", "earlier_years"),
        ("CATaxSystem.trillium", "CATaxSystem.benefit_recipient (after a recipient's death)"),
        DONE,
    ),
    Feature(
        "housing",
        "Housing",
        "CMHC mortgage-default insurance added to the principal, Ontario land transfer tax with Toronto's municipal "
        "tax and the first-time-buyer refunds, no mortgage-interest deduction, and the principal residence "
        "exemption on a sale.",
        "A home a Canadian resident owns or buys; a buy_home event's home.municipality and first_time_buyer.",
        ("tax_years.<year>.housing",),
        (
            "CAPropertyRules.mortgage_insurance",
            "CAPropertyRules.financed_premium",
            "CAPropertyRules.transfer_tax (reads a buy_home event's home.municipality and first_time_buyer)",
            "CATaxSystem.housing_items",
            "CATaxSystem.home_sale_shares",
        ),
        PARTIAL,
        "Ontario's sales tax on a mortgage insurance premium, paid in cash at closing, is not charged.",
    ),
    Feature(
        "death",
        "Death and estates",
        "The deemed disposition of capital property at death with the spousal rollover, registered accounts on "
        "the final return unless they roll over, the TFSA successor holder, and the Ontario Estate Administration "
        "Tax.",
        "A death in the run: a death_age it reaches, a die event, or stochastic mortality.",
        ("tax_years.<year>.death",),
        (
            "CATaxSystem.on_death",
            "CATaxSystem.basis_at_death",
            "CATaxSystem.inherit_deferred",
            "CATaxSystem.end_deferred",
            "CAPropertyRules.probate",
        ),
        DONE,
    ),
    Feature(
        "health",
        "Health",
        "OHIP, the Ontario Drug Benefit, out-of-pocket cost bands, long-term care co-payments and the medical "
        "expense credit's inputs.",
        "Health costs for a Canadian resident (people[].healthcare).",
        ("tax_years.<year>.health",),
        ("CAHealthSystem", "CALongTermCare.eligible, patient_pay and after_month (Ontario long-term care)"),
    ),
    Feature(
        "cost_levels",
        "Cost levels",
        "What a household in Canada costs unless the spec enters its own, in CAD: the ages of a child's cost bands (their "
        "costs are the spec's to enter: no official figure follows the bands), the long-term care costs and hazards, and "
        "the funeral cost and final-year medical multiplier.",
        "A Canadian resident's child; long-term care (people[].healthcare.long_term_care); healthcare costs charged "
        "at a death (people[].healthcare).",
        ("cost_bands",),
        ("CAConfigModel.cost_levels",),
        PARTIAL,
        "The long-term care costs and hazards, the funeral cost and the final-year medical multiplier are missing.",
    ),
    Feature(
        "life_table",
        "Life table",
        "The Statistics Canada period life table, for stochastic mortality and annuity pricing while living in Canada.",
        "Stochastic mortality, an annuity, or a pension's computed lump sum or actuarial survivor reduction for a "
        "Canadian resident.",
        (),
        ("CAMortalityTable.annual_probability",),
    ),
    Feature(
        "indexation",
        "Indexation",
        "Projecting the year table past its last published year by the CAD CPI, each indexed amount rounded "
        "to its multiple.",
        "A run past the last year in tax_years (once the table has a year).",
        ("indexation",),
        ("CAConfigModel.for_year",),
        DONE,
    ),
    Feature(
        "cross_border",
        "Cross-border",
        "Part-year and non-resident returns, the departure and arrival rules, Canada's view of foreign registered "
        "plans, and the foreign tax credit.",
        "A Canadian connection in a month the person does not live in Canada (an account there, a citizenship, or a "
        "move); a Canadian resident's U.S. account, U.S. job or Social Security; a non-resident's claim on ca_cpp or "
        "ca_oas; an event that opens, buys or starts any of these.",
        (),
        (
            "CATaxSystem.connections (non-resident months)",
            "CATaxSystem.on_emigrate",
            "CATaxSystem.on_immigrate",
            "CATaxSystem.treatment (foreign kinds)",
            "CATaxSystem.payment_withholding (a non-resident's tax)",
        ),
    ),
)


class CountryFeatureMissing(CountryRuleMissing):
    """A Canadian rule that is not filled in yet: ``feature`` is the :class:`Feature` code.

    A :class:`~life_model.countries.CountryRuleMissing`, deliberately not a ``NotImplementedError``, which some
    neutral code reads as "this system has no view": a missing Canadian rule must stop the run, never be skipped.
    """

    def __init__(self, feature_code: str):
        found = feature(feature_code)
        self.feature = found.code
        super().__init__(
            f"Canada's {found.code!r} feature ({found.title}) is not filled in yet, so the pack cannot compute it. "
            f"See {GUIDE}; docs/countries.md lists each feature's status."
        )


def feature(code: str) -> Feature:
    """The feature ``code``; raises ``KeyError`` naming the known codes otherwise."""
    for found in FEATURES:
        if found.code == code:
            return found
    raise KeyError(f"no Canadian feature {code!r} (known: {', '.join(f.code for f in FEATURES)})")


def missing(code: str) -> CountryFeatureMissing:
    """The :class:`CountryFeatureMissing` error for feature ``code``, for a method to raise: ``raise missing("tfsa")``."""
    return CountryFeatureMissing(code)


def status_table() -> str:
    """The Markdown status table ``docs/countries.md`` shows (``scripts/generate_country_status.py`` writes it)."""
    rows = ["| Feature | Status | What it covers | Needed by |", "|---|---|---|---|"]
    for found in FEATURES:
        status = found.status if not found.note else f"{found.status}: {found.note}"
        rows.append(f"| `{found.code}` ({found.title}) | {status} | {found.covers} | {found.needed_by} |")
    return "\n".join(rows) + "\n"
