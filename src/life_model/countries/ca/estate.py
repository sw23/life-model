# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A death in Canada (feature ``death``).

Canada has no estate tax. The person is taken to have sold what they owned at its value just before the death, and
their final return, which the spouse or heir settles with the year's, taxes the gain:

* **To a spouse resident in Canada** nothing is taxed yet: holdings and homes pass at their cost
  (:func:`pass_holding`), and an RRSP, a RRIF or a TFSA simply becomes the spouse's. An excess in the TFSA is the
  spouse's contribution from the next month (:func:`pass_tfsa_excess`); one in an RRSP ends.
* **To anyone else** the gain on each holding is the decedent's (:func:`pass_holding`, :func:`pass_home`, after the
  principal residence exemption), the heir's cost is the value, and the value of an RRSP or a RRIF is the decedent's
  income (:func:`pay_out_plans`); the heir receives it whole, and pays the tax with the final return. A TFSA is paid
  out untaxed.
* **To nobody** (no one in the model inherits) the same is taxed: the holdings and homes at the death
  (:func:`leave_holdings`), and the plans once the accounts named for somebody have passed (:func:`leave_plans`). The
  return is figured at once and the estate pays it.

Homes that are taxed together share the years of the principal residence exemption the way that taxes least
(:func:`designate_homes`).

**A First Home Savings Account is never the decedent's income.** Whoever receives it is taxed, which no other plan does:

* A spouse resident in Canada who could open an FHSA of their own is taken to be the successor holder: the account is
  theirs, untaxed, and outside their own room (:func:`pass_fhsas`). It closes when their own participation ends, which
  starts now unless they had an account. Another spouse is taken to move it to an RRSP (or a RRIF past the age for
  one), untaxed and without room. An excess the decedent left does not go free: it counts as the successor's own
  contribution from the next month, and is income and an RRSP contribution of the other spouse.
* Anyone else has the whole amount as income of the year (line 12906), with the lump-sum tax withheld from it
  (:func:`pay_out_plans`).
* Nobody: it is the estate's income (:func:`leave_plans`), taxed as a graduated rate estate is, at a person's federal
  and Ontario rates with no personal credits (:func:`estate_income_tax`).

A **Home Buyers' Plan** balance goes on with a spouse resident in Canada, or is the decedent's income
(:mod:`~life_model.countries.ca.hbp`).

On the final return net capital losses reduce any income, gifts are limited to the whole net income (the rest is
claimed on the year before's: :func:`~life_model.countries.ca.gifts.saved_the_year_before`), and there is no minimum tax
(``T1Facts.final``). A loss is not carried back to an earlier year.

:func:`estate_administration_tax` is Ontario's tax on the value of the estate that passes by the will
(:func:`probate_value`): not an account with a designated beneficiary, a joint account, or a home owned with the
spouse. Every estate is taken to go through probate. The heir pays the tax, or the estate when nobody inherits.
"""

import math
from typing import Any

from ...account.rules import kind_for, room_state
from ...ledger import FlowKind
from ...tax.brackets import apply_brackets
from ...tax.income import IncomeType
from .accounts import TFSARoom, convert, room_in, rrsp_eligible, taken_over
from .config import CADeathYear, CATaxYear
from .facts import CONTRIBUTORS_SHARE, year_law
from .features import missing
from .fhsa import FHSARoom, PassedExcess, fhsa_accounts, fhsa_state, opening_refusal
from .on428 import surtax
from .payroll import lump_sum_tax
from .profile import ca_profile
from .property import designate_at_death, pass_on_designations, share_at_death
from .t1 import pct, rows

__all__ = [
    "designate_homes",
    "estate_administration_tax",
    "estate_income_tax",
    "heir_of",
    "leave_holdings",
    "leave_plans",
    "pass_fhsas",
    "pass_first_home_plans",
    "pass_funds",
    "pass_holding",
    "pass_home",
    "pass_tfsa_excess",
    "pay_out_plans",
    "probate_value",
]

CA = "CA"
#: Who the tax withheld from a payment is paid to.
CRA = "CA: Canada Revenue Agency"
_FUND = "rrif"
_RRSPS = ("rrsp", "spousal_rrsp")
#: The source of a RRIF's value at the holder's death: other income, where a payment is pension income.
_FUND_AT_DEATH = "rrif_death"


def heir_of(person: Any, account: Any = None) -> Any:
    """Who ``account`` (or, without one, the rest of the estate) passes to at ``person``'s death: a living designated
    beneficiary, else the spouse, else the household's beneficiary; None for nobody."""
    named = None if account is None else person._designated_beneficiary(account)
    if named is not None and named is not person and not named.is_deceased:
        return named
    spouse = person.spouse
    if spouse is not None and not spouse.is_deceased:
        return spouse
    return person._find_beneficiary()


def _resident(person: Any) -> bool:
    model = person.model
    return person.residence_at(model.year, model.month).country == CA


def _rolls_over(person: Any, heir: Any) -> bool:
    """Whether what passes from ``person`` to ``heir`` is taxed only when the heir sells it: a spouse resident in Canada."""
    return heir is not None and heir is person.spouse and _resident(heir)


def pass_holding(person: Any, account: Any) -> float | None:
    """Pass a brokerage account or a bond fund of ``person``, who died, to its heir (or the estate) for tax: the gain is booked
    and the heir's cost is the value, or a spouse takes over the cost. Returns how far the engine's own basis moves to the value
    (all the way or None: not at all)."""
    joint = getattr(account, "joint_owner", None)
    heir = joint if joint is not None else heir_of(person, account)
    rolls = _rolls_over(person, heir)
    model = account.model
    month = (model.year, model.month)
    if hasattr(account, "lots"):
        ca_profile(person).acb_pools.pass_on(
            account, heir if heir is not None and _resident(heir) else None, month, sold=not rolls
        )
    elif not rolls:
        gain = account.balance - account.cost_basis
        if gain:
            person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, gain, source="deemed_sale", origin=account)
    return None if rolls else 1.0


