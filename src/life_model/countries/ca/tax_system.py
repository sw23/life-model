# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian tax system, :class:`CATaxSystem` (``Country.tax_system`` of the CA pack).

It implements every :class:`~life_model.tax_system.TaxSystem` method. What does not depend on Canadian law is real:

* **Connections.** Canada taxes a person it is connected to (``person.profile("CA")`` exists: a residence there, an
  account or a job there) as ``RESIDENT`` in the months they live in Canada and ``NONRESIDENT`` in the others. A
  person never connected to Canada has no connection, so a household without a Canadian link never reaches this
  code past that check.
* **Filing.** Everyone files their own return: one ``FilingUnit`` per person, kind ``"individual"``. The household
  interactions (credit transfers, pension splitting) are settled first, by :meth:`household_pass`.
* **The calendar.** The calendar year, settled on April 30 of the next year
  (:data:`~life_model.countries.ca.calendar.CA_TAX_CALENDAR`); benefits over the July-to-June benefit year that a
  return determines (:meth:`benefits`).
* **The return's structure** (:meth:`compute`): the year's income in CAD (:meth:`income`), the federal part
  (:meth:`federal_tax`), the province's part (:meth:`provincial_tax`, Ontario's :meth:`ontario_tax`) and, for a
  person with Canadian pay, the payroll contributions settled on the return (:meth:`payroll_settlement`), less what
  was withheld and paid in instalments during the year (recorded in ``person.profile("CA").payments``). The result
  is a neutral ``TaxResult`` in CAD whose ``detail`` is a :class:`~life_model.countries.ca.returns.CAReturn`.
* **Settlement** (:meth:`settle`): a year paid as it went (withholding or instalments) accrues its balance to
  ``TaxDue:<id>:CA`` / ``TaxRefund:<id>:CA``, settled on April 30; otherwise the year's tax is paid as a December
  lump, the same rule the engine applies to every system, less what is withheld from the withdrawal that pays it.

