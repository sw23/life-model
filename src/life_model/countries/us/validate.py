# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. validator checks (the U.S. fragment's ``SpecFragment.checks``), for a U.S. person whose life crosses the
border. A U.S. person is a person with a U.S. citizenship or green card, or with none given whose first residence is
the U.S. (the default citizenship). A residence that names no country is in the household's default country, as the
neutral validator and the builder read it (:mod:`life_model.spec.residence`).

* ``pfic_simplified`` (a warning): a U.S. person holds a brokerage account outside the U.S. Its funds are taxed by
  mark-to-market each year as ordinary income (the PFIC default); a real filing may differ (the §1291 excess
  distribution regime without an election, a qualified electing fund).
* ``fbar_fatca_reporting`` (a warning, as a note): a U.S. person holds an account outside the U.S. The FBAR
  (FinCEN 114) and FATCA (Form 8938) reports are not modeled; they carry no tax, but missing them carries penalties.
* ``medicare_part_b_gap`` (a warning): a U.S. person lives outside the U.S. at 65 or later. Medicare does not cover
  care abroad and the model charges no premium there (Part B is taken to be dropped); on a return, Part B costs 10%
  more for each full 12 months without it.

* ``election_without_marriage`` (a warning): separate returns elected by someone who is not married in the run;
* ``election_after_revocation`` (a warning): an election is made again after it ended, when the law no longer allows it
  without the IRS's consent: the foreign earned income exclusion before the sixth tax year after the year it was
  revoked for (IRC §911(e)(2)), the treatment of a spouse as a resident ever again (§6013(g)(6));
* ``lot_figures_unused`` (a warning): a tax lot has U.S. figures (``accounts[].lots[].us``) in an account the U.S. does not mark to
  market: one in the U.S., or without an owner who is a U.S. person.

