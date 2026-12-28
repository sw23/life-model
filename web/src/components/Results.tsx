import type { ReactNode } from "react";
import type { Summary, YearRow } from "../engine/types";
import { compactMoney, money, yearRanges } from "../format";
import { LineChart, type Series } from "./LineChart";

const NET_WORTH: Series[] = [{ field: "Net Worth", label: "Net worth", slot: 1 }];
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
  selected: number | null;
  onSelect(year: number): void;
  /** Shown between the charts and the table. */
  children: ReactNode;
}

export function Results({ summary, selected, onSelect, children }: Props) {
  const { yearly: rows, currency, shortfall_years: shortfalls } = summary;
  const peak = rows.reduce((best, row) => (row["Net Worth"] > best["Net Worth"] ? row : best));
  const known = (field: keyof YearRow) => rows[0][field] !== undefined;
  const columns = COLUMNS.filter(([field]) => known(field));
  const chart = { rows, currency, selected, onSelect };
  return (
    <>
      <div className="tiles">
        <Tile label={`Net worth in ${summary.final_year}`} value={compactMoney(summary.final_net_worth, currency)} />
        <Tile
          label="Highest net worth"
          value={compactMoney(peak["Net Worth"], currency)}
          detail={`in ${peak.Year}`}
        />
        <Tile label="Taxes paid" value={compactMoney(summary.totals.Taxes ?? 0, currency)} detail="over all years" />
        <Tile
          label="Years with unpaid bills"
          value={String(shortfalls.length)}
          detail={shortfalls.length > 0 ? `⚠ ${yearRanges(shortfalls)}` : "✓ Every bill is paid"}
        />
      </div>
      <LineChart title="Net worth" series={NET_WORTH} {...chart} />
      <LineChart title="Income and costs per year" series={FLOWS.filter(({ field }) => known(field))} {...chart} />
      {children}
      <details className="card">
        <summary>All years as a table</summary>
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
              {rows.map((row) => (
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

function Tile({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <div className="card tile">
      <span>{label}</span>
      <strong>{value}</strong>
      {detail && <small>{detail}</small>}
    </div>
  );
}
