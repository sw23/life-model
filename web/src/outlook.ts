import type { Summary, YearRow } from "./engine/types";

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
