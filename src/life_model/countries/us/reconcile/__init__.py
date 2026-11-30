# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Reconciliation with the U.S. forms a household filed: the U.S. pack's reconciler (``Country.reconciler``).

:mod:`~life_model.countries.us.reconcile.actuals` holds the records (``HouseholdSpec.actuals``: the Form 1040 and its
schedules by line, W-2s, 1099s, the state return, a paystub, statement balances and spending totals) and
:mod:`~life_model.countries.us.reconcile.reconciliation` compares a simulated year with them
(:func:`~life_model.countries.us.reconcile.reconciliation.reconcile`, which :func:`life_model.reconcile` calls).
"""

# The records are built on the spec schema's unit types, and the schema imports the records while it is built (its
# ``HouseholdSpec.actuals`` field): the spec package is imported first, so the schema is the one that imports them.
from ....spec import schema as _schema  # noqa: F401
