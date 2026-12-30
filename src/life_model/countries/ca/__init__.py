# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian pack: Canada (``CA``), federal plus Ontario.

The pack's structure is complete and its Canadian law is filled in feature by feature: :mod:`.features` lists the
features and their status, and a household that needs a feature that is not filled in is refused by the validator
(``country_data_incomplete``) and, failing that, by the code (:class:`~.features.CountryFeatureMissing`). See
"Filling in a country pack" in ``CONTRIBUTING.md`` and the status table in ``docs/countries.md``.

Its parts, one module each:

* :mod:`.provinces`: the region field ``province`` and the 13 province and territory codes (only Ontario has a
  tax pack);
* :mod:`.config`: :class:`~.config.CAConfigModel`, the year-keyed Canadian data, from ``data/*.yaml``;
* :mod:`.spec` and :mod:`.spec_models`: the spec fragment (the public pension entries, the account
  kinds, the events), with :mod:`.validate`, its validator checks, and :mod:`.events`, its events' builders;
* :mod:`.tax_system`: :class:`~.tax_system.CATaxSystem`, with :mod:`.calendar` (April 30, the July-to-June
  benefit year) and :mod:`.returns` (the return's records);
* :mod:`.accounts`: the registered account kinds;
* :mod:`.pensions`: the Canada Pension Plan (``ca_cpp``) and Old Age Security (``ca_oas``);
* :mod:`.hooks`: the health system, the property rules and the mortality table;
* :mod:`.profile`: :class:`~.profile.CAProfile` (``person.profile("CA")``), with the ACB pools by security.

Its currency is the Canadian dollar (:data:`CAD`). It is the second pack (``order`` 10), and a person may live in it.
"""

from typing import Any

from ...currency import Currency
from .. import Country
from .config import CAConfigModel
from .hooks import CA_HEALTH_SYSTEM, CA_MORTALITY_TABLE, CA_PROPERTY_RULES
from .pensions import CA_CPP, CA_OAS
from .profile import CAProfile
from .provinces import PROVINCE_CODES, require_pack
from .spec import fragment as _spec_fragment
from .tax_system import CA_TAX_SYSTEM


def _account_kinds():
    from .accounts import CA_ACCOUNT_KINDS

    return CA_ACCOUNT_KINDS


def _check_province(_model: Any, region: str) -> None:
    """A province a person lives in needs a tax pack: raises :class:`~life_model.countries.UnknownRegionError` otherwise
    (``Country.check_region``)."""
    require_pack(region)


#: The Canadian dollar. ``CA$`` is the unambiguous international symbol.
CAD = Currency("CAD", "CA$", 2, unit_name="dollars")

#: Canada's registry entry (the registry discovers it).
COUNTRY = Country(
    code="CA",
    name="Canada",
    currency=CAD,
    region_field="province",
    regions=PROVINCE_CODES,
    config_model=CAConfigModel,
    tax_system=CA_TAX_SYSTEM,
    account_kinds=_account_kinds,
    public_pensions=(CA_CPP, CA_OAS),
    health_system=CA_HEALTH_SYSTEM,
    property_rules=CA_PROPERTY_RULES,
    mortality_table=CA_MORTALITY_TABLE,
    spec_fragment=_spec_fragment,
    profile_factory=CAProfile,
    order=10,
    simulated=True,
    check_region=_check_province,
)

#: :data:`COUNTRY` under the pack's own name.
CA = COUNTRY
