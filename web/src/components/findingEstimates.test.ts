import { expect, it } from "vitest";
import type { Finding } from "../engine/types";
import { textOf } from "./findingText";

it("has words for what is wrong with last year's tax return", () => {
  const finding = (code: string): Finding => ({ level: "error", path: "people[0].tax_history.us.returns[0]", message: "Raw text", fix: "raw fix", code });
  for (const code of ["after_the_start", "joint_return_differs", "safe_harbor_without_return"]) {
    const { message, advice, path } = textOf(finding(code));
    expect(`${message} ${advice}`, code).not.toMatch(/raw|\w_\w|\[\d/i);
    expect(advice, code).toBeTruthy();
    expect(path, code).toBe("");
  }
});
