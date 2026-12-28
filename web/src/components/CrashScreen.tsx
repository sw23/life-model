import { Component, type ReactNode } from "react";
import { discardSaved, savedText } from "../household/storage";

/** Shown if the page itself fails. The household is saved, so a reload alone could fail the same way. */
export class CrashScreen extends Component<{ children: ReactNode }, { error: Error | null }> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (!this.state.error) return this.props.children;
    const saved = savedText();
    return (
      <main className="crash">
        <section className="card problem" role="alert">
          <h2>⚠ Something went wrong on this page</h2>
          <p>{this.state.error.message}</p>
          {saved && (
            <p>
              <a href={`data:application/json;charset=utf-8,${encodeURIComponent(saved)}`} download="household.json">
                Save your household to a file
              </a>{" "}
              before starting over.
            </p>
          )}
          <div className="buttons">
            <button type="button" onClick={() => location.reload()}>
              Reload
            </button>
            <button
              type="button"
              onClick={() => {
                discardSaved();
                location.reload();
              }}
            >
              Start over
            </button>
          </div>
        </section>
      </main>
    );
  }
}
