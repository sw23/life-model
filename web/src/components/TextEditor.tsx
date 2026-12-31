import { useEffect, useRef, useState } from "react";
import type { Engine, Finding } from "../engine/types";
import type { Household } from "../household/types";
import { noAutofill } from "./fields";
import { Findings } from "./Findings";

interface Props {
  engine: Engine;
  text: string;
  onApply(household: Household): void;
  onClose(): void;
}

/** The whole household as YAML, for everything the form does not cover. */
export function TextEditor({ engine, text, onApply, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState(text);
  const [findings, setFindings] = useState<Finding[]>([]);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const apply = async () => {
    try {
      const { household, findings } = await engine.parse(draft);
      if (household) onApply(household);
      else setFindings(findings);
    } catch (error) {
      setFindings([{ level: "error", path: "", message: (error as Error).message, fix: null, code: "text" }]);
    }
  };
  return (
    <dialog ref={dialog} onClose={onClose} aria-label="Household as text">
      <p>
        Every field is described in the{" "}
        <a href="https://life-model.readthedocs.io/en/latest/household-spec.html" target="_blank" rel="noreferrer">
          household reference
        </a>
        .
      </p>
      <textarea
        aria-label="Household YAML"
        {...noAutofill}
        spellCheck={false}
        value={draft}
        onChange={({ target }) => setDraft(target.value)}
      />
      <Findings findings={findings} />
      <div className="buttons">
        <button type="button" onClick={onClose}>
          Cancel
        </button>
        <button type="button" className="primary" onClick={apply}>
          Apply
        </button>
      </div>
    </dialog>
  );
}