A spec with no U.S. person abroad, foreign account or repeated election gets no finding.
"""

from collections.abc import Iterator
from typing import Any

__all__ = ["check_spec"]

US = "US"
#: The spec account models that are not accounts in a country's financial system (no FBAR record).
_NOT_FINANCIAL = frozenset({"Pension", "Annuity", "Trust"})


def _first_country(spec: Any, p: Any) -> str:
    """The country the spec person lives in in the first month."""
    from ...spec.residence import residences

    return residences(p, spec.meta)[0].country


def _citizenships(spec: Any, p: Any) -> "list[tuple[str, str]]":
    """``(country, kind)`` of each citizenship the spec person lists (the default: their first residence country)."""
    listed = getattr(p, "citizenship", None)
    if not listed:
        return [(_first_country(spec, p), "citizen")]
    return [(c, "citizen") if isinstance(c, str) else (c.country, c.kind) for c in listed]


def _holds_us_status(spec: Any, p: Any) -> bool:
    return any(country == US for country, _ in _citizenships(spec, p))


def _us_person(spec: Any, index: int) -> bool:
    """Whether ``people[index]`` is a U.S. person in some month of the run
    (:func:`~life_model.countries.us.cross_border.ever_us_person`): by a citizenship or a green card, a residence, or the election of either
    spouse."""
    from ...spec.residence import household_default
    from .cross_border import RESIDENT_SPOUSE_ELECTION

    p = spec.people[index]
    if _holds_us_status(spec, p):
        return True
    if any(country == US for _, country in _residences(spec, index, household_default(spec.meta))):
        return True
    couple = {p.id} | {
        q for marriage in spec.relationships.marriages if p.id in marriage.spouses for q in marriage.spouses
    }
    return any(made.election == RESIDENT_SPOUSE_ELECTION and made.person in couple for made in spec.tax_elections)


def _residences(spec: Any, index: int, default: str) -> "list[tuple[int, str]]":
    """``(month index, country)`` of each residence of ``people[index]`` from the run's start, in order: the first
    residence, its dated entries and the move events that name a residence (which move a spouse along)."""
    from ...model import month_index
    from ...spec.fragments import region_values
    from ...spec.residence import residence_country, residences

    p = spec.people[index]
    found = [(place.month, place.country) for place in residences(p, spec.meta)]
    spouses = {p.id}
    for marriage in getattr(getattr(spec, "relationships", None), "marriages", None) or ():
        partners = set(getattr(marriage, "spouses", ()) or ())
        if p.id in partners:
            spouses |= partners
    for event in spec.events:
        if type(event).__name__ != "MoveEvent" or getattr(event, "person", None) not in spouses:
            continue
        year = getattr(getattr(event, "at", None), "year", None)
        if year is None:
            continue  # an event at an age or relative to another: its month is the builder's to resolve
        regions = region_values(event)
        if getattr(event, "country", None) is None and not regions:
            continue  # a move that names no residence (a home bought where the person lives)
        month = getattr(event.at, "month", None) or 1
        found.append((month_index(int(year), int(month)), residence_country(event.country, regions, default)))
    return sorted(found, key=lambda item: item[0])


#: The years after the year an election was revoked for before it can be made again, by election (None: never).
_YEARS_TO_ELECT_AGAIN = {"foreign_earned_income_exclusion": 6, "nonresident_spouse_as_resident": None}


def _repeated_elections(spec: Any) -> "Iterator[Any]":
    """``election_after_revocation`` for each election made again too soon."""
    from ...spec.validate import WARNING, Finding

    made = [e for e in enumerate(spec.tax_elections) if e[1].election in _YEARS_TO_ELECT_AGAIN]
    for i, again in made:
        ended = [
            e.until
            for _, e in made
            if (e.person, e.election) == (again.person, again.election)
            and e.until is not None
            and again.from_ is not None
            and e.until < again.from_
        ]
        if not ended or again.from_ == max(ended) + 1:
            continue  # the first time, or a term that continues the one before
        wait = _YEARS_TO_ELECT_AGAIN[again.election]
        allowed = None if wait is None else max(ended) + 1 + wait
        if allowed is not None and again.from_ >= allowed:
            continue
        when = "cannot be made again" if allowed is None else f"cannot be made again before {allowed}"
        yield Finding(
            WARNING,
            f"tax_elections[{i}].from",
            f"{again.person}'s {again.election} election ended in {max(ended)}: it {when} without the IRS's consent.",
            None if allowed is None else f"start it in {allowed} or later, or keep the earlier election in effect.",
            "election_after_revocation",
        )


def _separate_returns_unmarried(spec: Any) -> "Iterator[Any]":
    """``election_without_marriage`` for an election of separate returns by someone who never has a spouse."""
    from ...spec.validate import WARNING, Finding
    from .profile import SEPARATE_RETURNS

    married = {pid for marriage in spec.relationships.marriages for pid in marriage.spouses}
    married |= {pid for e in spec.events if e.action == "marry" for pid in (e.person, e.spouse)}
    for i, made in enumerate(spec.tax_elections):
        if made.election == SEPARATE_RETURNS and made.person not in married:
            yield Finding(
                WARNING,
                f"tax_elections[{i}]",
                f"{made.person} elects separate returns but is not married in this household, so it changes nothing.",
                "remove it, or add the marriage (relationships.marriages or a marry event).",
                "election_without_marriage",
            )


def _unused_lot_figures(spec: Any) -> "Iterator[Any]":
    """``lot_figures_unused`` for a brokerage account with U.S. figures that nothing reads."""
    from ...spec.validate import WARNING, Finding

    index = {p.id: i for i, p in enumerate(spec.people)}
    for i, p in enumerate(spec.people):
        for k, item in enumerate(p.accounts):
            if not any(getattr(lot, "us", None) is not None for lot in getattr(item, "lots", None) or ()):
                continue
            couple = {
                pid for marriage in spec.relationships.marriages if p.id in marriage.spouses for pid in marriage.spouses
            }
            owners = {p.id} | (couple if item.joint else set())
            abroad = (item.country or _first_country(spec, p)) != US
            if abroad and any(_us_person(spec, index[pid]) for pid in owners):
                continue
            yield Finding(
                WARNING,
                f"people[{i}].accounts[{k}].lots",
                "the U.S. figures of these lots (us) change nothing: the U.S. marks to market only an account outside the U.S. that "
                "a U.S. person owns.",
                "remove them, or correct the account's country or the owner's citizenship.",
                "lot_figures_unused",
            )


def check_spec(spec: Any, config: Any) -> "Iterator[Any]":
    """The U.S. findings of ``spec`` (see the module docstring)."""
    yield from _unused_lot_figures(spec)
    yield from _repeated_elections(spec)
    yield from _separate_returns_unmarried(spec)
    from ...model import month_index
    from ...spec.residence import household_default
    from ...spec.validate import WARNING, Finding

    meta = spec.meta
    default = household_default(meta)
    end_year = meta.end_year if meta.end_year is not None else meta.start_year + 50
    for i, p in enumerate(spec.people):
        if not _us_person(spec, i):
            continue
        home = _first_country(spec, p)
        for k, item in enumerate(p.accounts):
            country = getattr(item, "country", None) or home
            if country == US:
                continue
            name = type(item).__name__
            path = f"people[{i}].accounts[{k}]"
            if name == "BrokerageAccount":
                yield Finding(
                    WARNING,
                    path,
                    f"{p.name} is a U.S. person holding a brokerage account in {country}: its funds are taxed by the "
                    "U.S. on their mark-to-market gain each year, as ordinary income (the PFIC default).",
                    "real filings may differ: the §1291 excess-distribution regime applies without a mark-to-market "
                    "election, and a qualified electing fund is taxed on its earnings.",
                    "pfic_simplified",
                )
            if name not in _NOT_FINANCIAL:
                yield Finding(
                    WARNING,
                    path,
                    f"note: {p.name} is a U.S. person with an account in {country}. The FBAR (FinCEN 114) and FATCA "
                    "(Form 8938) reports it may need are not modeled (they carry no tax).",
                    None,
                    "fbar_fatca_reporting",
                )
        if not _holds_us_status(spec, p):
            continue
        birth = getattr(p, "birth", None)
        if birth is not None:
            born = month_index(*(int(part) for part in str(birth).split("-")[:2]))
        else:
            born = month_index(meta.start_year - p.age, 1)
        sixty_five = born + 65 * 12
        residences = _residences(spec, i, default)
        for n, (start, country) in enumerate(residences):
            end = residences[n + 1][0] if n + 1 < len(residences) else month_index(end_year, 12) + 1
            if country != US and end > sixty_five and start <= month_index(end_year, 12):
                yield Finding(
                    WARNING,
                    f"people[{i}]",
                    f"{p.name} lives in {country} at 65 or later: Medicare does not cover care abroad and the model "
                    "charges no Medicare premium there (Part B is taken to be dropped). Back in the U.S., Part B costs "
                    "10% more for each full 12 months without it.",
                    "budget for health coverage abroad (Person.move(bridge_coverage=...) for a gap), or keep Part B "
                    "while abroad.",
                    "medicare_part_b_gap",
                )
                break