def designate_homes(person: Any) -> None:
    """Settle which years each home of ``person``, who died, was their principal residence, before :func:`pass_home` is asked
    about any. A spouse who takes the homes over at their cost uses no years, and keeps those of the couple's earlier sales."""
    heir, spouse = heir_of(person), person.spouse
    if _rolls_over(person, heir):
        pass_on_designations(person, heir)
        return
    homes = [*person.homes, *(spouse.homes if spouse is not None and not spouse.is_deceased else ())]
    designate_at_death(person, [home for home in homes if home.share_of(person) > 0])


def pass_home(person: Any, home: Any, share: float) -> float | None:
    """Pass ``person``'s ``share`` of ``home`` to the heir: at its cost to a spouse, else with the gain the principal
    residence exemption leaves on the final return (:func:`designate_homes`), and the heir's cost at the value."""
    if _rolls_over(person, heir_of(person)):
        return None
    gain = (home.home_value - home.cost_basis - home.total_improvements) * share
    taxable = max(0.0, gain) * (1 - share_at_death(home, person))
    if taxable > 0:
        person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, taxable, source="deemed_sale", origin=home)
    return share


def leave_holdings(person: Any) -> None:
    """Book the gains on what ``person`` leaves to nobody: each holding without a living designated beneficiary, and their
    homes."""
    for account in person._owned_financial_agents():
        if hasattr(account, "step_up_basis_at_death") and heir_of(person, account) is None:
            pass_holding(person, account)
    for home in person.homes:
        pass_home(person, home, home.share_of(person))


def pass_funds(person: Any) -> None:
    """Pass on the RRSPs and RRIFs of ``person``, who died, that go on as their spouse's. An RRSP goes to a spouse past the age
    for one as a RRIF (Interpretation Bulletin IT-500R, paragraph 27, on s.60(l) of the Income Tax Act, and Information
    Circular IC72-22, paragraph 11, on s.146(2)(b.4)), a new one: its minimum starts the next year, on their age. A
    RRIF goes on as it is. What they pay from now on is eligible pension
    income at any age, not what the spouse already has to report of them as the contributor to a spousal plan; the minimum
    stays on ``person``'s age (:func:`~life_model.countries.ca.accounts.taken_over`)."""
    spouse = person.spouse
    if spouse is None or spouse.is_deceased:
        return
    held = [
        one for one in person.model.registries.registered_accounts.get_items(person) if heir_of(person, one) is spouse
    ]
    funds = [one for one in held if one.kind.code == _FUND]
    if not rrsp_eligible(spouse, person.model.year):
        for plan in [one for one in held if one.kind.code in _RRSPS]:
            convert(plan, _FUND)
    for fund in funds:
        fund.kind = taken_over(fund.kind, person, spouse)
        for entry in spouse.income.entries:
            if entry.origin is fund:
                entry.attributes = {**(entry.attributes or {}), CONTRIBUTORS_SHARE: True}
    ca_profile(spouse).funds_taken_over.extend(funds)


