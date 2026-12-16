import { Button } from './Button';

export interface ConfirmDialogProps {
  title: string;
  body: string;
  confirmLabel: string;
  busy: boolean;
  error: string | null;
  onConfirm: () => void;
  onClose: () => void;
}

/** Asks before something is deleted. Nothing is deleted until the confirm button is pressed. */
export function ConfirmDialog({ title, body, confirmLabel, busy, error, onConfirm, onClose }: ConfirmDialogProps) {
  return (
    <dialog open aria-label={title} className="modal modal-open" onClick={(event) => { if (!busy && event.target === event.currentTarget) onClose(); }}>
      <div className="modal-box flex w-[480px] max-w-full flex-col gap-5 rounded-3xl bg-surface p-7">
        <h2 className="text-h3 font-semibold">{title}</h2>
        <p className="text-small text-text-2">{body}</p>
        {error ? <p role="alert" className="rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{error}</p> : null}
        <div className="flex justify-end gap-2.5">
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="danger" disabled={busy} onClick={onConfirm}>{busy ? 'Working…' : confirmLabel}</Button>
        </div>
      </div>
    </dialog>
  );
}
