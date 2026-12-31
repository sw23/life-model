/** No minus sign before an amount that rounds to zero. */
const signDisplay = "negative";

export function money(value: number, currency = "USD"): string {
  return value.toLocaleString("en-US", { style: "currency", currency, signDisplay, maximumFractionDigits: 0 });
}

/** $1.2M, for figures and axes. */
export function compactMoney(value: number, currency = "USD"): string {
  return value.toLocaleString("en-US", {
    style: "currency",
    currency,
    signDisplay,
    notation: "compact",
    maximumFractionDigits: Math.abs(value) < 1000 ? 0 : 1,
    minimumFractionDigits: 0,
  });
}

/** 2030, 2031, 2032, 2040 becomes "2030–2032, 2040". */
export function yearRanges(years: number[]): string {
  const ranges: [number, number][] = [];
  for (const year of years) {
    const last = ranges.at(-1);
    if (last && year === last[1] + 1) last[1] = year;
    else ranges.push([year, year]);
  }
  return ranges.map(([from, to]) => (from === to ? `${from}` : `${from}–${to}`)).join(", ");
}

/** About `count` round values that cover min to max, zero included. A sliver past the last one does not add another. */
export function niceTicks(min: number, max: number, count = 4): number[] {
  const low = Math.min(0, min);
  const high = Math.max(0, max);
  if (high === low) return [0, 1];
  const rough = (high - low) / count;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough) ?? rough;
  const first = Math.floor(low / step + 0.02);
  const last = Math.ceil(high / step - 0.02);
  return Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step);
}
