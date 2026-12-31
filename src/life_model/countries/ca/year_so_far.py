# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a run needs of the months before it, from a household saved during another run or described part-way through a year:

* the year so far of a person's return (``people[].year_to_date.canada``): what was withheld and paid, the capital gains, what
  counts in the RRSP and FHSA deductions and in the Home Buyers' Plan;
* the benefits still to come and the small ones paid at once (the household's ``canada.benefits`` and ``canada.paid_at_once``),
  which take the place of those the household's earlier returns determine, and what those returns carry forward
  (``canada.carryovers``);
* what the last two returns owed (``canada.earlier_returns``), for instalments and the OAS recovery tax withheld;
* the trades of the last month outside registered plans, for the superficial-loss rule, and a spouse's contributions to a
  spousal RRSP (``accounts[].canada``).

:func:`year_to_date`, :func:`benefits_to_come`, :func:`carryovers` and :func:`owed` write them, and :func:`resume` gives them to
the people of a new model, once all of them are built and married.
"""

from dataclasses import MISSING, dataclass, fields
from typing import Any

from ...account.rules import contributed_to_room, kind_for, room_state
from ...debt.lien import same_amounts
from ...tax.income import IncomeType
from ...tax_system import ScheduledPayment, TaxResult
from ...work.employer_pay import EmployerPay, EmployerPayment
from .benefits import HousingPaid, housing_paid
from .children import resume_children_left
from .facts import Carryforwards, year_law
from .first_home import HALF_CENT
from .payroll import CPP, CPP2, EI, pensionable_months
from .pensions import CA_CPP
from .profile import CAPayments, CAProfile, Withheld, ca_profile
from .returns import NO_PART, CAIncome, CAReturn, TaxPart
from .spousal import contributed_by, unreported
from .t1 import T1Return

__all__ = [
    "benefits_to_come",
    "carryovers",
    "owed",
    "recent_contributions",
    "recent_trades",
    "resume",
    "spouse_contributions",
    "year_to_date",
]

CA, CAD = "CA", "CAD"
#: In the model's state for Canada: the household listed its benefits.
_LISTED = "benefits_listed"
_CONTRIBUTIONS = {"cpp": CPP, "cpp2": CPP2, "ei": EI}


# --------------------------------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------------------------------


def year_to_date(extract: Any) -> dict[str, Any]:
    """The ``canada`` block of the person's ``year_to_date``."""
    person = extract.person
    profile, year = person.profiles.get(CA), person.model.year
    if profile is None:
        return {}
    payments = profile.payments.get(year)
    found: dict[str, Any] = {} if payments is None else _paid(extract, payments)
    found["capital_gains"] = [
        # (A sale made between two months, in Python code, is before the month the household starts in.)
        {"month": min(month, person.model.month - 1), "amount": amount, "country": None if country == CA else country}
        for month, amount, country in profile.acb_pools.gains.get((person.unique_id, year), ())
    ]
    housing = housing_paid((person,), year)
    found |= _plans(profile, year)
    if person.is_deceased:
        found["child_care_paid"] = {child.name: paid for child, paid in profile.care_paid}
        found["children_left"] = [child.name for child in profile.children_left]
    said = {name: value for name, value in found.items() if value or name == "fhsa_contributed"}
    follows = _housing_of(person)
    for name, paid, as_now in (
        ("rent_paid", housing.rent, follows.rent),
        ("property_tax_paid", housing.property_tax, follows.property_tax),
    ):
        if abs(paid - as_now) > HALF_CENT:
            said[name] = paid
    earned = CA_CPP.record_for(person).entry(year)
    if abs((0.0 if earned is None else earned.amount) - _pensionable_so_far(person)) > HALF_CENT:
        said["pensionable_earnings"] = 0.0 if earned is None else earned.amount
    return {"canada": said} if said else {}


def _housing_of(person: Any) -> HousingPaid:
    """The rent and the property tax of the months of the year before this one, in CAD, for the rentals and the homes the person
    has now."""
    model = person.model
    months = range(model.first_month_of_year, model.month)
    rent = sum(
        one.monthly_rent * sum(_rate(model, one.currency, month) for month in months) for one in person.apartments
    )
    share = 1 / len(months) if months else 0.0
    taxed = sum(
        home.property_tax_paid_this_year * share * sum(_rate(model, home.currency, month) for month in months)
        for home in person.homes
    )
    return HousingPaid(rent, taxed)


def _pensionable_so_far(person: Any) -> float:
    """What the person's pay and profit of the year so far add to their CPP record: that of the months the plan applies to,
    up to the year's highest maximum."""
    model, record = person.model, CA_CPP.record_for(person)
    law = year_law(person, model.year).payroll
    months = pensionable_months(person.birth_year, person.birth_month, model.year, law)
    earned = 0.0
    for entry in person.income.entries:
        amount = entry.fica_wages if entry.income_type is not IncomeType.SELF_EMPLOYMENT else entry.amount
        if amount and entry.month in months and entry.source_country in (None, CA):
            earned += amount * _rate(model, entry.currency or CAD, entry.month)
    return max(0.0, earned if record.cap is None else min(earned, record.cap(model.year)))


def _paid(extract: Any, payments: CAPayments) -> dict[str, Any]:
    """What was withheld from the person's pay and paid in instalments."""
    model = extract.person.model
    employers: dict[int, list[Withheld]] = {}
    for one in payments.by_employer:
        employers.setdefault(id(one.employer), []).append(one)
    pay = []
    for by_month, withheld in zip(payments.wages(model, model.year), employers.values(), strict=True):
        company = withheld[0].job.company
        slip: dict[str, Any] = {"employer": company}
        if not same_amounts(by_month, _wages_of_jobs(extract.person, company)):
            slip["wages"] = by_month
        for name, item in _CONTRIBUTIONS.items():
            amount, wages = (
                sum(getattr(one, of) for one in withheld if one.name == item) for of in ("amount", "wages")
            )
            slip[name] = amount or None
            if abs(wages - amount / _contribution_rate(extract.person, name)) > HALF_CENT:
                slip[f"{name}_wages"] = wages
        pay.append(slip)
    ids = {one.unique_id: extract.item_id(one) for one in extract.person.pensions}
    lump_sums = {ids[payer]: amount for payer, amount in payments.lump_sums.items() if ids.get(payer) is not None}
    return {
        "income_tax_withheld": payments.withheld,
        "instalments": payments.instalments,
        "pay": pay,
        "lump_sums": lump_sums,
    }


def _wages_of_jobs(person: Any, company: str) -> dict[int, float]:
    """The payroll wages of the year so far of the jobs that the person has at ``company``, by month in CAD, as their income
    has them."""
    jobs = [job for job in person.jobs if job.company == company and not job.self_employed and not job.retired]
    found: dict[int, float] = {}
    for entry in person.income.entries:
        if entry.fica_wages and any(entry.origin is job for job in jobs):
            wages = entry.fica_wages * _rate(person.model, entry.origin.currency, entry.month)
            found[entry.month] = found.get(entry.month, 0.0) + wages
    return found


def _contribution_rate(person: Any, name: str) -> float:
    """What one dollar of the wages that a contribution (``cpp``, ``cpp2`` or ``ei``) is figured on costs an employee."""
    law = year_law(person, person.model.year).payroll
    rates = {
        "cpp": law.cpp_base_rate_pct + law.cpp_first_additional_rate_pct,
        "cpp2": law.cpp2_rate_pct,
        "ei": law.ei_employee_rate_pct,
    }
    return rates[name] / 100


def _plans(profile: CAProfile, year: int) -> dict[str, Any]:
    """What the year has of the RRSP, the FHSA and the Home Buyers' Plan besides the room it has used."""
    found: dict[str, Any] = {}
    rrsp, fhsa, plan = profile.rooms.get("rrsp"), profile.rooms.get("fhsa"), profile.hbp
    if rrsp is not None and rrsp.year == year and rrsp.given:
        found["rrsp_contributed"] = {month: total for month, (total, _) in rrsp.given.items()}
        if any(total != own for total, own in rrsp.given.values()):
            found["rrsp_contributed_own"] = {month: own for month, (_, own) in rrsp.given.items()}
        if profile.person is not None and profile.person.is_deceased:
            found["rrsp_deduction_limit"] = rrsp.available  # (the account that has it is the heir's)
    if fhsa is not None and fhsa.year == year:
        found["fhsa_transferred"] = fhsa.transferred
        if abs(fhsa.fresh - _fhsa_contributed(profile.person, fhsa.transferred)) > HALF_CENT:
            found["fhsa_contributed"] = fhsa.fresh
    return found | {
        "hbp_not_deductible": plan.not_deductible.get(year),
        "hbp_not_deductible_from": plan.lost_from.get(year),
        "hbp_not_deductible_in_spouses": plan.lost_in_spouses.get(year),
        "hbp_taken_over": plan.taken_over.get(year),
    }


def _fhsa_contributed(person: Any, transferred: float) -> float:
    """What the person's FHSAs say went in this year besides the ``transferred`` part."""
    return max(0.0, contributed_to_room(person, kind_for(CA, "fhsa")) - transferred)


def benefits_to_come(extract: Any) -> dict[str, Any]:
    """The ``benefits`` and ``paid_at_once`` of the household's ``canada`` block, for a run that has begun or was given them."""
    model = extract.extractor.model
    if not extract.extractor.stepped and not model.country_state(CA).get(_LISTED):
        return {}
    now = (model.year, model.month)
    ids = {person.unique_id: extract.extractor.pid(person) for person in extract.people if CA in person.profiles}
    coming: dict[tuple[str, str], dict[str, float]] = {}
    for when, payments in sorted(model.scheduled_benefits.items()):
        for system, payment, recipient in payments if when >= now else ():
            if system.country == CA and recipient.unique_id in ids:
                months = coming.setdefault((ids[recipient.unique_id], payment.kind), {})
                months[_text(when)] = months.get(_text(when), 0.0) + payment.amount
    at_once = [
        {
            "person": pid,
            "benefit": kind,
            "tax_year": year,
            "months": {_text(when): amount for when, amount in had.items()},
        }
        for person in extract.people
        if (pid := ids.get(person.unique_id)) is not None
        for (kind, year), records in person.profile(CA).paid_at_once.items()
        for had in records
        if max(had) >= now
    ]
    benefits = [{"person": pid, "benefit": kind, "payments": months} for (pid, kind), months in coming.items()]
    if not ids:
        return {}
    return {"benefits": benefits, **({"paid_at_once": at_once} if at_once else {})}


def carryovers(extract: Any) -> dict[str, Any]:
    """The ``carryovers`` of the household's ``canada`` block: of those who have some."""
    year, found = extract.extractor.start, []
    for person in extract.people:
        carried = person.profile(CA).carried_into(year) if CA in person.profiles else Carryforwards()
        one = {
            "capital_losses": carried.capital_losses if carried.capital_losses > HALF_CENT else None,
            "gifts": _by_year(carried.gifts),
            "minimum_tax": _by_year(carried.minimum_tax),
        }
        if any(one.values()):
            found.append({"person": extract.extractor.pid(person), **one})
    return {"carryovers": found} if found else {}


def _by_year(amounts: "tuple[tuple[int, float], ...]") -> "dict[int, float] | None":
    return {year: amount for year, amount in amounts if amount > HALF_CENT} or None


def owed(profile: CAProfile, year: int) -> dict[str, float]:
    """What the payments of the years after ``year`` read of the return: its net tax owing, CPP payable and, for somebody whose
    OAS was repaid in part, the income before the repayment (``canada.earlier_returns``)."""
    from .tax_system import _net_tax_owing

    result = profile.returns.get(year)
    if result is None:
        return {}
    federal, payable = result.detail.federal.detail, result.detail.payroll.other_taxes
    found = {"net_tax_owing": _net_tax_owing(result), "cpp_payable": payable}
    if federal is not None and federal.net_income_before_repayment != federal.net_income:
        found["net_income_before_repayment"] = federal.net_income_before_repayment
    return {name: amount for name, amount in found.items() if abs(amount) > HALF_CENT}


def recent_trades(account: Any, profile: CAProfile) -> dict[str, Any]:
    """The purchases, and the sales at a loss, that a trade of the first month can still make a superficial loss
    (``accounts[].canada`` of a brokerage account): on the first account of their pool."""
    pools, model = profile.acb_pools, account.model
    key = pools._key(account)
    if pools._members(account)[0] is not account:
        return {}
    now = model.year * 12 + model.month
    bought: dict[str, float] = {}
    for month, value in pools._bought.get(key, ()):
        if now - month <= 1 and value > HALF_CENT:
            when = _text(((month - 1) // 12, (month - 1) % 12 + 1))
            bought[when] = bought.get(when, 0.0) + value
    losses = [
        {
            "month": _text(((one.month - 1) // 12, (one.month - 1) % 12 + 1)),
            "sold": one.value,
            "loss": one.value * one.rate,
        }
        for one in pools._losses.get(key, ())
        if now - one.month <= 1 and one.value > HALF_CENT and (one.month - 1) // 12 == model.year
    ]
    found = {"recent_purchases": bought, "recent_losses": losses}
    return {name: value for name, value in found.items() if value}


def recent_contributions(account: Any) -> "dict[str, float] | None":
    """The year's contributions to an RRSP that a Home Buyers' Plan withdrawal of the next months can reach, by the month that
    began next (``accounts[].canada.recent_contributions``)."""
    found: dict[str, float] = {}
    for month, amount in account.person.profile(CA).hbp.recent_contributions(account):
        when = _text((account.model.year, month + 1))
        found[when] = found.get(when, 0.0) + amount
    return found or None


def spouse_contributions(account: Any) -> dict[int, float]:
    """What the owner's spouse put into ``account`` in this year and the two before, less what withdrawals of earlier years were
    applied to (Form T2205)."""
    owner, year = account.person, account.model.year
    given = {} if owner.spouse is None else account.contributions_by.get(owner.spouse, {})
    if not given:
        return {}
    every = contributed_by(owner.spouse, owner)
    left = unreported(every, owner.spouse.profile(CA).attributed, year)
    # Withdrawals are applied to the contributions of a year to all of the plans together.
    shares = {when: given[when] * left[when] / every[when] for when in range(year - 2, year + 1) if given.get(when)}
    return {when: amount for when, amount in shares.items() if amount > HALF_CENT}


# --------------------------------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------------------------------


def resume(build: Any) -> None:
    """Give the spec person what the household says of the months before the run (the ``household`` build stage)."""
    person, block = build.person, build.builder.spec.canada
    if block is not None:
        _resume_household(build, block)
    if CA not in person.profiles:
        return
    _resume_accounts(person)
    if not person.model.year_in_progress:
        return
    so_far = getattr(build.spec.year_to_date, "canada", None)
    record, stated = CA_CPP.record_for(person), getattr(so_far, "pensionable_earnings", None)
    if record.entry(person.model.year) is None and (
        earned := _pensionable_so_far(person) if stated is None else stated
    ):
        record.add(earned, person.model.year)
    if so_far is not None:
        _resume_year(build, so_far)
    follows = _housing_of(person)
    rent, taxed = (getattr(so_far, name, None) for name in ("rent_paid", "property_tax_paid"))
    paid = HousingPaid(follows.rent if rent is None else rent, follows.property_tax if taxed is None else taxed)
    person.profile(CA).housing_so_far = (person.model.year, paid)
    contributed, transferred = (getattr(so_far, name, None) for name in ("fhsa_contributed", "fhsa_transferred"))
    if contributed or transferred or "fhsa" in person.profile(CA).rooms:
        fhsa = room_state(person, kind_for(CA, "fhsa"), person.model.year)
        fhsa.transferred = transferred or 0.0
        fhsa.fresh = _fhsa_contributed(person, fhsa.transferred) if contributed is None else contributed


def _resume_household(build: Any, block: Any) -> None:
    pid, person, year = build.spec.id, build.person, build.builder.model.start_year
    for one in block.earlier_returns:
        if one.person == pid and one.housing_with is not None:
            ca_profile(person).share_earlier_housing(one.year, build.builder.person(one.housing_with))
        given = (one.net_tax_owing, one.cpp_payable, one.net_income_before_repayment)
        if one.person == pid and any(amount is not None for amount in given):
            ca_profile(person).returns[one.year] = _return_before(person, one)
    for one in block.carryovers or ():
        if one.person == pid:
            ca_profile(person).carryforwards[year] = Carryforwards(
                tuple(sorted((one.gifts or {}).items())),
                one.capital_losses or 0.0,
                tuple(sorted((one.minimum_tax or {}).items())),
            )
    if block.benefits is None or CA not in person.profiles:
        return
    _resume_benefits(person, pid, block)


def _return_before(person: Any, given: Any) -> Any:
    """A return from before the run, as far as the payments of a later year read it."""
    income = given.net_income if given.net_income_before_repayment is None else given.net_income_before_repayment
    amounts = {one.name: 0.0 for one in fields(T1Return) if one.default is MISSING and one.default_factory is MISSING}
    federal = T1Return(**{**amounts, "net_income": given.net_income, "net_income_before_repayment": income})
    detail = CAReturn(
        person.unique_id,
        given.year,
        "",
        CAIncome(given.year),
        TaxPart(tax=given.net_tax_owing or 0.0, detail=federal),
        NO_PART,
        TaxPart(other_taxes=given.cpp_payable or 0.0),
    )
    return TaxResult(CA, given.year, CAD, detail=detail)


def _resume_benefits(person: Any, pid: str, block: Any) -> None:
    """Pay ``person`` the benefits listed, in place of those the earlier returns would determine."""
    from .tax_system import CA_TAX_SYSTEM

    model, profile = person.model, person.profile(CA)
    model.country_state(CA)[_LISTED] = True
    for when, payments in list(model.scheduled_benefits.items()):
        kept = [one for one in payments if not (one[0].country == CA and one[2] is person)]
        if kept:
            model.scheduled_benefits[when] = kept
        else:
            del model.scheduled_benefits[when]
    for one in block.benefits:
        for when, amount in sorted(one.payments.items()) if one.person == pid else ():
            payment = ScheduledPayment(one.benefit, _month(when), amount, person.unique_id)
            model.schedule_benefit(CA_TAX_SYSTEM, payment, person)
    profile.paid_at_once.clear()
    for one in block.paid_at_once or ():
        if one.person == pid:
            had = {_month(when): amount for when, amount in sorted(one.months.items())}
            profile.paid_at_once.setdefault((one.benefit, one.tax_year), []).append(had)


def _resume_accounts(person: Any) -> None:
    from .. import item_block

    pools = person.profile(CA).acb_pools
    for account in person.brokerage_accounts:
        block = item_block(account, CA)
        if block is None:
            continue
        if block.recent_purchases or block.recent_losses:
            pools.cost(account)  # (a spouse's sale looks for the pool)
        for when, value in sorted((block.recent_purchases or {}).items()):
            pools._bought.setdefault(pools._key(account), []).append([_number(when), value])
        for one in block.recent_losses or ():
            pools.keep_loss(account, _number(one.month), one.sold, one.loss)
    spouse = person.spouse
    for account in person.model.registries.registered_accounts.get_items(person):
        block = item_block(account, CA)
        if block is not None and block.spouse_contributions and spouse is not None:
            account.contributions_by[spouse] = dict(block.spouse_contributions)


@dataclass(frozen=True, eq=False)
class _EarlierJob:
    """A job of the year that the household no longer has, as the payments its employer made know it."""

    company: str
    currency: str = CAD


def _resume_year(build: Any, given: Any) -> None:
    person, model = build.person, build.person.model
    profile, year = person.profile(CA), model.year
    payments = profile.payments[year] = CAPayments(given.income_tax_withheld or 0.0, given.instalments or 0.0)
    for slip in given.pay or ():
        _resume_pay(person, payments, slip)
    for pid, amount in (given.lump_sums or {}).items():
        payer = build.builder.built.items.get(pid)
        if payer is not None:
            payments.lump_sums[payer.unique_id] = amount
    gains = [(one.month, one.amount, one.country or CA) for one in given.capital_gains or ()]
    if gains:
        profile.acb_pools.gains[person.unique_id, year] = gains
    plan = profile.hbp
    if given.rrsp_contributed:
        rrsp = room_state(person, kind_for(CA, "rrsp"), year)
        rrsp.contributed = max(rrsp.contributed, *given.rrsp_contributed.values())
        if given.rrsp_deduction_limit is not None:
            rrsp.available = given.rrsp_deduction_limit
        own = given.rrsp_contributed_own or given.rrsp_contributed
        rrsp.given = {month: (total, own.get(month, 0.0)) for month, total in sorted(given.rrsp_contributed.items())}
    if given.hbp_not_deductible:
        plan.not_deductible[year] = given.hbp_not_deductible
        plan.lost_from[year] = given.hbp_not_deductible_from or 1
        if given.hbp_not_deductible_in_spouses:
            plan.lost_in_spouses[year] = given.hbp_not_deductible_in_spouses
    if given.child_care_paid or given.children_left:
        resume_children_left(person, given.child_care_paid or {}, given.children_left or ())
    if given.hbp_taken_over:
        plan.taken_over[year] = given.hbp_taken_over


def _resume_pay(person: Any, payments: CAPayments, slip: Any) -> None:
    """Record what an employer paid and withheld: with the job the person still has there, or for one that has ended."""
    model, first = person.model, person.model.month
    job = next((one for one in person.jobs if one.company == slip.employer and not one.self_employed), None)
    employer = EmployerPay(model) if job is None else job.employer_pay
    if job is None:
        job = _EarlierJob(slip.employer)
    known: dict[int, float] = {}
    for paid in employer.payments:
        month = first + paid.period
        known[month] = known.get(month, 0.0) + paid.payroll_wages * _rate(model, paid.job.currency, month)
    for month, wages in sorted((slip.wages or {}).items()):
        missing = wages - known.get(month, 0.0)
        if missing > HALF_CENT:
            employer.add(EmployerPayment(job, month - first, 0.0, 0.0, missing / _rate(model, job.currency, month)))
    for name, item in _CONTRIBUTIONS.items():
        amount, wages = getattr(slip, name) or 0.0, getattr(slip, f"{name}_wages")
        if wages is None:
            wages = amount / _contribution_rate(person, name) if amount else 0.0
        if amount or wages:
            payments.contributions[item] = payments.contributions.get(item, 0.0) + amount
            payments.contribution_wages[item] = payments.contribution_wages.get(item, 0.0) + wages
            # (A true-up of the first month's pay counts what was withheld in the months before it.)
            payments.by_employer.append(Withheld(employer, job, first - 1, item, amount, wages))


def _rate(model: Any, currency: str, month: int) -> float:
    """CAD for one unit of ``currency`` in ``month`` of the year."""
    return 1.0 if currency == CAD else model.fx.convert(1.0, currency, CAD, when=(model.year, month))


def _text(when: tuple[int, int]) -> str:
    return f"{when[0]}-{when[1]:02d}"


def _month(text: str) -> tuple[int, int]:
    year, month = text.split("-")
    return int(year), int(month)


def _number(text: str) -> int:
    """The month as the pools count them."""
    year, month = _month(text)
    return year * 12 + month