def pass_tfsa_excess(person: Any) -> None:
    """Leave the excess in the TFSAs of ``person``, who died, to the spouse who becomes their holder: the part that is more
    than the TFSAs that end are worth."""
    spouse = person.spouse
    state = room_in(person, "tfsa", person.model.year)
    if state is None or spouse is None or spouse.is_deceased:
        return
    held = [one for one in person.model.registries.registered_accounts.get_items(person) if one.kind.code == "tfsa"]
    ends = [one for one in held if heir_of(person, one) is not spouse]
    if len(ends) < len(held):
        excess = TFSARoom().excess(state, person, person.model.year)
        _pass_excess(spouse, held[0].kind, excess - sum(one.balance for one in ends))


def pass_first_home_plans(person: Any) -> None:
    """Pass what ``person``, who died, has under the first-home plans to a spouse resident in Canada: the balance of a Home
    Buyers' Plan, and the FHSAs (:func:`pass_fhsas`)."""
    spouse = person.spouse
    if spouse is None or spouse.is_deceased or not _resident(spouse):
        return
    ca_profile(person).hbp.pass_to(ca_profile(spouse).hbp)
    pass_fhsas(person, spouse, [one for one in fhsa_accounts(person) if heir_of(person, one) is spouse])


def pass_fhsas(person: Any, spouse: Any, accounts: list) -> None:
    """Make ``accounts``, ``person``'s FHSAs that ``spouse`` inherits, the spouse's as a successor holder, or RRSPs when the
    spouse could not open an FHSA (see the module docstring). The engine moves them afterwards."""
    year, month = person.model.year, person.model.month
    if not accounts:
        return
    state = fhsa_state(person, year)
    excess = 0.0 if state is None else FHSARoom().excess(state, person, year)
    if opening_refusal(spouse, year, month) is None:
        ends = sum(one.balance for one in fhsa_accounts(person) if one not in accounts)
        _pass_excess(spouse, accounts[0].kind, excess - ends)
        return
    excess = min(excess, sum(account.balance for account in accounts))
    for account in accounts:
        convert(account, "rrsp" if rrsp_eligible(spouse, year) else "rrif")
    if excess:
        _book_fhsa(spouse, accounts[0], excess)
        rrsp = kind_for(CA, "rrsp")
        rrsp.rules.room.record_contribution(room_state(spouse, rrsp, year), excess)  # type: ignore[union-attr]


def _pass_excess(spouse: Any, kind: Any, amount: float) -> None:
    """Make ``amount`` above a decedent's room under ``kind`` their ``spouse``'s contribution from the start of the next month
    (in an FHSA it is not deductible). The spouse's room is opened when they have none."""
    model = spouse.model
    state = room_state(spouse, kind, model.year)
    if amount > 0:
        state.passed = PassedExcess((model.year, model.month), amount)  # type: ignore[attr-defined]


def _book_fhsa(receiver: Any, account: Any, amount: float) -> None:
    """Book ``amount`` of a decedent's FHSA as income of who receives it (line 12906)."""
    receiver.income.add(
        IncomeType.PRETAX_DISTRIBUTION,
        amount,
        source="fhsa_death",
        origin=account,
        attributes={"payment": "lump_sum"},
    )


def _end_plan(person: Any, account: Any, amount: float, basis: float) -> None:
    """Book the ``amount`` in ``person``'s registered ``account`` at their death, ``basis`` of it contributions: income (an RRSP's
    on line 12900, a RRIF's on line 13000, which is not pension income), unless it is a TFSA's or an FHSA's. It is a withdrawal
    to a system that taxes the kind by a treatment of its own (``RegisteredAccount.distributions``)."""
    from ...account.registered import Distribution

    if amount <= 0:
        return
    code = account.kind.code
    source = _FUND_AT_DEATH if code == _FUND else code
    account.distributions.append(
        Distribution(account.model.month, amount, min(basis, amount), False, account.kind, source)
    )
    if code not in ("tfsa", "fhsa"):
        person.income.add(
            IncomeType.PRETAX_DISTRIBUTION,
            amount,
            source=source,
            origin=account,
            attributes={"payment": "lump_sum"},
        )


