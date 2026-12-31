// @ts-expect-error: the types of Node are not installed.
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const styles: string = readFileSync(new URL("styles.css", import.meta.url), "utf8");

/** The two colors of a variable in styles.css, light and dark. */
function colors(name: string): string[] {
  const [, light, dark] = styles.match(new RegExp(`--${name}: light-dark\\((#\\w{6}), (#\\w{6})\\)`)) ?? [];
  return [light, dark];
}

/** WCAG 2's relative luminance of #rrggbb. */
function luminance(color: string): number {
  const [r, g, b] = [1, 3, 5].map((at) => {
    const part = Number.parseInt(color.slice(at, at + 2), 16) / 255;
    return part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(one: string, other: string): number {
  const [low, high] = [luminance(one), luminance(other)].sort((a, b) => a - b);
  return (high + 0.05) / (low + 0.05);
}

it.each([
  ...["ink", "ink-2", "accent", "critical"].flatMap((text) => [["surface", text, 4.5], ["page", text, 4.5]] as const),
  ...[0, 1, 2, 3, 4, 5].map((slot) => ["surface", `series-${slot}`, 3] as const),
])("on the %s, %s has a contrast of WCAG AA in both themes", (behind, name, least) => {
  colors(name).forEach((color, theme) => expect(contrast(color, colors(behind)[theme])).toBeGreaterThanOrEqual(least));
});
