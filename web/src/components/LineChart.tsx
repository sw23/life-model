import { type KeyboardEvent, type MouseEvent, useEffect, useRef, useState } from "react";
import type { YearRow } from "../engine/types";
import { compactMoney, money, niceTicks } from "../format";

export interface Series {
  field: Exclude<keyof YearRow, "Year">;
  label: string;
  /** Categorical color slot, 1 to 5; 0 for the household before a change, dashed and gray. */
  slot: number;
}

/** A series and the years it has. */
export interface Line extends Series {
  rows: YearRow[];
}

interface Props {
  title: string;
  /** At least one, which all start in the same year. */
  lines: Line[];
  /** What the axes cover as well, so that charts beside each other have the same ones. */
  alongside?: Line[];
  currency?: string;
  selected: number | null;
  onSelect(year: number): void;
  /** The year pointed at, for charts that share it. Without these, the chart has its own. */
  pointed?: number | null;
  onPoint?(year: number | null): void;
}

const HEIGHT = 240;
const MARGIN = { top: 16, right: 16, bottom: 24, left: 56 };

export function LineChart({ title, lines, alongside = [], currency, selected, onSelect, pointed, onPoint }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  const [ownPointed, setOwnPointed] = useState<number | null>(null);

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(240, entry.contentRect.width)));
    if (frame.current) observer.observe(frame.current);
    return () => observer.disconnect();
  }, []);

  const covered = [...lines, ...alongside];
  const first = lines[0].rows[0].Year;
  const last = Math.max(...covered.map(({ rows }) => rows[rows.length - 1].Year)) - first;
  const years = Array.from({ length: last + 1 }, (_, i) => first + i);
  const values = covered.flatMap(({ rows, field }) => rows.map((row) => row[field] ?? 0));
  const ticks = niceTicks(Math.min(...values), Math.max(...values));
  const [low, high] = [ticks[0], ticks[ticks.length - 1]];
  const plot = { width: width - MARGIN.left - MARGIN.right, height: HEIGHT - MARGIN.top - MARGIN.bottom };
  const x = (i: number) => MARGIN.left + (last > 0 ? (i / last) * plot.width : plot.width / 2);
  const y = (value: number) => MARGIN.top + ((high - value) / (high - low)) * plot.height;

  const labelEvery = [1, 2, 5, 10, 20, 50].find((n) => (years.length / n) * 48 <= plot.width) ?? 100;
  const selectedIndex = selected === null ? -1 : years.indexOf(selected);
  const active = pointed === undefined ? ownPointed : pointed;
  const setActive = (i: number | null) => (onPoint ?? setOwnPointed)(i === null ? null : years[i]);
  // A new run can be shorter than the one the pointer was over.
  const shown = active === null ? null : Math.max(0, Math.min(active - first, last));
  /** The line's value in a year, by index; undefined after its last. */
  const valueOf = ({ rows, field }: Line, i: number) => (i < rows.length ? (rows[i][field] ?? 0) : undefined);

  const rowAt = (event: MouseEvent<SVGSVGElement>) => {
    const left = event.currentTarget.getBoundingClientRect().left;
    const i = Math.round(((event.clientX - left - MARGIN.left) / plot.width) * last);
    return Math.max(0, Math.min(last, i));
  };
  const onKeyDown = (event: KeyboardEvent) => {
    const from = shown ?? (selectedIndex >= 0 ? selectedIndex : 0);
    const to = { ArrowLeft: from - 1, ArrowRight: from + 1, Home: 0, End: last }[event.key];
    if (to !== undefined) setActive(Math.max(0, Math.min(last, to)));
    else if (event.key === "Enter" || event.key === " ") onSelect(years[from]);
    else return;
    event.preventDefault();
  };

  const described = shown ?? (selectedIndex >= 0 ? selectedIndex : last);
  const amount = (line: Line, i: number) => {
    const value = valueOf(line, i);
    return value === undefined ? "–" : money(value, currency);
  };
  const text = `${years[described]}: ${lines.map((line) => `${line.label} ${amount(line, described)}`).join(", ")}`;

  return (
    <figure className="card chart">
      <figcaption>
        <h2>{title}</h2>
        {lines.length > 1 && (
          <ul className="legend">
            {lines.map(({ label, slot }) => (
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
        aria-valuemin={first}
        aria-valuemax={years[last]}
        aria-valuenow={years[described]}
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
          onClick={(event) => onSelect(years[rowAt(event)])}
        >
          {ticks.map((tick) => (
            <g key={tick}>
              <line className={tick === 0 ? "axis" : "grid"} x1={MARGIN.left} x2={width - MARGIN.right} y1={y(tick)} y2={y(tick)} />
              <text x={MARGIN.left - 8} y={y(tick)} dy="0.32em" textAnchor="end">
                {compactMoney(tick, currency)}
              </text>
            </g>
          ))}
          {years.map(
            (year, i) =>
              year % labelEvery === 0 && (
                <text key={year} x={x(i)} y={HEIGHT - 6} textAnchor="middle">
                  {year}
                </text>
              ),
          )}
          {selectedIndex >= 0 && (
            <line className="selected" x1={x(selectedIndex)} x2={x(selectedIndex)} y1={MARGIN.top} y2={y(low)} />
          )}
          {shown !== null && <line className="crosshair" x1={x(shown)} x2={x(shown)} y1={MARGIN.top} y2={y(low)} />}
          {lines.map((line) => {
            const dot = shown ?? line.rows.length - 1;
            const value = valueOf(line, dot);
            return (
              <g key={line.label} style={{ color: `var(--series-${line.slot})` }}>
                <polyline
                  className={line.slot === 0 ? "line before" : "line"}
                  points={line.rows.map((row, i) => `${x(i)},${y(row[line.field] ?? 0)}`).join(" ")}
                />
                {value !== undefined && <circle className="dot" cx={x(dot)} cy={y(value)} r={4} />}
              </g>
            );
          })}
          <rect x={0} y={0} width={width} height={HEIGHT} fill="transparent" />
        </svg>
        {shown !== null && (
          <div className="tooltip" style={x(shown) > width / 2 ? { right: width - x(shown) + 12 } : { left: x(shown) + 12 }}>
            <strong>{years[shown]}</strong>
            {lines.map((line) => (
              <div key={line.label}>
                <LineKey slot={line.slot} />
                <b>{amount(line, shown)}</b> {line.label}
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
