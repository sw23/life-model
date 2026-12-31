# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. part of a person: the federal tax state that follows them across years.

:class:`USProfile` is the U.S. pack's ``Country.profile_factory``, so ``person.profile("US")`` is one. It
holds the filing election, the returns and the AGI by year, the carryforwards (capital and business losses, charitable
gifts, the minimum tax credit), the saver's-credit distribution lookback, the estimated-payment policy, the
year's withholding and estimated payments, the balance due or refund of the last return, and what the year's limits
count (elective deferrals, Roth conversions, HSA reimbursements, qualified charitable distributions).

What U.S. rules remember about a child is on the child (:func:`student_record`), so it goes with them when they
join another household.

The U.S. alias table (:mod:`life_model.countries.us.aliases`) gives ``Person`` the legacy names
(``person.filing_status``, ``person.agi_history``, ...) that read and write this record. U.S. code reaches it with
:func:`us_profile`, which makes it on the first call for a person the U.S. never connected to
(``person.profile("US")`` then raises a KeyError): the record is kept aside and becomes the person's U.S. profile if
they connect later. A person nothing U.S. asks about has none.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ...people.country_profile import CountryProfile, ElectionTerm
from .income_rules import US_TAX_CURRENCY
from .ira_year import IRAYear
from .tax.federal import FilingStatus

if TYPE_CHECKING:
    from collections.abc import Callable

    from ...housing.home import Home
    from ...people.person import Person
    from ...tax.income import IncomeEntry
    from ...tax_system import ReturnHousehold
    from .agents.hsa import HealthSavingsAccount
    from .joint_return import SeparateTax
    from .tax.payments import EstimatedPayments, Form2210
    from .tax.return_record import TaxReturn

__all__ = ["StudentRecord", "USProfile", "student_record", "us_filing_status", "us_profile", "us_record"]


#: The election by which a married couple files separate returns.
SEPARATE_RETURNS = "married_filing_separately"


