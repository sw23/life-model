# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The correlations of the stochastic economy's equity, bond and inflation shocks.

Three correlations describe series that can exist only when their matrix is positive semidefinite: with two of them
given, the third is confined to a range. :func:`correlation_problem` says what is wrong with a set that is not (the
config refuses it, and the household validator reports it), and :func:`correlation_factor` turns a valid matrix into
the factor that correlates independent draws, also at the edge of the range (a correlation of exactly 1 or -1).
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

#: The config keys (``economy.stochastic``) of the three correlations, in the order every function here takes them.
CORRELATION_NAMES = ("equity_bond_correlation", "equity_inflation_correlation", "bond_inflation_correlation")

#: How far below zero the smallest eigenvalue of a correlation matrix may be. It absorbs the rounding of a set that
#: lies on the edge (about 1e-16) and is far too small to admit a set that is wrong in a digit anybody would write.
EIGENVALUE_TOLERANCE = 1e-9


@dataclass(frozen=True)
class CorrelationProblem:
    """A set of correlations that no three series have: what is wrong, and the values that would do."""

    message: str
    fix: str

    def __str__(self) -> str:
        return f"{self.message} {self.fix[0].upper()}{self.fix[1:]}"


def correlation_matrix(values: Sequence[float]) -> list[list[float]]:
    """The correlation matrix of equity, bonds and inflation, in that order, from the three correlations."""
    equity_bond, equity_inflation, bond_inflation = values
    return [
        [1.0, equity_bond, equity_inflation],
        [equity_bond, 1.0, bond_inflation],
        [equity_inflation, bond_inflation, 1.0],
    ]


def _is_semidefinite(matrix: list[list[float]]) -> bool:
    import numpy as np

    return float(np.linalg.eigvalsh(np.array(matrix))[0]) >= -EIGENVALUE_TOLERANCE


def _allowed(a: float, b: float) -> str:
    """The values a correlation can have when the other two are ``a`` and ``b``: ``"from -0.9548 to 0.9948"`` (rounded
    toward the inside), or the only one."""
    center, reach = a * b, math.sqrt(max(0.0, (1 - a * a) * (1 - b * b)))
    low = math.ceil((center - reach) * 1e4 - 1e-6) / 1e4
    high = math.floor((center + reach) * 1e4 + 1e-6) / 1e4
    return f"from {low:g} to {high:g}" if low < high else f"{center:.10g}"


def correlation_problem(values: Sequence[float], packaged: Sequence[float] | None = None) -> CorrelationProblem | None:
    """Why the three correlations ``values`` (in the order of ``CORRELATION_NAMES``) cannot hold together, or None when
    they can.

    ``packaged`` are the packaged values: the message marks the ones left in place, and the fix offers a range for
    each of the others."""
    if _is_semidefinite(correlation_matrix(values)):
        return None
    left = [packaged is not None and value == packaged[i] for i, value in enumerate(values)]
    named = [
        f"{name} {value:.10g}{' (packaged)' if kept else ''}"
        for name, value, kept in zip(CORRELATION_NAMES, values, left, strict=True)
    ]
    ranges = [
        f"{name} {_allowed(*(v for j, v in enumerate(values) if j != i))}"
        for i, name in enumerate(CORRELATION_NAMES)
        if not left[i]
    ]
    return CorrelationProblem(
        f"{named[0]}, {named[1]} and {named[2]} cannot hold together: no three series have these correlations.",
        f"with the other two as they are, use {', or '.join(ranges)}.",
    )


def correlation_factor(matrix: list[list[float]]) -> list[list[float]]:
    """The lower-triangular ``L`` with ``L * L' = matrix`` for a 3x3 correlation matrix: ``L`` times independent standard
    normals has these correlations.

    A singular matrix (a perfect correlation, or one that the other two determine) has a factor too, with a zero on
    its diagonal: that series is then a combination of the ones before it.

    Raises ValueError for a matrix that is not positive semidefinite."""
    import numpy as np

    if not _is_semidefinite(matrix):
        raise ValueError(f"not a correlation matrix (it has a negative eigenvalue): {matrix}")
    try:
        return np.linalg.cholesky(np.array(matrix)).tolist()
    except np.linalg.LinAlgError:
        pass
    # The same factor written out for a singular matrix, each element kept within what its row's length of 1 allows.
    r21, r31, r32 = matrix[1][0], matrix[2][0], matrix[2][1]
    l22 = math.sqrt(max(0.0, 1 - r21 * r21))
    room = math.sqrt(max(0.0, 1 - r31 * r31))
    l32 = min(room, max(-room, (r32 - r31 * r21) / l22)) if l22 > 0 else 0.0
    l33 = math.sqrt(max(0.0, room * room - l32 * l32))
    return [[1.0, 0.0, 0.0], [r21, l22, 0.0], [r31, l32, l33]]