def leave_plans(person: Any, accounts: list) -> None:
    """End ``person``'s registered ``accounts`` that nobody inherits, for tax: an FHSA is the estate's income, any other plan
    the decedent's. The money stays with the estate."""
    for account in accounts:
        if account.kind.code == "fhsa":
            ca_profile(person).estate_income += account.balance
        _end_plan(person, account, account.balance, account.contribution_basis)


def estate_income_tax(income: float, law: CATaxYear) -> float:
    """The tax on the ``income`` of a graduated rate estate (T3 return and Form T3ON): the federal and Ontario brackets,
    and Ontario's surtax. An estate has no personal credits."""
    assert law.federal is not None and law.ontario is not None
    ontario = apply_brackets(income, rows(law.ontario.brackets))
    return apply_brackets(income, rows(law.federal.brackets)) + ontario + surtax(ontario, law.ontario)


def pay_out_plans(person: Any, heir: Any, accounts: list) -> None:
    """End ``person``'s registered ``accounts`` that pass to an ``heir`` who is not the spouse: the value is the heir's cash,
    and that of an RRSP or a RRIF is income on the final return, with nothing withheld. An FHSA's is the heir's income, less the
    tax withheld from a lump sum."""
    for account in accounts:
        basis = account.contribution_basis
        amount = account.withdraw(account.balance)
        _end_plan(person, account, amount, basis)
        if amount > 0:
            cause = f"estate of {person.name}"
            if account.kind.code == "fhsa":
                amount -= _tax_heir(heir, account, amount)
            heir.receive_cash(amount, kind=FlowKind.INHERITANCE, from_account=account, cause=cause)
        account.model.registries.accounts_by_kind.unregister(account)
        account.model.registries.registered_accounts.unregister(person, account)
        account.model.registries.ended_registered_accounts.register(person, account)
        account.remove()


def _tax_heir(heir: Any, account: Any, amount: float) -> float:
    """Book ``amount`` from a decedent's FHSA as ``heir``'s income and pay the tax withheld from it, which is returned."""
    if not _resident(heir):
        raise missing("cross_border")
    _book_fhsa(heir, account, amount)
    year = account.model.year
    tax = lump_sum_tax(amount, year_law(heir, year).payroll)
    account.model.ledger.post_transfer(
        tax, account, None, FlowKind.TAX, sink=CRA, cause="lump-sum withholding tax", agent=heir
    )
    ca_profile(heir).payments_for(year).withheld += tax
    return tax


def probate_value(person: Any) -> float:
    """The value of what passes by ``person``'s will in Canada, in CAD, before anything has passed: the accounts without a
    living designated beneficiary, and the homes that are not the spouse's too, less the mortgage and what is owed on the lines
    of credit secured by each. A home that is worth less than that reduces the rest (Ontario Ministry of Finance, Guide to the
    Estate Information Return, 9955E, "Encumbrances" and "Net Value")."""
    fx = person.model.fx
    spouse = person.spouse if person.spouse is not None and not person.spouse.is_deceased else None
    total = 0.0
    for account in person._owned_financial_agents():
        named = person._designated_beneficiary(account)
        if named is not None and named is not person and not named.is_deceased:
            continue
        if account.jurisdiction.country == CA:
            total += fx.convert(account.balance, account.currency, "CAD")
    for home in person.homes:
        if home.jurisdiction.country == CA and not (home.joint and spouse is not None):
            secured = [line for line in person.home_equity_lines if line.home is home]
            for debt in (home.mortgage, *secured):
                if debt is not None:
                    total -= fx.convert(debt.principal, debt.currency, "CAD")
            total += fx.convert(home.home_value, home.currency, "CAD")
    return total


def estate_administration_tax(value: float, law: CADeathYear) -> float:
    """Ontario's tax on an estate of ``value``: a percent of the part above the exempt value, each step of the value begun
    counting in full."""
    step = law.estate_administration_tax_step
    taxed = math.ceil(max(0.0, value - law.estate_administration_tax_exempt) / step) * step
    return taxed * pct(law.estate_administration_tax_pct)
