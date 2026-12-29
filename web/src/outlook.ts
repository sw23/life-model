import type { Death, Summary, YearRow } from "./engine/types";

/**
 * The year a household's money runs out for good: it cannot pay its bills, and never has anything again. The
 * simulator carries unpaid bills as debt with interest, so its figures for later years are not worth charting.
 */
export function ruinYear({ yearly, shortfall_years }: Pick<Summary, "shortfall_years"> & { yearly: YearRow[] }): number | null {
  const unpaid = new Set(shortfall_years);
  let ruin: number | null = null;
  for (const row of yearly.toReversed()) {
    if (unpaid.has(row.Year)) ruin = row.Year;
    else if (row["Net Worth"] > 0) break;
  }
  return ruin;
}

/**
 * The last year that ends with someone alive, when everyone dies in the run; otherwise null. The simulator goes on to
 * the household's last year with nobody and nothing in it, which would chart as a fall to zero.
 */
export function lastYearLived(yearly: YearRow[], deaths: Death[]): number | null {
  if (deaths.length === 0) return null;
  const final = Math.max(...deaths.map(({ year }) => year));
  const empty = yearly.every((row) => row.Year < final || (row["Net Worth"] === 0 && (row.Year === final || row.Spending === 0)));
  return empty && final > yearly[0].Year ? final - 1 : null;
}

export interface Outlook {
  /** The years worth charting: up to the one the money runs out, or the last that someone lives through. */
  rows: YearRow[];
  ruin: number | null;
  lived: number | null;
}

export function outlook(summary: Summary, deaths: Death[]): Outlook {
  const ruin = ruinYear(summary);
  const lived = ruin === null ? lastYearLived(summary.yearly, deaths) : null;
  const end = ruin ?? lived;
  return { rows: end === null ? summary.yearly : summary.yearly.filter(({ Year }) => Year <= end), ruin, lived };
}
