import { useEffect, useRef, useState } from "react";
import type { Engine, RunOutcome } from "../engine/types";

interface Props {
  /** Null until the simulator has run the household. */
  engine: Engine | null;
  /** The run on screen: a new one is explained again. */
  outcome: RunOutcome;
  year: number;
  years: [number, number];
  /** Whether the page also shows the household as it was before, which this is not about. */
  comparing: boolean;
  onSelect(year: number | null): void;
}

export function YearDetail({ engine, outcome, year, years, comparing, onSelect }: Props) {
  const [text, setText] = useState("");
  const section = useRef<HTMLElement>(null);
  // The charts can fill the window, which would hide that a click on one opened this.
  useEffect(() => {
    // In braces: some browsers return a promise, which React would take for a cleanup function.
    section.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, []);
  useEffect(() => {
    if (!engine) return setText("The details appear here once the simulator has started.");
    let current = true;
    engine.explain(year).then(
      (explanation) => current && setText(explanation),
      (error: Error) => current && setText(error.message),
    );
    return () => {
      current = false;
    };
  }, [engine, outcome, year]);
  return (
    <section ref={section} className="card detail" aria-label={`What happened in ${year}`}>
      <header>
        <h2>
          What happened in {year}
          {comparing && ", now"}
        </h2>
        <button type="button" disabled={year <= years[0]} onClick={() => onSelect(year - 1)}>
          ← {year - 1}
        </button>
        <button type="button" disabled={year >= years[1]} onClick={() => onSelect(year + 1)}>
          {year + 1} →
        </button>
        <button type="button" onClick={() => onSelect(null)}>
          Close
        </button>
      </header>
      <Explanation text={text} />
    </section>
  );
}

/** The markdown life-model writes for a year: headings, one level of bullets, and paragraphs. */
function Explanation({ text }: { text: string }) {
  const blocks: { tag: "h3" | "h4" | "p" | "ul"; lines: string[] }[] = [];
  for (const line of text.split("\n")) {
    if (line.startsWith("- ")) {
      const last = blocks.at(-1);
      if (last?.tag === "ul") last.lines.push(line.slice(2));
      else blocks.push({ tag: "ul", lines: [line.slice(2)] });
    } else if (line.startsWith("### ")) blocks.push({ tag: "h4", lines: [line.slice(4)] });
    else if (line.startsWith("## ")) blocks.push({ tag: "h3", lines: [line.slice(3)] });
    else if (line.trim() && !line.startsWith("# ")) blocks.push({ tag: "p", lines: [line] });
  }
  return blocks.map(({ tag: Tag, lines }, i) => (
    <Tag key={i}>{Tag === "ul" ? lines.map((line, j) => <li key={j}>{line}</li>) : lines[0]}</Tag>
  ));
}
