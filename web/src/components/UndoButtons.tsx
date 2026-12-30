interface Props {
  canUndo: boolean;
  canRedo: boolean;
  onUndo(): void;
  onRedo(): void;
}

const isMac = /Mac|iPhone|iPad/.test(navigator.userAgent);

export function UndoButtons({ canUndo, canRedo, onUndo, onRedo }: Props) {
  return (
    <span className="undo">
      <button type="button" aria-label="Undo" title={isMac ? "Undo (⌘Z)" : "Undo (Ctrl+Z)"} disabled={!canUndo} onClick={onUndo}>
        <Arrow />
      </button>
      <button type="button" aria-label="Redo" title={isMac ? "Redo (⇧⌘Z)" : "Redo (Ctrl+Y)"} disabled={!canRedo} onClick={onRedo}>
        <Arrow flipped />
      </button>
    </span>
  );
}

function Arrow({ flipped }: { flipped?: boolean }) {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true" transform={flipped ? "scale(-1 1)" : undefined}>
      <path d="M6.5 3 3 6.5 6.5 10M3.5 6.5H11a4 4 0 0 1 0 8H7" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
