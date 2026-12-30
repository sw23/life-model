import { type ReactNode, useState } from "react";
import type { Side } from "../comparison";
import type { Death, Summary, YearRow } from "../engine/types";
import { compactMoney, money, yearRanges } from "../format";
import { outlook } from "../outlook";
import { type Line, LineChart, type Series } from "./LineChart";

const NET_WORTH: Series = { field: "Net Worth", label: "Net worth", slot: 1 };
const FLOWS: Series[] = [
  { field: "Income", label: "Pay", slot: 1 },
  { field: "Benefits", label: "Benefits and pensions", slot: 2 },
  { field: "Spending", label: "Living costs", slot: 3 },
  { field: "Housing", label: "Housing", slot: 4 },
  { field: "Taxes", label: "Taxes", slot: 5 },
];
const COLUMNS: [keyof YearRow, string][] = [
  ["Net Worth", "Net worth"],
  ["Income", "Pay"],
  ["Benefits", "Benefits and pensions"],
  ["Spending", "Living costs"],
  ["Housing", "Housing"],
  ["Taxes", "Taxes"],
  ["Bank Balance", "Bank balance"],
  ["Debt", "Debt"],
];

interface Props {
  summary: Summary;
  deaths: Death[];
  selected: number | null;
  onSelect(year: number): void;
  /** What the household is compared with. */
  before: Side | null;
  /** Shown instead of the figures at the top when there is a comparison. */
  comparison: ReactNode;
  /** Shown between the charts and the table. */
  children: ReactNode;
}

export function Results({ summary, deaths, selected, onSelect, before, comparison, children }: Props) {
  const { yearly, currency, shortfall_years: shortfalls } = summary;
  const { rows, ruin, lived } = outlook(summary, deaths);
  const past = before && outlook(before.summary, before.deaths).rows;
  const last = rows[rows.length - 1];
  const peak = rows.reduce((best, row) => (row["Net Worth"] > best["Net Worth"] ? row : best));
  const taxes = rows.reduce((total, row) => total + row.Taxes, 0);
  const known = (field: keyof YearRow) => yearly[0][field] !== undefined;
  const columns = COLUMNS.filter(([field]) => known(field));
  const chart = { currency, selected, onSelect };
  const flows = (of: YearRow[]): Line[] => FLOWS.filter(({ field }) => known(field)).map((series) => ({ ...series, rows: of }));
  const worth = past
    ? [
        { ...NET_WORTH, label: "Before", slot: 0, rows: past },
        { ...NET_WORTH, label: "Now", rows },
      ]
    : [{ ...NET_WORTH, rows }];
  return (
    <>
      {ruin !== null && (
        <section className="card problem" role="status">
          <h2>⚠ The money runs out in {ruin}</h2>
          <p>
            From then on this household cannot pay all of its bills
            {last["Net Worth"] > 0 && " without selling something it owns, such as a home"}, so the charts stop there. The
            table has every year.
          </p>
        </section>
      )}
      {lived !== null && (
        <section className="card" role="status">
          <h2>The charts stop in {lived}</h2>
          <p>In this simulation, {deaths.map(({ year, message }) => `${message} (${year})`).join(" and ")}.</p>
        </section>
      )}
      {comparison ?? (
        <div className="tiles">
          <Tile label={`Net worth in ${last.Year}`} value={compactMoney(last["Net Worth"], currency)} />
          <Tile label="Highest net worth" value={compactMoney(peak["Net Worth"], currency)} detail={`in ${peak.Year}`} />
          <Tile label="Taxes paid" value={compactMoney(taxes, currency)} detail={`${rows[0].Year}–${last.Year}`} />
          <Tile
            label="Years with unpaid bills"
            value={String(shortfalls.length)}
            detail={shortfalls.length > 0 ? `⚠ ${yearRanges(shortfalls)}` : "✓ Every bill is paid"}
          />
        </div>
      )}
      <LineChart title="Net worth" lines={worth} {...chart} />
      {past ? (
        <Pair before={flows(past)} now={flows(rows)} {...chart} />
      ) : (
        <LineChart title="Income and costs per year" lines={flows(rows)} {...chart} />
      )}
      {children}
      <details className="card">
        <summary>All years as a table{before && ", now"}</summary>
        <div className="table">
          <table>
            <thead>
              <tr>
                <th scope="col">Year</th>
                {columns.map(([field, label]) => (
                  <th scope="col" key={field}>
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {yearly.map((row) => (
                <tr key={row.Year}>
                  <th scope="row">{row.Year}</th>
                  {columns.map(([field]) => (
                    <td key={field}>{money(row[field] ?? 0, currency)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </>
  );
}

/** Income and costs of both sides: ten lines, so in two charts, with the same axes and the same year pointed at. */
function Pair(props: { before: Line[]; now: Line[]; currency?: string; selected: number | null; onSelect(year: number): void }) {
  const { before, now, ...chart } = props;
  const [pointed, setPointed] = useState<number | null>(null);
  const shared = { ...chart, pointed, onPoint: setPointed };
  return (
    <div className="pair">
      <LineChart title="Income and costs before" lines={before} alongside={now} {...shared} />
      <LineChart title="Income and costs now" lines={now} alongside={before} {...shared} />
    </div>
  );
}

function Tile({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <div className="card tile">
      <span>{label}</span>
      <strong>{value}</strong>
      {detail && <small>{detail}</small>}
    </div>
  );
}
