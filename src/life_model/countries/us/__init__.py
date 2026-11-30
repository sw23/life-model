# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The United States pack.

Its region field is ``state``. The regions are the two-letter state codes of the state tax table
(:data:`~life_model.countries.us.config.US_STATE_CODES`) plus ``DEFAULT``, the deliberate flat-rate pack,
so there is one list of states. A code being a known region does not mean it has a state tax pack:
the config still raises :class:`~life_model.countries.us.config.UnknownStateError` for a state it cannot tax.

Its config model is :class:`~life_model.countries.us.config.USConfigModel` (``model.config``): its packaged data is the
neutral base's (``config/data/base_defaults.yaml``) merged with the pack's ``data/financial_defaults.yaml``, so the
tree also carries the base.

Its spec fragment (:mod:`life_model.countries.us.spec`) holds the U.S. fields, in their legacy placement.

Its tax system is :class:`~life_model.countries.us.tax_system.USTaxSystem`, on the U.S. calendar
(:data:`~life_model.countries.us.calendar.US_TAX_CALENDAR`). Its returns are figured by the U.S. filing
unit (:mod:`life_model.countries.us.filing_unit`), reached through each payment unit's tax coordinator.

Its person profile is :class:`~life_model.countries.us.profile.USProfile` (``person.profile("US")``): the
U.S. tax state that follows a person across years. Its alias table (:mod:`life_model.countries.us.aliases`) keeps the
legacy U.S. spellings on the neutral classes (``person.filing_status``, ``unit.agi()``, ``ledger.ordinary_taxable``).

Its account kinds (:mod:`life_model.countries.us.accounts`) are the 401(k), the traditional and Roth IRAs, the
HSA, the 529 plan and the inherited pre-tax account; their U.S. treatments are in
:mod:`life_model.countries.us.treatment`.

Its public pension is Social Security, :class:`~life_model.countries.us.social_security.USSocialSecurity`
(``"social_security"``), whose coverage record the U.S. tax system writes from U.S. jobs' pay.

Its country hooks: the health system :data:`~life_model.countries.us.health.US_HEALTH_SYSTEM`
(Medicare with IRMAA, the ACA marketplace, Medicaid's long-term care), the mortality table
:data:`~life_model.countries.us.mortality.US_MORTALITY_TABLE` (the SSA period life table) and the property rules
:data:`~life_model.countries.us.property.US_PROPERTY_RULES` (PMI). The death rules (the §1014 step-up and the
estate tax, :mod:`life_model.countries.us.estate`) and the home's tax items (§163(h), §121) are the tax system's.

Its model-frame columns (:mod:`life_model.countries.us.frame`) are the columns that name a U.S. form, program or
product, each an agent stat in its place among the core columns, written for a model that involves the U.S.; a model
whose only country is the U.S. writes them instead of the neutral columns (``frame_replaces_neutral``).

Its invariants (:mod:`life_model.countries.us.invariants`) check the contribution limits, the required minimum
distributions and the return's lines. The tools built on U.S. law or data support it (``supported_tools``): the RL
environment, the SLM adviser, ``reconcile``, the household goldens script and the dashboard.

Its reconciler (:mod:`life_model.countries.us.reconcile`) compares a simulated year with the U.S. forms a household
filed (``HouseholdSpec.actuals``: the Form 1040 and its schedules, W-2s, 1099s, the state return): ``reconcile`` calls
it because the U.S. fragment keeps ``actuals``.

Its returns (``TaxReturn`` records) answer to the two-part ``tax_returns[(year, unit_id)]`` keys as well
(``legacy_return_keys``; :mod:`life_model.tax_returns`).

Its retirement-age event marks the federal retirement age (``retirement_event_age``).

Its currency is the U.S. dollar (:data:`USD`). It is the first pack (``order`` 0), and a person may live in it; a
state they live in needs a state tax pack (``check_region``).
"""

from typing import Any

from ...currency import Currency
from .. import Country
from .aliases import US_ALIASES
from .config import DEFAULT_STATE_KEY, US_STATE_CODES, USConfigModel
from .frame import us_frame_columns
from .health import US_HEALTH_SYSTEM
from .invariants import US_INVARIANTS
from .mortality import US_MORTALITY_TABLE
from .profile import USProfile
from .property import US_PROPERTY_RULES
from .social_security import US_SOCIAL_SECURITY
from .spec import fragment as _spec_fragment
from .tax_system import US_TAX_SYSTEM


def _account_kinds():
    from .accounts import US_ACCOUNT_KINDS

    return US_ACCOUNT_KINDS


def _check_state(model: Any, region: str) -> None:
    """A state a person lives in needs a state tax pack: raises
    :class:`~life_model.countries.us.config.UnknownStateError` otherwise (``Country.check_region``)."""
    model.config.tax.state.resolve_state_code(region)


def _reconcile(spec: Any, year: int, **options: Any) -> Any:
    """The U.S. reconciler (``Country.reconciler``): a simulated year against the U.S. forms the household filed
    (:func:`~life_model.countries.us.reconcile.reconciliation.reconcile`)."""
    from .reconcile.reconciliation import reconcile

    return reconcile(spec, year, **options)


def _retirement_event_age(person: Any) -> float:
    """The federal retirement age (59.5), which the retirement-age event marks (``Country.retirement_event_age``)."""
    from .person_rules import retirement_event_age

    return retirement_event_age(person)


#: The U.S. dollar.
USD = Currency("USD", "$", 2, unit_name="dollars")

#: The United States pack's registry entry (the registry discovers it).
COUNTRY = Country(
    code="US",
    name="United States",
    currency=USD,
    region_field="state",
    regions=US_STATE_CODES | {DEFAULT_STATE_KEY},
    config_model=USConfigModel,
    tax_system=US_TAX_SYSTEM,
    spec_fragment=_spec_fragment,
    profile_factory=USProfile,
    account_kinds=_account_kinds,
    public_pensions=(US_SOCIAL_SECURITY,),
    health_system=US_HEALTH_SYSTEM,
    property_rules=US_PROPERTY_RULES,
    mortality_table=US_MORTALITY_TABLE,
    frame_columns=us_frame_columns,
    order=0,
    simulated=True,
    invariants=US_INVARIANTS,
    supported_tools=frozenset({"rl_env", "slm", "reconcile", "household_goldens", "dashboard"}),
    check_region=_check_state,
    reconciler=_reconcile,
    frame_replaces_neutral=True,
    legacy_return_keys=True,
    aliases=US_ALIASES,
    retirement_event_age=_retirement_event_age,
)

#: :data:`COUNTRY` under the pack's own name.
US = COUNTRY