class USProfile(CountryProfile):
    """A person's U.S. tax state."""

    def __init__(self, person: "Person", country: str = "US"):
        super().__init__(person, country)
        self._filing_status: FilingStatus = (
            FilingStatus.MARRIED_FILING_JOINTLY if _married(person) else FilingStatus.SINGLE
        )
        #: Federal estimated tax payments policy (:class:`~life_model.countries.us.tax.payments.EstimatedPayments`).
        self.estimated_payments: EstimatedPayments | None = None
        #: Tax payments by tax year (withholding, estimated payments): ``TaxPayments`` records.
        self.tax_payments: dict = {}
        #: The balance due on a filed return, payable in April (a liability, ``TaxDue:<id>``), and a refund
        #: receivable in April (an asset, ``TaxRefund:<id>``).
        self.taxes_owed: float = 0.0
        self.tax_refund_due: float = 0.0
        #: The person's share of the return's AGI by year (Medicare IRMAA reads it with a two-year lookback).
        self.agi_history: dict[int, float] = {}
        #: A full year's AGI for each year whose return covered fewer than twelve months (a run's part-year first year).
        self.full_year_agi: dict[int, float] = {}
        #: Who was on each year's return, and how many dependents it claimed.
        self.return_households: dict[int, ReturnHousehold] = {}
        #: A full year's Form 2210 tax for the same years, with a full year of the costs its deductions and credits count:
        #: the next year's estimated tax safe harbor.
        self.full_year_tax: dict[int, float] = {}
        #: The person's part of the tax on their joint return, ``(tax year, 0 to 1)``, when the two spouses file apart the
        #: year after (:mod:`~life_model.countries.us.prior_year_tax`).
        self.part_of_joint_tax: tuple[int, float] | None = None
        #: The person's tax on a separate return for the year of their last joint one that left a balance or a refund,
        #: ``(tax year, tax)`` (:mod:`~life_model.countries.us.joint_return`).
        self.separate_tax: tuple[int, SeparateTax] | None = None
        #: The AGI estimated before any return is filed, ``(year, amount)``
        #: (:func:`~life_model.countries.us.earlier_income.estimated_agi`).
        self.agi_estimate: tuple[int, float] | None = None
        #: The return the person was on each year (shared by both spouses of a joint return).
        self.tax_returns: dict[int, TaxReturn] = {}
        #: The choice of a couple filing separately, ``(tax year, whether both itemize, what it saves)``: made once a
        #: year, when the first of them settles (``USFilingUnit.prepare_year_end``).
        self.separate_deduction_choice: tuple[int, bool, float] | None = None
        #: The same choice on a full year's figures, for :attr:`full_year_tax`.
        self.full_year_deduction_choice: tuple[int, bool, float] | None = None
        #: Cash charitable gifts above the AGI limit, carried forward as ``(year given, amount)``.
        self.charitable_carryforwards: list[tuple[int, float]] = []
        #: Appreciated-property gifts above the 30% limit, carried forward as ``(year given, amount)``.
        self.charitable_property_carryforwards: list[tuple[int, float]] = []
        #: Capital losses beyond the year's ordinary offset, carried to later years.
        self.capital_loss_carryforward: float = 0.0
        #: Net operating losses carried to later years (:mod:`~life_model.countries.us.tax.net_operating_loss`).
        self.net_operating_loss_carryforward: float = 0.0
        #: Losses of qualified businesses that reduce later years' qualified business income (IRC §199A(c)(2)).
        self.qbi_loss_carryforward: float = 0.0
        #: The minimum tax credit carried to later years (Form 8801): a spouse's own part of a joint return's.
        self.amt_credit_carryforward: float = 0.0
        #: Taxable retirement distributions by year, for the saver's-credit testing period (Form 8880).
        self.retirement_distribution_history: dict[int, float] = {}
        #: What annuities and pensions that ended with a life had left of their after-tax money, by the year it is
        #: deducted in (IRC §72(b)(3)).
        self.unrecovered_annuity_basis: dict[int, float] = {}
        #: The fourth estimated-tax installment decided at December's settlement, ``(tax year, amount)``,
        #: paid in January.
        self.estimated_q4: tuple[int, float] | None = None
        #: The last return's underpayment penalty as a function of the date of death, ``(tax year, function)``: a death
        #: before the return is due ends its interest (:func:`~life_model.countries.us.tax.payments.end_penalty_at_death`).
        self.penalty_by_death: tuple[int, Callable[..., Form2210]] | None = None
        #: A U.S. person's foreign fund accounts under mark-to-market (IRC §1296), by the account's ``unique_id``: the
        #: unrealized gain already taxed and the net inclusions not yet reversed by a loss (dollars).
        self.pfic_unrealized: dict[int, float] = {}
        self.pfic_inclusions: dict[int, float] = {}
        #: The U.S. basis of each treaty-deferred foreign pension, by the account's ``unique_id`` (the account's
        #: currency).
        self.foreign_pension_basis: dict[int, float] = {}
        #: The unified estate-tax exemption used during life by taxable gifts (irrevocable trust funding above the
        #: annual gift exclusion); the estate tax subtracts it from the exemption at death.
        self.estate_exemption_used: float = 0.0
        #: Whether the person's estate owed federal estate tax (set at the death).
        self.estate_tax_due: bool = False
        #: The person's marriages in the run, in order: each spouse, and the ``(year, month)`` of the wedding, None for a
        #: marriage from before the run that gives no month.
        self.marriages: list[tuple[Person, tuple[int, int] | None]] = []
        #: The HSAs opened for the person, whoever has them now: they state the person's HDHP coverage.
        self.hsas_opened: list[HealthSavingsAccount] = []
        #: The month of the last home sale whose gain, or part of it, was excluded (IRC §121(b)(3)).
        self.last_excluded_home_sale: tuple[int, int] | None = None
        #: The main homes whose sale met the tests of IRC §121 on the person's return, each with the year of the sale.
        self.main_homes_sold: list[tuple[Home, int]] = []
        #: This year's elective 401(k) deferrals (pre-tax and Roth), over all of the person's jobs: the §402(g) limit
        #: is the person's.
        self.elective_deferrals_ytd: float = 0.0
        #: This year's Roth conversions.
        self.roth_conversions_ytd: float = 0.0
        #: This year's distributions from the person's traditional IRAs, for Form 8606.
        self.ira_year = IRAYear()
        #: The one of the last year that ended, ``(year, what was noted of it)``.
        self.last_ira_year: tuple[int, IRAYear] | None = None
        #: What the year-end adjustments posted to the person's income ledger so far, but for those of the IRAs: a conversion
        #: to the top of a bracket has them made before the settlement does (``tax.household.post_year_end_adjustments``).
        self.year_end_adjustments: list[IncomeEntry] = []
        #: At the person's death: their jobs and pensions, which an heir has from then on, and whether one of them covered
        #: the person in the year (:func:`~life_model.countries.us.tax.household.active_participant`); None before it.
        self.work_at_death: list[Any] = []
        self.covered_at_death: bool | None = None
        #: Medical costs reimbursed tax-free from HSAs this year.
        self.hsa_medical_reimbursed: float = 0.0
        #: This year's qualified charitable distributions, over all of the person's IRAs.
        self.charitable_distributions_ytd: float = 0.0
        #: The IRA contributions deducted for earlier years in which the person was 70½ or older, less what has offset
        #: qualified charitable distributions (IRC §408(d)(8)(A)), in dollars: line 1 of the QCD Adjustment Worksheet of Pub.
        #: 590-B. As much of their next ones is taxed.
        self.deducted_after_70_half: float = 0.0

    def last_year_for_estimates(self, year: int) -> tuple[float, float] | None:
        """The tax and the AGI of the year before ``year`` that the estimated tax of the person's return of ``year`` goes by:
        those of its return, or after a change of who files together the two spouses' or the person's part
        (:func:`~life_model.countries.us.prior_year_tax.last_year_for_estimates`). None without a return."""
        from .prior_year_tax import last_year_for_estimates

        person = self.person
        if person is None:
            return None
        spouse = person.spouse or getattr(person, "deceased_spouse_this_year", None)
        joint = spouse is not None and self.filing_status is FilingStatus.MARRIED_FILING_JOINTLY
        # (Between two years, the spouse who died in the one before is still on record.)
        if joint and (spouse.death_period is None or spouse.death_period[0] >= year):
            return last_year_for_estimates([person, spouse], year)
        return last_year_for_estimates([person], year)

    def on_year_end(self) -> None:
        """Start the next year's limits empty."""
        self.elective_deferrals_ytd = 0.0
        self.roth_conversions_ytd = 0.0
        if self.person is not None:
            self.last_ira_year = self.person.model.year, self.ira_year
        self.deducted_after_70_half = self.deducted_after_70_half_now()
        self.ira_year = IRAYear()
        self.year_end_adjustments = []
        self.hsa_medical_reimbursed = 0.0
        self.charitable_distributions_ytd = 0.0

    def deducted_after_70_half_now(self) -> float:
        """:attr:`deducted_after_70_half` with this year's deduction (the one so far, before the year end), less what this
        year's qualified charitable distributions take of it."""
        from .tax.household import ira_deducted_after_70_half

        person = self.person
        if person is None:
            return self.deducted_after_70_half
        deducted = self.ira_year.deducted_after_70_half
        if deducted is None:
            deducted = ira_deducted_after_70_half(person)
        taxed = sum(entry.amount_in(US_TAX_CURRENCY, person.model.fx) for entry in self.ira_year.gifts)
        return max(0.0, self.deducted_after_70_half + deducted - taxed)

    @property
    def filing_status(self) -> FilingStatus:
        """The filing status the person files under this year: single, or for a married person jointly, unless either
        spouse elects separate returns for the year (:data:`SEPARATE_RETURNS`). Setting it replaces the status until
        the marriage changes."""
        status = self._filing_status
        if status is FilingStatus.MARRIED_FILING_JOINTLY and self._elects_separate():
            return FilingStatus.MARRIED_FILING_SEPARATELY
        return status

    @filing_status.setter
    def filing_status(self, status: FilingStatus) -> None:
        self._filing_status = status

    def _elects_separate(self) -> bool:
        """Whether the person, or their spouse (one who died this year included), elects separate returns this year."""
        person = self.person
        if person is None:
            return False
        if self.elections and self.election(SEPARATE_RETURNS, person.model.year):
            return True
        spouse = getattr(person, "spouse", None) or getattr(person, "deceased_spouse_this_year", None)
        record = None if spouse is None else us_record(spouse)
        return bool(record and record.elections and record.election(SEPARATE_RETURNS, person.model.year))

    def elections_in_effect(self) -> "list[ElectionTerm]":
        """The person's elections, with a status set to separate returns directly as the election it is."""
        if self._filing_status is not FilingStatus.MARRIED_FILING_SEPARATELY or not _married(self.person):
            return self.elections
        kept = [term for term in self.elections if term.name != SEPARATE_RETURNS]
        return [*kept, ElectionTerm(SEPARATE_RETURNS, True, None, None)]

    def note_death(self) -> None:
        """Keep, as the person dies, what their last return needs of the accounts, jobs and pensions that pass on."""
        from .tax.household import active_participant

        person = self.person
        if person is None or self.covered_at_death is not None:
            return
        self.ira_year.note_death(person)
        self.covered_at_death = active_participant(person)
        self.work_at_death = [*person.jobs, *person.pensions]

    def on_marriage(self, spouse: "Person") -> None:
        """A marriage starts married filing jointly (unless a spouse elects separate returns, :attr:`filing_status`), and
        a wedding in the run is when a Social Security claim on the spouse's record can begin."""
        self.filing_status = FilingStatus.MARRIED_FILING_JOINTLY
        if self.person is None:
            return
        model = self.person.model
        under_way = model.period > 0 or model.current_stage is not None
        month = (model.year, model.month) if under_way else None
        self.marriages.append((spouse, month))
        claim = self.person.public_pension_claims.get("social_security")
        if claim is not None:
            claim.note_marriage(month)

    def on_widowhood_over(self) -> None:
        """A surviving spouse files jointly for the year of the death, then single (or, through the unit's grouping,
        as a qualifying surviving spouse or head of household)."""
        self.filing_status = FilingStatus.SINGLE