Each method that needs Canadian law raises :class:`~life_model.countries.ca.features.CountryFeatureMissing`, naming
its feature, until that feature is filled in; its docstring says which. The validator refuses a household that
needs a missing feature before it is built (``country_data_incomplete``), so these errors are a backstop. Filling a
feature in means replacing the ``raise missing(...)`` of its methods with the rule, reading the year's values from
``member.model.year_config_for("CA", year).this_year`` (:class:`~life_model.countries.ca.config.CATaxYear`).
"""

import datetime
from collections.abc import Iterable
from dataclasses import replace
from typing import Any

from ...cross_border import entries_for
from ...ledger import FlowKind
from ...property_rules import HomeSaleShare, HousingItems
from ...tax.income import IncomeEntry, IncomeType
from ...tax_system import (
    NONRESIDENT,
    RESIDENT,
    AccountTreatment,
    CoveredEarnings,
    FilingUnit,
    Instalment,
    PayrollCheck,
    PayrollItem,
    RegionPack,
    ScheduledPayment,
    Segment,
    TaxInputs,
    TaxResult,
    TaxSystemDefaults,
    WithheldTax,
    YearEndSettlement,
)
from .accounts import CA_TREATMENTS, KIND_FEATURES, excess_tax
from .benefits import (
    after_death,
    ccb_payments,
    family_of,
    gst_payments,
    housing_paid,
    pay_the_estate,
    repay_what_was_ahead,
    trillium_payments,
)
from .calendar import CA_TAX_CALENDAR, INSTALMENT_DAY, INSTALMENT_MONTHS
from .children import leave_children, require_costs
from .config import CATaxYear
from .couple import settle_after_remarriage, settle_couple
from .estate import (
    CRA,
    designate_homes,
    estate_income_tax,
    heir_of,
    leave_holdings,
    leave_plans,
    pass_first_home_plans,
    pass_funds,
    pass_holding,
    pass_home,
    pass_tfsa_excess,
    pay_out_plans,
    probate_value,
)
from .facts import carry_forward, return_contributions, spousal_income, t1_facts, year_law
from .features import missing
from .first_home import keep_homes
from .gifts import claimed_gifts, saved_the_year_before
from .on428 import ontario_return
from .payroll import (
    CPP,
    CPP2,
    EI,
    Contributions,
    PaidEarlier,
    contributions_on,
    lump_sum_tax,
    paycheque_tax,
    pension_tax,
    pensionable_months,
)
from .pensions import CA_CPP, CA_OAS, settle_cpp_at_death
from .profile import Withheld, ca_profile
from .property import exempt_gain
from .provinces import PROVINCES, require_pack
from .returns import NO_PART, CAIncome, CAIncomeItem, CAReturn, TaxPart
from .spousal import settle_at_death, settle_attribution
from .supplements import warn_missed
from .t1 import SINGLE, federal_return
from .td1 import withholding_law

__all__ = ["CA_TAX_SYSTEM", "PAY_TYPES", "CATaxSystem"]

#: The income types that are pay from work (a person with Canadian pay has a payroll part on the return).
PAY_TYPES = (IncomeType.WAGES, IncomeType.SELF_EMPLOYMENT)
#: Where Canadian tax and contributions are paid (a ledger sink).
_CRA = CRA
#: The program EI premiums pay into (no benefit is modeled).
_EI_PROGRAM = "ca_ei"
#: The income types of a sale's gain.
_GAIN_TYPES = (IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.SHORT_TERM_CAPITAL_GAIN)


class CATaxSystem(TaxSystemDefaults):
    """Canada's tax system (see the module docstring)."""

    country = "CA"
    currency = "CAD"
    calendar = CA_TAX_CALENDAR

    def __repr__(self) -> str:
        return "CATaxSystem()"

    # ----------------------------------------------------------------------------------------------
    # Who Canada taxes, and how they file
    # ----------------------------------------------------------------------------------------------

    def connections(self, person: Any, year: int) -> list[Segment]:
        """``RESIDENT`` in the months ``person`` lives in Canada, ``NONRESIDENT`` in the others, for a person Canada is
        connected to; nothing for anyone else. (Taxing a non-resident's Canadian income is the ``cross_border``
        feature's: :meth:`compute` raises for a return with non-resident months.)"""
        profiles = getattr(person, "profiles", None)
        if not isinstance(profiles, dict) or self.country not in profiles:
            return []
        kinds = [
            RESIDENT if person.residence_at(year, month).country == self.country else NONRESIDENT
            for month in range(1, 13)
        ]
        segments = []
        start = 1
        for month in range(2, 14):
            if month == 13 or kinds[month - 1] is not kinds[start - 1]:
                segments.append(Segment(kinds[start - 1], start, month - 1))
                start = month
        return segments

    def filing_units(self, people: Any, year: int, household: Any) -> list[FilingUnit]:
        """One individual return per person."""
        return [FilingUnit(self.country, year, (person,), "individual") for person in people]

    def pays_separately(self, person: Any, year: int) -> bool:
        """False: filing individually is not an election that keeps a couple's money apart."""
        return False

    def region_packs(self, unit: FilingUnit, year: int) -> list[RegionPack]:
        """The provinces the member lived in during ``year``, each with its months (``pack`` is the
        :class:`~life_model.countries.ca.provinces.Province`)."""
        (member,) = unit.members
        months: dict[str, list[int]] = {}
        for month in range(1, 13):
            place = member.residence_at(year, month)
            if place.country == self.country:
                months.setdefault(place.region, []).append(month)
        return [
            RegionPack(self.country, code, tuple(found), PROVINCES.get(code))
            for code, found in months.items()
            if code is not None
        ]

    # ----------------------------------------------------------------------------------------------
    # The return
    # ----------------------------------------------------------------------------------------------

    def income(self, member: Any, year: int, inputs: TaxInputs) -> CAIncome:
        """``member``'s income entries for ``year`` so far, then their hypothetical additions in ``inputs``, each in
        CAD at the rate of its own month (a hypothetical entry without a month, at the current month's), at the
        amount received (``IncomeEntry.received``: a public pension benefit's gross, never the U.S. return's
        taxable share). A benefit's program is its entry's ``source`` (``"ca_cpp"``, ``"ca_oas"``). An entry booked with
        the part each country's system excludes (a home's gain, a pension with an employee basis) counts at the gross less
        Canada's own part (``IncomeEntry.taxable_for``): the principal residence exemption and the gain on the other
        owner's return, and nothing of a pension.

        A brokerage sale's gains are the ACB pools' (``non_registered_acb``), in place of the engine's lot gains. What another
        country's return posted for itself is left out (:func:`~life_model.cross_border.entries_for`).

        The CRA's own rule for foreign-currency income (the rate on the day, or the year's average) is the ``cross_border`` feature's to set."""
        model = member.model
        fx = model.fx

        def sale_gain(entry) -> bool:
            return entry.income_type in _GAIN_TYPES and entry.source == "brokerage_sale"

        def received(entry) -> float:
            if entry.attributes and "excluded" in entry.attributes:
                entry = replace(entry, amount=entry.taxable_for(self.country), gross=0.0)
            return entry.amount_in(self.currency, fx, field="received")

        def item(entry) -> CAIncomeItem:
            month = entry.month if entry.month is not None else model.month
            return CAIncomeItem(
                entry,
                month,
                received(entry),
                entry.amount_in(self.currency, fx, field="gross"),
            )

        entries = entries_for(self.country, member.income.entries, model)
        items = [item(entry) for entry in entries if not sale_gain(entry)]
        items += [item(entry) for who, entry in inputs.hypothetical if who is member]
        pools = ca_profile(member).acb_pools
        for month, gain, source in pools.gains.get((member.unique_id, year), ()):
            entry = IncomeEntry(IncomeType.LONG_TERM_CAPITAL_GAIN, gain, source="acb_pool", month=month, currency="CAD")
            entry.source_country = source
            items.append(CAIncomeItem(entry, month, gain, 0.0))
        return CAIncome(year, tuple(items))

    def province_of(self, member: Any, year: int) -> str:
        """The province whose tax applies to ``member``'s return for ``year``.

        Raises:
            UnknownRegionError: the member lived in a province without a tax pack, or in Canada without a province.
        """
        codes = [pack.region for pack in self.region_packs(FilingUnit(self.country, year, (member,), ""), year)]
        if not codes:
            require_pack(None)
        for code in codes:
            require_pack(code)
        return codes[-1]

    def compute(self, unit: FilingUnit, year: int, inputs: TaxInputs) -> TaxResult:
        """``unit``'s return for ``year`` (see the module docstring). It records nothing.

        Raises:
            CountryFeatureMissing: a part the return needs is not filled in (``federal_tax``, the province's,
                ``payroll``), or the return has non-resident months or a foreign tax input (``cross_border``).
            UnknownRegionError: the member lived in a province without a tax pack.
        """
        (member,) = unit.members
        if any(segment.kind is not RESIDENT for segment in self.connections(member, year)) or inputs.foreign_tax:
            raise missing("cross_border")
        province = self.province_of(member, year)
        income = self.income(member, year, inputs)
        federal = self.federal_tax(member, year, income, inputs)
        provincial = self.provincial_tax(province, member, year, income, federal, inputs)
        payroll = self.payroll_settlement(member, year, income) if income.total(*PAY_TYPES) else NO_PART
        registered = self.registered_plan_taxes(member, year, income)
        payments = ca_profile(member).payments.get(year)
        withheld = payments.withheld if payments is not None else 0.0
        instalments = payments.instalments if payments is not None else 0.0
        year_before = self.gifts_the_year_before(member, year, income, federal)
        parts = (federal, provincial, registered, year_before)
        total = sum(part.total for part in parts) + payroll.total
        return TaxResult(
            self.country,
            year,
            self.currency,
            income_tax_national=federal.tax + federal.credits_nonrefundable,
            income_tax_regional=provincial.tax + provincial.credits_nonrefundable,
            payroll_employee=payroll.total,
            credits_nonrefundable_used=sum(part.credits_nonrefundable for part in parts),
            credits_refundable=sum(part.credits_refundable for part in parts),
            other_taxes=sum(part.other_taxes for part in parts),
            total=total,
            withheld=withheld,
            instalments_paid=instalments,
            balance_due=total - withheld - instalments,
            marginal_rate=federal.marginal_rate + provincial.marginal_rate,
            by_member={member.unique_id: total},
            detail=CAReturn(
                member.unique_id,
                year,
                province,
                income,
                federal,
                provincial,
                payroll,
                withheld,
                instalments,
                registered,
                year_before,
            ),
        )

    def preview(self, unit: FilingUnit, year: int, inputs: TaxInputs) -> float:
        """What is left to pay of the year's tax: a withdrawal that pays it in December has tax withheld, which the later
        steps of the waterfall need not raise again."""
        return self.compute(unit, year, inputs).balance_due

    def federal_tax(self, member: Any, year: int, income: CAIncome, inputs: TaxInputs) -> TaxPart:
        """The federal part of ``member``'s T1 for ``year`` (:func:`~life_model.countries.ca.t1.federal_return`, on the
        terms the household pass settled, claiming the gifts that lower the tax,
        :func:`~life_model.countries.ca.gifts.claimed_gifts`), whose ``detail`` is the :class:`~life_model.countries.ca.t1.T1Return`. The
        OAS pension repaid is its ``other_taxes``.

        Raises:
            CountryFeatureMissing: the income needs a feature that is not filled in (``cross_border``).
            LookupError: ``year`` is before the first one in the year table.
        """
        law = year_law(member, year)
        facts = t1_facts(member, year, income, law, ca_profile(member).carried_into(year))
        terms = inputs.household.get("terms", SINGLE)
        if facts.gifts:
            facts = replace(facts, gifts=claimed_gifts(facts, terms, law))
        figured = federal_return(facts, terms, law.federal, law.pensions)
        return TaxPart(
            tax=figured.tax,
            other_taxes=figured.recovery_tax,
            credits_nonrefundable=figured.credits_used,
            marginal_rate=figured.marginal_rate,
            lines=figured.lines,
            detail=figured,
        )

    def provincial_tax(
        self, province: str, member: Any, year: int, income: CAIncome, federal: TaxPart, inputs: TaxInputs
    ) -> TaxPart:
        """The part of ``member``'s return for ``province`` (only Ontario has a pack: :meth:`ontario_tax`)."""
        if province == "ON":
            return self.ontario_tax(member, year, income, federal, inputs)
        require_pack(province)  # raises for a province without a pack
        raise AssertionError(f"province {province} has a pack but no part in provincial_tax")

    def ontario_tax(self, member: Any, year: int, income: CAIncome, federal: TaxPart, inputs: TaxInputs) -> TaxPart:
        """The ON428 part of ``member``'s return for ``year`` (:func:`~life_model.countries.ca.on428.ontario_return`),
        figured on the federal part (``federal.detail``). The Ontario Health Premium is its ``other_taxes``, and the child
        care tax credit its refundable credit."""
        law = year_law(member, year)
        facts = t1_facts(member, year, income, law, ca_profile(member).carried_into(year))
        terms = inputs.household.get("terms", SINGLE)
        figured = ontario_return(facts, terms, federal.detail, law.federal.senior_age, law.ontario)
        return TaxPart(
            tax=figured.tax,
            other_taxes=figured.health_premium,
            credits_nonrefundable=figured.credits_used,
            credits_refundable=figured.child_care_credit,
            marginal_rate=figured.marginal_rate,
            lines=figured.lines,
            detail=figured,
        )

    def payroll_settlement(self, member: Any, year: int, income: CAIncome) -> TaxPart:
        """The payroll contributions settled on ``member``'s return for ``year``: CPP payable on business income (line
        42100), and the refund of CPP and EI withheld above what the year's earnings required (lines 44800 and 45000),
        as a refundable credit (Schedule 8, :func:`~life_model.countries.ca.payroll.settle_contributions`)."""
        profit = income.total(IncomeType.SELF_EMPLOYMENT)
        settled = return_contributions(member, year, profit, year_law(member, year))
        lines = {
            "T1:42100": settled.self_employed_payable,
            "T1:44800": settled.cpp_refund,
            "T1:45000": settled.ei_refund,
        }
        return TaxPart(
            other_taxes=settled.self_employed_payable,
            credits_refundable=settled.cpp_refund + settled.ei_refund,
            lines={line: amount for line, amount in lines.items() if amount},
            detail=settled,
        )

    def registered_plan_taxes(self, member: Any, year: int, income: CAIncome) -> TaxPart:
        """The monthly taxes on ``member``'s over-contributions, which have returns of their own (T1-OVP, RC243 and RC728) but
        are settled with the year's tax (:func:`~life_model.countries.ca.accounts.excess_tax`), and the tax on what an
        estate that nobody inherits has of the member's FHSAs (its T3 return)."""
        taxes = excess_tax(member, year, income)
        left = ca_profile(member).estate_income if member.is_deceased else 0.0
        if left:
            taxes["T3"] = estate_income_tax(left, year_law(member, year))
        return TaxPart(other_taxes=sum(taxes.values()), lines=taxes) if taxes else NO_PART

    def gifts_the_year_before(self, member: Any, year: int, income: CAIncome, federal: TaxPart) -> TaxPart:
        """What the gifts that ``member``'s last return leaves give back of the tax of the year before, as a refundable credit
        (:func:`~life_model.countries.ca.gifts.saved_the_year_before`): nothing when the run has no return for that year."""
        settled = ca_profile(member).settled_on
        if federal.detail is None or not member.is_deceased or settled is None or settled[0] != year - 1:
            return NO_PART
        given = t1_facts(member, year, income, year_law(member, year), ca_profile(member).carried_into(year)).gifts
        left = given - federal.detail.gifts_first_tier - federal.detail.gifts_above
        _, facts, terms = settled
        saved = saved_the_year_before(facts, terms, year_law(member, year - 1), left)
        return TaxPart(credits_refundable=saved, lines={"T1-ADJ:refund": saved}) if saved > 0 else NO_PART

    def prepare_year_end(self, unit: FilingUnit, year: int) -> None:
        """Settle who reports the year's withdrawals from spousal plans, the member's and their spouse's
        (:func:`~life_model.countries.ca.spousal.settle_attribution`). At a death that was done then."""
        for member in unit.members:
            owners = () if member.is_deceased else (member, member.spouse)
            for owner in owners:
                if owner is not None and self.country in owner.profiles:
                    settle_attribution(owner, year)

    def settle(self, unit: FilingUnit, year: int, inputs: TaxInputs, *, paid_as_you_go: bool) -> YearEndSettlement:
        """Figure ``unit``'s return for ``year``, record it in the member's profile and return the line its payment
        unit pays: the balance after withholding and instalments. In a year that was not paid as it went, that is the
        year's tax less what was withheld from the withdrawal that pays it (a refund when more was)."""
        from ...people.payment_unit import BillLine

        (member,) = unit.members
        result = self.compute(unit, year, inputs)
        profile = ca_profile(member)
        profile.returns[year] = result
        federal = result.detail.federal.detail
        if federal is not None:
            law, carried = year_law(member, year), profile.carried_into(year)
            facts = t1_facts(member, year, result.detail.income, law, carried)
            profile.carryforwards[year + 1] = carry_forward(year, facts, federal, carried, law)
            claimed = replace(facts, gifts=federal.gifts_first_tier + federal.gifts_above)
            profile.settled_on = (year, claimed, inputs.household.get("terms", SINGLE))
            # The frame's gains are whole, as every country's are: line 12700 has the included part. Somebody who died is not
            # reported on their own: theirs are the heir's who settles the return.
            heir = member.settled_by if member.is_deceased else None
            holder = member if heir is None else heir
            holder.stat_capital_gains += facts.capital_gains * self._yearly_rate(member.model, year)
            attributed = spousal_income(member, result.detail.income)
            if attributed:
                profile.attributed[year] = attributed
        line = BillLine(result.balance_due, FlowKind.TAX, member, f"{year} Canadian income tax", sink=_CRA)
        return YearEndSettlement(self.currency, result.balance_due, [line], result=result)

    @staticmethod
    def _yearly_rate(model: Any, year: int) -> float:
        """What a CAD of a year's return is in the reporting currency, at the year's average rate (``frame_columns``)."""
        return model.fx.annual_average("CAD", model.reporting_currency, year) if model.multi_currency else 1.0

    def household_pass(
        self, units: "tuple[FilingUnit, ...]", year: int, inputs: "tuple[TaxInputs, ...]"
    ) -> "list[Any] | None":
        """A couple's interactions between their two returns (each unit is one spouse's): the transfer of unused
        age and pension amounts to a spouse, pension income splitting by the members' ``pension_split`` election for
        the year (``auto``: the split giving the lowest combined tax), and the spouse amount. Each return's answer is
        its :class:`~life_model.countries.ca.t1.CoupleTerms`, as ``{"terms": terms}``
        (:func:`~life_model.countries.ca.couple.settle_couple`), and None for somebody who had no spouse in the year. A
        couple is two people married to each other, or one who died in the year and their surviving spouse. When that
        one has married again, the couple is the new one
        (:func:`~life_model.countries.ca.couple.settle_after_remarriage`)."""
        members = [unit.members[0] for unit in units]
        couples, remarried = _couples(members)
        if not couples:
            return None
        law = year_law(members[0], year)

        def facts(i: int):
            who = members[i]
            return t1_facts(who, year, self.income(who, year, inputs[i]), law, ca_profile(who).carried_into(year))

        found: list[Any] = [None] * len(members)
        for couple in couples:
            elections = tuple(ca_profile(members[i]).election("pension_split", year, "auto") for i in couple)
            pair = (facts(couple[0]), facts(couple[1]))
            earlier = [remarried.get(i) for i in couple]
            if earlier == [None, None]:
                settled = settle_couple(pair, elections, law)
            else:
                died = [None if i is None else facts(i) for i in earlier]
                lasts, settled = settle_after_remarriage((died[0], died[1]), pair, elections, law)
                for i, last in zip(earlier, lasts, strict=True):
                    if i is not None:
                        found[i] = {"terms": last}
            for i, terms in zip(couple, settled.terms, strict=True):
                found[i] = {"terms": terms}
        return found

    def expected_unpaid(self, unit: FilingUnit, year: int, inputs: TaxInputs | None = None) -> float:
        """The year's tax on the income so far, less what was withheld and paid in instalments (never negative)."""
        result = self.compute(unit, year, inputs if inputs is not None else TaxInputs())
        return max(0.0, result.balance_due)

    def pays_during_year(self, unit: FilingUnit, year: int) -> bool:
        """Whether any member had income tax withheld or paid an instalment toward ``year``."""
        for member in unit.members:
            payments = ca_profile(member).payments.get(year)
            if payments is not None and (payments.withheld or payments.instalments):
                return True
        return False

    # ----------------------------------------------------------------------------------------------
    # Pay
    # ----------------------------------------------------------------------------------------------

    def withholds_from(self, job: Any) -> bool:
        """True: every employer in Canada withholds contributions, and income tax from a resident's pay. (Nothing is
        withheld from a business's profit, which is not asked about.)"""
        return not job.self_employed

    def _contributions(self, job: Any, wages: float, earlier: PaidEarlier) -> Contributions:
        """The employee's contributions on ``wages`` in CAD, after what the employer paid and withheld ``earlier``."""
        model, owner = job.model, job.owner
        law = year_law(owner, model.year).payroll
        months = pensionable_months(owner.birth_year, owner.birth_month, model.year, law)
        return contributions_on(wages, earlier, law, months=len(months), pensionable=model.month in months)

    def _contributed(self, job: Any, through: int) -> float:
        """The wages the employer of ``job`` withheld CPP on this year, through the month ``through``."""
        payments = ca_profile(job.owner).payments_for(job.model.year)
        return payments.employer_wages(job.employer_pay, CPP, range(1, through + 1))

    def _pensionable_before(self, job: Any) -> float:
        """What the employer of ``job`` paid in the earlier months of the year that CPP applies to, in CAD."""
        model, owner = job.model, job.owner
        law = year_law(owner, model.year).payroll
        months = pensionable_months(owner.birth_year, owner.birth_month, model.year, law)
        return sum(
            payment.payroll_wages * self._cad_rate(model, payment.job.currency)
            for payment in job.employer_pay.payments
            if payment.period < model.period and model.month - (model.period - payment.period) in months
        )

    def _before_month(self, job: Any, pay: Any, rate: float) -> PaidEarlier:
        """What the employer paid and withheld in the year before this month, in CAD."""
        wages = (pay.prior_payroll_wages - pay.employer_month_payroll_wages) * rate
        return PaidEarlier(
            wages, self._contributed(job, job.model.month - 1), pensionable_wages=self._pensionable_before(job)
        )

    def _earlier(self, job: Any, pay: Any, rate: float) -> PaidEarlier:
        """What the employer paid and withheld in the year before ``pay``, in CAD."""
        before, month = pay.prior_payroll_wages * rate, pay.employer_month_payroll_wages * rate
        pensionable = self._pensionable_before(job) + month  # read only in a month that is pensionable
        if pay.separate:
            contributed = self._contributed(job, job.model.month)
            return PaidEarlier(before, contributed, exemption_used=month > 0, pensionable_wages=pensionable)
        # The month's paycheque is figured again at a true-up, so what the month's earlier payments contributed on is figured
        # with it. What this paycheque withheld is not "earlier" for it.
        start = self._before_month(job, pay, rate)
        cpp_wages = start.cpp_wages
        if month:
            cpp_wages += self._contributions(job, month, start).cpp_wages
        return PaidEarlier(before, cpp_wages, month_wages=month, pensionable_wages=pensionable)

    def payroll(self, job: Any, pay: Any) -> list[PayrollItem]:
        """CPP, CPP2 and EI on one payment by a job in Canada, with the employer's share: the same for CPP and CPP2, a
        multiple for EI (:func:`~life_model.countries.ca.payroll.contributions_on`)."""
        rate = self._cad_rate(job.model, pay.currency)
        found = self._contributions(job, pay.payroll_wages * rate, self._earlier(job, pay, rate))
        multiple = year_law(job.owner, job.model.year).payroll.ei_employer_multiple

        def item(name: str, label: str, program: str, amount: float, wages: float, employer: float) -> PayrollItem:
            return PayrollItem(
                name,
                amount / rate,
                employer / rate,
                program=program,
                system=self.country,
                sink=_CRA,
                description=label,
                wages=wages / rate,
            )

        items = [
            item(CPP, "CPP contributions", CA_CPP.program, found.cpp, found.cpp_wages, found.cpp),
            item(CPP2, "CPP2 contributions", CA_CPP.program, found.cpp2, found.cpp2_wages, found.cpp2),
            item(EI, "EI premiums", _EI_PROGRAM, found.ei, found.ei_wages, found.ei * multiple),
        ]
        return [one for one in items if one.employee]

    def withholding(self, job: Any, pay: Any) -> WithheldTax:
        """The federal and Ontario income tax withheld from one payment to a Canadian resident by a Canadian employer
        (:func:`~life_model.countries.ca.payroll.paycheque_tax`). The formulas take all that the employer pays in the pay
        period (T4127, factor I), so the paycheque of a second job at the same employer has the tax that it adds to the
        month's. A second employer withholds without the personal amounts (:mod:`~life_model.countries.ca.td1`).

        Raises:
            CountryFeatureMissing: the employer is in another country (``cross_border``).
            UnknownRegionError: the owner lives in a province without a tax pack.
        """
        model, owner = job.model, job.owner
        if job.jurisdiction.country != self.country:
            raise missing("cross_border")
        require_pack(owner.residence.region)
        law = withholding_law(owner, job.employer_pay, year_law(owner, model.year))
        rate = self._cad_rate(model, pay.currency)
        months = len(pensionable_months(owner.birth_year, owner.birth_month, model.year, law.payroll))

        def tax(regular: float, bonus: float, earlier_bonuses: float, wages: float, earlier: PaidEarlier):
            return paycheque_tax(
                age=owner.age_in(model.year),
                regular=regular * rate,
                bonus=bonus * rate,
                earlier_bonuses=earlier_bonuses * rate,
                paid=self._contributions(job, wages * rate, earlier),
                earlier=earlier,
                law=law,
                beside=pay.separate,
                months=months,
            )

        month_regular, month_bonus = pay.employer_month_regular, pay.employer_month_supplemental
        month_wages = pay.employer_month_payroll_wages
        if pay.separate:
            # A payment beside the paycheque is taxed like a bonus on top of the month's pay.
            bonus = pay.regular + pay.supplemental
            federal, ontario = tax(
                month_regular, bonus, pay.prior_supplemental, pay.payroll_wages, self._earlier(job, pay, rate)
            )
        else:
            start, bonuses = self._before_month(job, pay, rate), pay.prior_supplemental - month_bonus
            federal, ontario = tax(
                month_regular + pay.regular,
                month_bonus + pay.supplemental,
                bonuses,
                month_wages + pay.payroll_wages,
                start,
            )
            if month_wages:
                before = tax(month_regular, month_bonus, bonuses, month_wages, start)
                federal, ontario = max(0.0, federal - before[0]), max(0.0, ontario - before[1])

        def item(name: str, label: str, amount: float) -> PayrollItem:
            return PayrollItem(name, amount / rate, system=self.country, sink=_CRA, description=label)

        return WithheldTax(
            item("federal_income_tax", "federal income tax", federal),
            item("provincial_income_tax", "Ontario income tax", ontario),
        )

    def covered_earnings(self, job: Any, wages: float, items: "tuple[PayrollItem, ...]" = (), *, kind: str = "wages"):
        """The pensionable earnings one payment by a job in Canada adds to the Canada Pension Plan record, in CAD: what is
        paid in a month the plan applies to (the record holds each year to its maximum)."""
        model, owner = job.model, job.owner
        law = year_law(owner, model.year).payroll
        if model.month not in pensionable_months(owner.birth_year, owner.birth_month, model.year, law):
            return []
        amount = wages * self._cad_rate(model, job.currency)
        return [CoveredEarnings(CA_CPP.program, amount)] if amount else []

    def _cad_rate(self, model: Any, currency: "str | None") -> float:
        """CAD for one unit of ``currency`` at this month's rate."""
        return 1.0 if currency in (None, self.currency) else model.fx.rate(currency, self.currency)

    def record_withholding(self, job: Any, items: "tuple[PayrollItem, ...]") -> None:
        """Record what was withheld for Canada from one payment toward the payee's return: income tax (an item
        without a program) and each contribution with its wages, in CAD at this month's rate. ``job`` is the payer: a
        job (its ``owner``), an account, a pension or a public pension claim (its ``person``)."""
        payee = getattr(job, "owner", None) or job.person
        model = payee.model
        currency = getattr(job, "currency", None) or self.currency

        def cad(amount: float) -> float:
            return amount if currency == self.currency else model.fx.convert(amount, currency, self.currency)

        payments = ca_profile(payee).payments_for(model.year)
        for item in items:
            if item.program is None:
                payments.withheld += cad(item.employee)
            else:
                payments.contributions[item.name] = payments.contributions.get(item.name, 0.0) + cad(item.employee)
                payments.contribution_wages[item.name] = payments.contribution_wages.get(item.name, 0.0) + cad(
                    item.wages
                )
                payments.by_employer.append(
                    Withheld(job.employer_pay, job, model.month, item.name, cad(item.employee), cad(item.wages))
                )

    def withholds_at_payment(self, payer: Any, person: Any, category: str) -> bool:
        """Canada withholds from a pension's payment (the payer's income tax withholding, or a non-resident's tax)
        and from Old Age Security (the recovery tax); not from the Canada Pension Plan."""
        return category != "public_pension" or getattr(payer, "program", None) == CA_OAS.program

    def payment_withholding(self, payer: Any, person: Any, amount: float, category: str) -> list[PayrollItem]:
        """What a Canadian payer withholds from a payment to ``person``: a pension plan withholds income tax from each
        monthly payment as if it were the person's only income, with the age and pension amounts they qualify for unless
        a larger payer has them (:mod:`~life_model.countries.ca.td1`,
        :func:`~life_model.countries.ca.payroll.pension_tax`), and the lump-sum rate from a lump sum. From the OAS
        pension the recovery tax is withheld, by an earlier year's return
        (:meth:`~life_model.countries.ca.pensions.OldAgeSecurity.recovery_withheld`).

        Raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` for a non-resident (the non-resident tax
        is the ``cross_border`` feature's)."""
        model = person.model
        if person.residence_at(model.year, model.month).country != self.country:
            raise missing("cross_border")
        rate = self._cad_rate(model, getattr(payer, "currency", None))
        if category == "public_pension":
            tax = CA_OAS.recovery_withheld(person, amount * rate)
            label = "OAS recovery tax"
            item = PayrollItem("oas_recovery_tax", tax / rate, system=self.country, sink=_CRA, description=label)
            return [item] if tax > 0 else []
        law = year_law(person, model.year)
        if category == "pension_lump_sum":
            return self._lump_sum_items(payer, person, amount, law, record=True)
        law = withholding_law(person, payer, law)
        federal, ontario = pension_tax(age=person.age_in(model.year), amount=amount * rate, law=law)
        return [
            PayrollItem("income_tax", amount / rate, system=self.country, sink=_CRA, description=label)
            for amount, label in ((federal, "federal income tax"), (ontario, "Ontario income tax"))
            if amount > 0
        ]

    def _lump_sum_items(self, payer: Any, person: Any, amount: float, law: CATaxYear, *, record: bool) -> list:
        """The tax withheld from a lump sum of ``amount`` (in the payer's currency): one item for the federal and the
        Ontario tax together. With ``record`` the rate is for the payer's lump sums of the year together, this one added
        to them (a pension's instalments of one lump sum); without, for this amount alone (a withdrawal the owner
        asks for)."""
        model = person.model
        rate = self._cad_rate(model, getattr(payer, "currency", None))
        paid = ca_profile(person).payments_for(model.year).lump_sums
        earlier = paid.get(payer.unique_id, 0.0) if record else 0.0
        tax = lump_sum_tax(amount * rate, law.payroll, earlier=earlier)
        if record:
            paid[payer.unique_id] = earlier + amount * rate
        return [
            PayrollItem(
                "income_tax", tax / rate, system=self.country, sink=_CRA, description="lump-sum withholding tax"
            )
        ]

    def withdrawal_withholding(self, account: Any, amount: float, *, required: bool = False) -> list[PayrollItem]:
        """What is withheld from a withdrawal from a Canadian registered account: the lump-sum rate for the amount from an
        RRSP, an FHSA and a RRIF, except from the RRIF's minimum; nothing from a TFSA. The minimum is what the fund pays by itself
        (``required``) and what a withdrawal that is asked for pays of what the year's minimum still lacks, so this is asked before
        the withdrawal: "No withholding is required on minimum amounts", and "income tax must be withheld at source on amounts in
        excess of the minimum using the lump-sum withholding tax rates" (CRA, "Frequently asked questions (RRSPs/RRIFs)").

        Raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` for a kind that is not filled in
        (:data:`~life_model.countries.ca.accounts.KIND_FEATURES`), and for a non-resident (``cross_border``)."""
        code = account.kind.code
        if code not in CA_TREATMENTS:
            raise missing(KIND_FEATURES[code])
        model, person = account.model, account.person
        if person.residence_at(model.year, model.month).country != self.country:
            raise missing("cross_border")
        if code == "tfsa" or required:
            return []
        above = amount - account.minimum.remaining()
        if above <= 0:
            return []
        return self._lump_sum_items(account, person, above, year_law(person, model.year), record=False)

    def payroll_checks(self, model: Any, year: int) -> list[PayrollCheck]:
        """Each employer's CPP, CPP2 and EI on a worker's pay for ``year``: exactly the rate on the wages up to the
        year's maximum."""
        if "CA" not in getattr(model, "countries", ()):
            return []
        checks = []
        for person in _connected(model):
            payments = ca_profile(person).payments.get(year)
            if payments is None or not payments.by_employer:
                continue
            law = year_law(person, year).payroll
            rows = (
                (CPP, "CPP", law.cpp_base_rate_pct + law.cpp_first_additional_rate_pct, law.cpp_ympe)
                + (law.cpp_basic_exemption,),
                (CPP2, "CPP2", law.cpp2_rate_pct, law.cpp2_yampe, law.cpp_ympe),
                (EI, "EI", law.ei_employee_rate_pct, law.ei_max_insurable_earnings, 0.0),
            )
            employers = {id(one.employer): one.employer for one in payments.by_employer}.values()
            for employer in employers:
                mine = [one for one in payments.by_employer if one.employer is employer]
                for name, label, rate, top, start in rows:
                    wages = sum(one.wages for one in mine if one.name == name)
                    amount = sum(one.amount for one in mine if one.name == name)
                    if wages or amount:
                        checks.append(
                            PayrollCheck(
                                self.country,
                                name,
                                label,
                                person.unique_id,
                                person.name,
                                wages,
                                amount,
                                rate,
                                top - start,
                            )
                        )
        return checks

    def pays_instalments(self, person: Any) -> bool:
        """Whether ``person`` lives in Canada and owed more than the threshold on either of the last two returns."""
        profile = getattr(person, "profiles", {}).get(self.country)
        year = person.model.year
        if profile is None or person.residence.country != self.country:
            return False
        returns = [profile.returns[before] for before in (year - 1, year - 2) if before in profile.returns]
        if not returns:
            return False
        threshold = year_law(person, year).payroll.instalment_threshold
        return any(_net_tax_owing(result) > threshold for result in returns)

    def instalments(self, unit: FilingUnit, year: int, month: int) -> list[Instalment]:
        """Each due date's quarter of what last year's return came to: net tax owing and CPP payable (the CRA's
        prior-year option). A year with no return before it (the run's first) has none, and nor has somebody who has
        died: "instalment payments due on or after the date of death do not have to be paid" (CRA, "Payment due dates -
        Required tax instalments for individuals"). A death comes at the start of its month, before the due date."""
        (member,) = unit.members
        if member.is_deceased:
            return []
        profile = ca_profile(member)
        last = profile.returns.get(year - 1)
        if last is None or not self.pays_instalments(member):
            return []
        amount = max(0.0, _net_tax_owing(last) + last.detail.payroll.other_taxes) / len(INSTALMENT_MONTHS)
        if amount <= 0:
            return []
        profile.payments_for(year).instalments += amount
        due = datetime.date(year, month, INSTALMENT_DAY)
        return [Instalment(year, due, amount, member, _CRA, f"{year} income tax instalment")]

    # ----------------------------------------------------------------------------------------------
    # Accounts and gains
    # ----------------------------------------------------------------------------------------------

    def treatment(self, kind: Any, person: Any, year: int) -> AccountTreatment | None:
        """How Canada taxes an account of ``kind`` (:data:`~life_model.countries.ca.accounts.CA_TREATMENTS`).

        Raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` for a kind that is not filled in
        (:data:`~life_model.countries.ca.accounts.KIND_FEATURES`; ``cross_border`` for another country's kind)."""
        if kind.country != self.country:
            raise missing("cross_border")
        if kind.code not in CA_TREATMENTS:
            raise missing(KIND_FEATURES[kind.code])
        return CA_TREATMENTS[kind.code]

    #: Canada keeps its own basis of non-registered holdings: the ACB pools (``person.profile("CA").acb_pools``).
    keeps_basis = True

    def record_basis(self, change: Any) -> None:
        """Route ``change`` (a purchase, sale, gift or step-up of a taxable account, by value) to the owner's ACB
        pools. Asked only for an owner Canada is connected to that year."""
        ca_profile(change.account.person).acb_pools.record(change)

    def prospective_gain(self, account: Any, amount: float) -> float:
        """The gain on a sale of ``amount`` from ``account`` now over its share of the owner's ACB pool, in CAD (a superficial
        loss is not foreseen)."""
        return ca_profile(account.person).acb_pools.prospective_gain(account, amount)

    def capital_gain(self, disposition: Any, person: Any):
        """The gain on ``disposition`` (a deemed disposition at departure or death) over the person's ACB pool."""
        return ca_profile(person).acb_pools.gain(disposition, person)

    # ----------------------------------------------------------------------------------------------
    # Benefits paid through the return
    # ----------------------------------------------------------------------------------------------

    def household_benefits(self, units: "tuple[FilingUnit, ...]", year: int, household: Any) -> list[ScheduledPayment]:
        """The benefits a family's returns for ``year`` determine (on adjusted family net income: every member's
        return, ``units``), paid over the benefit year that follows
        (:func:`~life_model.countries.ca.calendar.benefit_year_months`): the Canada Child Benefit with Ontario's, the GST/HST
        credit and the Ontario Trillium Benefit (:mod:`~life_model.countries.ca.benefits`). ``household`` is the payment unit
        (its ``members``). A family that changes before a payment has the rest figured again.
        A family that would get the income-tested OAS benefits, which are not paid, is warned
        (:func:`~life_model.countries.ca.supplements.warn_missed`).

        Raises:
            MissingCostLevelsError: a child has no cost entered (:func:`~life_model.countries.ca.children.require_costs`).
        """
        filers = [unit.members[0] for unit in units]
        warn_missed([who for who in filers if not who.is_deceased], year, year_law(filers[0], year).pensions)
        members = tuple(household.members)
        require_costs(members, year)
        paid = housing_paid(members, year)
        for member in members:
            ca_profile(member).housing[year] = paid
        return [
            *self.ccb(units, year, household),
            *self.gst_credit(units, year, household),
            *self.trillium(units, year, household),
        ]

    def benefit_recipient(self, payment: ScheduledPayment, recipient: Any, when: tuple[int, int]) -> Any:
        """A Canadian benefit is paid for a month only to someone resident in Canada at its start (ITA s.122.6,
        s.122.61(1), s.122.5): nobody once the recipient has left. In the month a recipient dies their surviving spouse is
        paid, and without one the estate was, at the death (:func:`~life_model.countries.ca.benefits.pay_the_estate`). The
        later months are figured again then (:func:`~life_model.countries.ca.benefits.after_death`)."""
        if recipient.is_deceased:
            recipient = recipient.spouse
            if recipient is None or recipient.is_deceased:
                return None
        if recipient.residence_at(*when).country != self.country:
            return None
        return recipient

    def ccb(self, units: "tuple[FilingUnit, ...]", year: int, household: Any) -> list[ScheduledPayment]:
        """The Canada Child Benefit and the Ontario Child Benefit the family's returns for ``year`` determine, monthly over
        the benefit year (:func:`~life_model.countries.ca.benefits.ccb_payments`)."""
        return ccb_payments(family_of(household.living_members[0]), year)

    def gst_credit(self, units: "tuple[FilingUnit, ...]", year: int, household: Any) -> list[ScheduledPayment]:
        """The GST/HST credit the family's returns for ``year`` determine, quarterly over the benefit year
        (:func:`~life_model.countries.ca.benefits.gst_payments`)."""
        return gst_payments(family_of(household.living_members[0]), year)

    def trillium(self, units: "tuple[FilingUnit, ...]", year: int, household: Any) -> list[ScheduledPayment]:
        """The Ontario Trillium Benefit the family's returns for ``year`` determine, monthly over the benefit year
        (:func:`~life_model.countries.ca.benefits.trillium_payments`)."""
        return trillium_payments(family_of(household.living_members[0]), year)

    # ----------------------------------------------------------------------------------------------
    # Homes, deaths and moves
    # ----------------------------------------------------------------------------------------------

    #: The land transfer tax and the closing costs are part of a home's cost (Guide T4037, "Adjusted cost base").
    home_costs_in_basis = True

    def housing_items(self, home: Any, person: Any, year: int):
        """No mortgage-interest deduction, and the principal residence exemption on ``person``'s part of a sale, before any
        selling costs (:func:`~life_model.countries.ca.property.exempt_gain`)."""
        if home is None:  # asked for the year's interest on every home
            return HousingItems()
        gain = (home.home_value - home.cost_basis - home.total_improvements) * home.share_of(person)
        exempt = exempt_gain(home, person, gain, year)
        return HousingItems(sale_exclusion=exempt * self._cad_rate(home.model, home.currency))

    def home_sale_shares(self, home: Any, gain: float, year: int) -> list[HomeSaleShare]:
        """The ``gain`` on the returns of the home's owners, half each for a couple's joint home, each less the principal
        residence exemption on their part.

        Raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` for an owner Canada is not connected to
        (feature ``cross_border``)."""
        shares = []
        for owner in (home.person, home.person.spouse):
            part = 0.0 if owner is None else home.share_of(owner)
            if part <= 0:
                continue
            if self.country not in owner.profiles:
                raise missing("cross_border")
            shares.append(HomeSaleShare(owner, gain * part, exempt_gain(home, owner, gain * part, year)))
        return shares

    def on_death(self, person: Any, month: tuple[int, int]) -> None:
        """Pay the estate the month's benefits when there is no spouse to have them
        (:func:`~life_model.countries.ca.benefits.pay_the_estate`), value what
        passes by the will, before anything passes (for the Estate Administration Tax), repay the benefits paid ahead
        (:func:`~life_model.countries.ca.benefits.repay_what_was_ahead`), settle the
        years of the principal residence exemption for all the homes at once and who reports the year's withdrawals from
        spousal plans (:func:`~life_model.countries.ca.spousal.settle_at_death`), and note the RRIFs a spouse takes over
        and the homes the two had.
        The deemed sales are :meth:`basis_at_death`'s and :meth:`inherit_deferred`'s, which are asked only for what somebody inherits: when
        nobody does, the holdings and homes are deemed sold here, and :meth:`end_deferred` ends the plans. The first-home
        plans and a TFSA's excess pass to a spouse (:func:`~life_model.countries.ca.estate.pass_first_home_plans`,
        :func:`~life_model.countries.ca.estate.pass_tfsa_excess`), the CPP survivor's pension starts and the death
        benefit is paid (:func:`~life_model.countries.ca.pensions.settle_cpp_at_death`), and the family's benefits are
        figured again for who is left."""
        pay_the_estate(person)
        ca_profile(person).probate_value = probate_value(person)
        repay_what_was_ahead(person)
        designate_homes(person)
        settle_at_death(person, month[0])
        pass_funds(person)
        pass_first_home_plans(person)
        pass_tfsa_excess(person)
        settle_cpp_at_death(person)
        heir = heir_of(person)
        leave_children(person)
        keep_homes(person)
        after_death(person, heir)
        if heir is None:
            leave_holdings(person)

    def basis_at_death(self, asset: Any, *, share: float = 1.0) -> float | None:
        """The deemed sale at death of a holding or a home (:mod:`life_model.countries.ca.estate`): its gain is on the
        final return and the basis moves to the value, or a spouse resident in Canada takes over the cost (None)."""
        if hasattr(asset, "home_value"):
            owners = (asset.person, asset.person.spouse)
            decedent = next(who for who in owners if who is not None and who.is_deceased)
            return pass_home(decedent, asset, share)
        if not asset.person.is_deceased or not hasattr(asset, "step_up_basis_at_death"):
            return None  # the surviving owner's joint account, or an account with no gain to tax
        return pass_holding(asset.person, asset)

    def inherit_deferred(self, decedent: Any, beneficiary: Any, accounts: list) -> None:
        """The registered accounts passing to someone who is not the spouse end
        (:func:`~life_model.countries.ca.estate.pay_out_plans`)."""
        pay_out_plans(decedent, beneficiary, accounts)

    def end_deferred(self, decedent: Any, accounts: list) -> None:
        """The registered accounts nobody inherits end: an RRSP's or a RRIF's value is income of the last return, an FHSA's
        of the estate
        (:func:`~life_model.countries.ca.estate.leave_plans`)."""
        leave_plans(decedent, accounts)

    def estate_tax(self, estate: Any) -> None:
        """None: Canada levies no estate or inheritance tax (a death's tax is on the final return,
        :meth:`on_death`)."""

    def on_emigrate(self, person: Any, month: tuple[int, int]) -> None:
        """Raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` until the ``cross_border`` feature
        is filled in."""
        raise missing("cross_border")

    def on_immigrate(self, person: Any, month: tuple[int, int]) -> None:
        """Raises :class:`~life_model.countries.ca.features.CountryFeatureMissing` until the ``cross_border`` feature
        is filled in."""
        raise missing("cross_border")


