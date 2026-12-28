import { type KeyboardEvent, type MouseEvent, useEffect, useRef, useState } from "react";
import type { YearRow } from "../engine/types";
import { compactMoney, money, niceTicks } from "../format";

export interface Series {
  field: Exclude<keyof YearRow, "Year">;
  label: string;
  /** Categorical color slot, 1 to 5. */
  slot: number;
}

interface Props {
  title: string;
  rows: YearRow[];
  series: Series[];
  currency?: string;
  selected: number | null;
  onSelect(year: number): void;
}

const HEIGHT = 240;
const MARGIN = { top: 16, right: 16, bottom: 24, left: 56 };

export function LineChart({ title, rows, series, currency, selected, onSelect }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  const [active, setActive] = useState<number | null>(null);

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(240, entry.contentRect.width)));
    if (frame.current) observer.observe(frame.current);
    return () => observer.disconnect();
  }, []);

  const values = rows.flatMap((row) => series.map(({ field }) => row[field] ?? 0));
  const ticks = niceTicks(Math.min(...values), Math.max(...values));
  const [low, high] = [ticks[0], ticks[ticks.length - 1]];
  const plot = { width: width - MARGIN.left - MARGIN.right, height: HEIGHT - MARGIN.top - MARGIN.bottom };
  const x = (i: number) => MARGIN.left + (rows.length > 1 ? (i / (rows.length - 1)) * plot.width : plot.width / 2);
  const y = (value: number) => MARGIN.top + ((high - value) / (high - low)) * plot.height;

  const labelEvery = [1, 2, 5, 10, 20, 50].find((n) => (rows.length / n) * 48 <= plot.width) ?? 100;
  const last = rows.length - 1;
  const selectedIndex = rows.findIndex(({ Year }) => Year === selected);
  // A new run can be shorter than the one the pointer was over.
  const shown = active === null ? null : Math.min(active, last);

  const rowAt = (event: MouseEvent<SVGSVGElement>) => {
    const left = event.currentTarget.getBoundingClientRect().left;
    const i = Math.round(((event.clientX - left - MARGIN.left) / plot.width) * last);
    return Math.max(0, Math.min(last, i));
  };
  const onKeyDown = (event: KeyboardEvent) => {
    const from = shown ?? (selectedIndex >= 0 ? selectedIndex : 0);
    const to = { ArrowLeft: from - 1, ArrowRight: from + 1, Home: 0, End: last }[event.key];
    if (to !== undefined) setActive(Math.max(0, Math.min(last, to)));
    else if (event.key === "Enter" || event.key === " ") onSelect(rows[from].Year);
    else return;
    event.preventDefault();
  };

  const described = rows[shown ?? (selectedIndex >= 0 ? selectedIndex : last)];
  const text = `${described.Year}: ${series.map((s) => `${s.label} ${money(described[s.field] ?? 0, currency)}`).join(", ")}`;

  return (
    <figure className="card chart">
      <figcaption>
        <h2>{title}</h2>
        {series.length > 1 && (
          <ul className="legend">
            {series.map(({ label, slot }) => (
              <li key={label}>
                <LineKey slot={slot} />
                {label}
              </li>
            ))}
          </ul>
        )}
      </figcaption>
      <div
        ref={frame}
        className="plot"
        role="slider"
        tabIndex={0}
        aria-label={`${title}. Arrow keys move between years; Enter explains one.`}
        aria-valuemin={rows[0].Year}
        aria-valuemax={rows[last].Year}
        aria-valuenow={described.Year}
        aria-valuetext={text}
        onKeyDown={onKeyDown}
        onFocus={(event) => {
          if (event.currentTarget.matches(":focus-visible")) setActive(selectedIndex >= 0 ? selectedIndex : 0);
        }}
        onBlur={() => setActive(null)}
      >
        <svg
          width={width}
          height={HEIGHT}
          aria-hidden="true"
          onPointerMove={(event) => setActive(rowAt(event))}
          onPointerLeave={() => setActive(null)}
          // Not the year under the crosshair: a tap has none.
          onClick={(event) => onSelect(rows[rowAt(event)].Year)}
        >
          {ticks.map((tick) => (
            <g key={tick}>
              <line className={tick === 0 ? "axis" : "grid"} x1={MARGIN.left} x2={width - MARGIN.right} y1={y(tick)} y2={y(tick)} />
              <text x={MARGIN.left - 8} y={y(tick)} dy="0.32em" textAnchor="end">
                {compactMoney(tick, currency)}
              </text>
            </g>
          ))}
          {rows.map(
            ({ Year }, i) =>
              Year % labelEvery === 0 && (
                <text key={Year} x={x(i)} y={HEIGHT - 6} textAnchor="middle">
                  {Year}
                </text>
              ),
          )}
          {selectedIndex >= 0 && (
            <line className="selected" x1={x(selectedIndex)} x2={x(selectedIndex)} y1={MARGIN.top} y2={y(low)} />
          )}
          {shown !== null && <line className="crosshair" x1={x(shown)} x2={x(shown)} y1={MARGIN.top} y2={y(low)} />}
          {series.map(({ field, slot }) => (
            <g key={field} style={{ color: `var(--series-${slot})` }}>
              <polyline className="line" points={rows.map((row, i) => `${x(i)},${y(row[field] ?? 0)}`).join(" ")} />
              <circle className="dot" cx={x(shown ?? last)} cy={y(rows[shown ?? last][field] ?? 0)} r={4} />
            </g>
          ))}
          <rect x={0} y={0} width={width} height={HEIGHT} fill="transparent" />
        </svg>
        {shown !== null && (
          <div className="tooltip" style={x(shown) > width / 2 ? { right: width - x(shown) + 12 } : { left: x(shown) + 12 }}>
            <strong>{rows[shown].Year}</strong>
            {series.map(({ field, label, slot }) => (
              <div key={field}>
                <LineKey slot={slot} />
                <b>{money(rows[shown][field] ?? 0, currency)}</b> {label}
              </div>
            ))}
          </div>
        )}
      </div>
    </figure>
  );
}

function LineKey({ slot }: { slot: number }) {
  return <span className="line-key" style={{ background: `var(--series-${slot})` }} />;
}
