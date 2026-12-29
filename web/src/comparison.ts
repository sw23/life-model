import type { Death, Summary, YearRow } from "./engine/types";
import { money } from "./format";
import { outlook } from "./outlook";

/** One side of a comparison. */
export interface Side {
  summary: Summary;
  deaths: Death[];
}

export interface Difference {
  label: string;
  before: string;
  now: string;
  difference: string;
}

const NONE = "No change";

/** Figures of different first years are in different money, as are those of different currencies. */
export const canCompare = (before: Summary, now: Summary) =>
  before.years[0] === now.years[0] && before.currency === now.currency;

function signed(change: number, show: (size: number) => string): string {
  if (change === 0) return NONE;
  return `${change > 0 ? "+" : "-"}${show(Math.abs(change))}`;
}

/** What a change comes to, most telling first. Amounts are up to the last year that both sides chart. */
export function compare(before: Side, now: Side): Difference[] {
  const [was, is] = [before, now].map(({ summary, deaths }) => outlook(summary, deaths));
  const { currency } = now.summary;
  const first = now.summary.years[0];
  const last = Math.min(was.rows[was.rows.length - 1].Year, is.rows[is.rows.length - 1].Year);
  const amount = (label: string, figure: (rows: YearRow[]) => number): Difference => {
    const [a, b] = [was, is].map(({ rows }) => Math.round(figure(rows.filter(({ Year }) => Year <= last))));
    return {
      label,
      before: money(a, currency),
      now: money(b, currency),
      difference: signed(b - a, (size) => money(size, currency)),
    };
  };
  const unpaid = [before, now].map(({ summary }) => summary.shortfall_years.length);
  const differences = [
    amount(`Net worth in ${last}`, (rows) => rows[rows.length - 1]["Net Worth"]),
    amount("Highest net worth", (rows) => Math.max(...rows.map((row) => row["Net Worth"]))),
    amount(`Taxes paid, ${first}–${last}`, (rows) => rows.reduce((total, { Taxes }) => total + Taxes, 0)),
    {
      label: "Years with unpaid bills",
      before: String(unpaid[0]),
      now: String(unpaid[1]),
      difference: signed(unpaid[1] - unpaid[0], String),
    },
  ];
  if (was.ruin !== null || is.ruin !== null)
    differences.push({
      label: "Money runs out",
      before: String(was.ruin ?? "Never"),
      now: String(is.ruin ?? "Never"),
      difference: later(was.ruin, is.ruin),
    });
  return differences;
}

function later(before: number | null, now: number | null): string {
  if (before === now) return NONE;
  if (before === null) return "Only now";
  if (now === null) return "Only before";
  const years = Math.abs(now - before);
  return `${years} ${years === 1 ? "year" : "years"} ${now > before ? "later" : "sooner"}`;
}