def _couples(members: "list[Any]") -> "tuple[list[tuple[int, int]], dict[int, int]]":
    """The couples among ``members``, by index: those married to each other, then somebody who died and their survivor
    (the last to die when a survivor lost two). And for a survivor who is in a later marriage, the index of the spouse
    who died before it."""

    def spouse_of(i: int) -> "int | None":
        return next((j for j, other in enumerate(members) if members[i].spouse is other), None)

    couples = [(i, j) for i in range(len(members)) if (j := spouse_of(i)) is not None and i < j and spouse_of(j) == i]
    taken = {i for couple in couples for i in couple}
    remarried: dict[int, int] = {}
    dead = [i for i, who in enumerate(members) if who.is_deceased and i not in taken]
    for i in sorted(dead, key=lambda i: members[i].death_period, reverse=True):
        survivor = spouse_of(i)
        if survivor is None or i in taken:
            continue
        if survivor in taken:
            remarried.setdefault(survivor, i)
        else:
            couples.append((min(i, survivor), max(i, survivor)))
            taken |= {i, survivor}
    return couples, remarried


def _net_tax_owing(result: TaxResult) -> float:
    """Net tax owing on a return: the federal and provincial tax less the tax withheld."""
    return result.detail.federal.total + result.detail.provincial.total - result.withheld


def _connected(model: Any) -> Iterable[Any]:
    """The people in ``model`` that Canada is connected to."""
    from ...people.person import Person

    for agent in model.agents:
        if isinstance(agent, Person) and "CA" in agent.profiles:
            yield agent


#: Canada's tax system.
CA_TAX_SYSTEM = CATaxSystem()