def _married(person: "Person | None") -> bool:
    """Whether ``person`` is married now, or was widowed this year (a joint return for the year of the death)."""
    return getattr(person, "spouse", None) is not None or getattr(person, "deceased_spouse_this_year", None) is not None


def us_profile(person: "Person") -> USProfile:
    """The person's U.S. record, whether or not the U.S. is connected to them (``Person.country_record``: made on
    the first call for a person the U.S. never connected to; see the module docstring)."""
    profile = person._profiles.get("US")
    return person.country_record("US") if profile is None else profile  # type: ignore[return-value]


def us_record(person: "Person") -> USProfile | None:
    """The person's U.S. record when they hold one (connected, or kept aside for a later connection), else None: for
    U.S. code that only reads, so asking about a person the U.S. never touched makes no record."""
    profile = person._profiles.get("US")
    return person.country_record("US", make=False) if profile is None else profile  # type: ignore[return-value]


@dataclass
class StudentRecord:
    """What the American opportunity credit remembers about a student (IRC §25A(b)(2))."""

    #: The tax years the credit was claimed for them (at most four).
    aotc_years_claimed: int = 0
    #: ``(year, dollars)``: the year's education costs kept out of 529 plans so that they can earn the credit.
    aotc_reserve: tuple[int, float] = (0, 0.0)


def student_record(child: Any) -> StudentRecord:
    """The U.S. record of ``child`` (``Child.country_records``), made on the first call."""
    return child.country_records.setdefault("US", StudentRecord())


def us_filing_status(person: "Person") -> FilingStatus:
    """The filing status on the person's U.S. record; single for a person without one (no record is made)."""
    record = us_record(person)
    return FilingStatus.SINGLE if record is None else record.filing_status
