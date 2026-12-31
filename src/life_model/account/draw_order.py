# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The order a person's like accounts (two IRAs, two cards) are drawn, charged or paid in.

A model built with constructors puts each person's like accounts in one order when its first month begins
(:meth:`~life_model.registry.ModelRegistries.put_in_order`), so that the order they were built in does not decide it: the
lowest rate first (:func:`stated_rate`: what is left then earns the most, as in the waterfall's order of bank accounts, and
the cheapest card is charged first), investments that follow the economy last, then by name, the larger balance first, then
by whatever else they were given (:func:`_terms`). Two that are alike in all of it stay in the order they were built: it
makes no difference unless something else names one of them (a contribution plan pays into it, a savings policy sweeps to
it). An account opened during the run comes after those already there. A model built from a household spec keeps the spec's
order, which is by id.
"""

import math
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from typing import Any

__all__ = ["draw_order_key", "stated_rate"]

#: Attributes that say when an agent was built, not what it is.
_NOT_TERMS = frozenset({"model", "unique_id", "person", "pos", "random", "rng", "created_in_stage"})


def stated_rate(account: Any) -> float:
    """The yearly rate (percent) of ``account``: a bank account's yield, the return an investment was given, a debt's
    interest. Infinity for an investment that follows the economy, whose return is not known before the run."""
    rate = getattr(account, "stated_rate_pct", None)
    return math.inf if rate is None else float(rate)


def draw_order_key(account: Any) -> tuple:
    """The sort key of ``account`` among its owner's like ones (module docstring)."""
    name = getattr(account, "company", None) or getattr(account, "name", None) or ""
    amount = getattr(account, "balance", None)
    if amount is None:
        amount = getattr(account, "principal", 0.0)
    terms = {k: v for k, v in vars(account).items() if k not in _NOT_TERMS and not k.startswith("stat_")}
    return stated_rate(account), str(name), -float(amount), _terms(terms)


def _terms(value: Any, depth: int = 4) -> str:
    """``value`` spelled out: numbers, text, and what holds them (a tax lot, a basis); a person by name. Anything else says
    only its type, so the spelling never depends on when an object was made."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return repr(value)
    from ..model import LifeModelAgent

    if isinstance(value, LifeModelAgent):
        return str(getattr(value, "name", "") or type(value).__name__)
    if depth > 0:
        if isinstance(value, Mapping):
            return "{" + ",".join(sorted(f"{_terms(k, 0)}:{_terms(v, depth - 1)}" for k, v in value.items())) + "}"
        if isinstance(value, (list, tuple)):
            return "[" + ",".join(_terms(item, depth - 1) for item in value) + "]"
        if is_dataclass(value):
            return "(" + ",".join(_terms(getattr(value, f.name, None), depth - 1) for f in fields(value)) + ")"
        if (parts := getattr(value, "__dict__", None)) is not None:
            return "(" + ",".join(f"{k}={_terms(v, depth - 1)}" for k, v in sorted(parts.items())) + ")"
    return type(value).__name__
