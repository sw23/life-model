/** The numbers in the form's fields, as text. */

/**
 * Commas that group thousands, as in 1,234,567.89. A group can have more than three digits, as when a zero is typed after
 * 10,000: no amount of money has that many decimals.
 */
const GROUPED = /^[-+]?[1-9]\d*(,\d{3,})+(\.\d*)?$/;

/**
 * The number that `text` gives; null when it gives none. An amount of money can have commas between its thousands. Any
 * other comma may stand for a decimal point, as in 6,5, so it makes the text no number.
 */
export function readNumber(text: string, money = false): number | null {
  const bare = text.replace(/[%\s\p{Sc}]/gu, "");
  const digits = money && GROUPED.test(bare) ? bare.replaceAll(",", "") : bare;
  return digits !== "" && Number.isFinite(Number(digits)) ? Number(digits) : null;
}

/** An amount of money to the cent, with commas between its thousands; any other number just as it is stored. */
export function showNumber(value: number | undefined, money = false): string {
  if (value === undefined) return "";
  return money ? value.toLocaleString("en-US", { maximumFractionDigits: 2 }) : String(value);
}
