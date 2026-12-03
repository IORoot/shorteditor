import { Button } from '../../../shared/components/ui/Button';

export interface ReplaceConfirmProps {
  /** What the server says the run would do, with the channel count. */
  message: string;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

/** Asked before a run or an approval that would replace the video on the card's queued Postiz posts. */
export function ReplaceConfirm({ message, busy, onConfirm, onCancel }: ReplaceConfirmProps) {
  return (
    <dialog open aria-label="Replace the video in Postiz?" className="modal modal-open" onClick={(event) => { if (!busy && event.target === event.currentTarget) onCancel(); }}>
      <div className="modal-box flex w-[480px] max-w-full flex-col gap-5 rounded-3xl bg-surface p-7">
        <h2 className="text-h3 font-semibold">Replace the video in Postiz?</h2>
        <p className="break-words text-small text-text-2">{message}.</p>
        <div className="flex justify-end gap-2.5 border-t border-fill-2 pt-4">
          <Button disabled={busy} onClick={onCancel}>Cancel</Button>
          <Button variant="primary" disabled={busy} onClick={onConfirm}>Replace in Postiz</Button>
        </div>
      </div>
    </dialog>
  );
}
