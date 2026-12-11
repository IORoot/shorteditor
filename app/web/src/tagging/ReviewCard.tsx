import { useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import { confidenceText } from './lib/format';
import { reviewCursor } from './lib/api';
import type { ReviewItem, ReviewPage, TaggingApi } from './lib/api';

export interface ReviewCardProps {
  api: Pick<TaggingApi, 'reviewQueue' | 'approveReview' | 'rejectReview' | 'approveAllReview' | 'rejectAllReview'>;
  /** Goes up each time a file has been tagged, so the queue is read again. */
  taggedRevision: number;
  /** Called after the queue changed, so the Files card can be read again. */
  onChanged: () => void;
}

const tagCount = (n: number) => `${n} ${n === 1 ? 'tag' : 'tags'}`;
const keyOf = (item: ReviewItem) => reviewCursor(item);

interface RejectAllDialogProps {
  total: number;
  busy: boolean;
  onConfirm: () => void;
  onClose: () => void;
}

function RejectAllDialog({ total, busy, onConfirm, onClose }: RejectAllDialogProps) {
  return (
    <dialog open aria-label="Reject all queued tags" className="modal modal-open" onClick={(event) => { if (!busy && event.target === event.currentTarget) onClose(); }}>
      <div className="modal-box flex w-[480px] max-w-full flex-col gap-5 rounded-3xl bg-surface p-7">
        <h2 className="text-h3 font-semibold">Reject all queued tags?</h2>
        <p className="text-small text-text-2">This removes all {tagCount(total)} waiting for review. Tags already applied stay. This can’t be undone.</p>
        <div className="flex justify-end gap-2.5">
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="danger" disabled={busy} onClick={onConfirm}>{busy ? 'Rejecting…' : 'Reject all tags'}</Button>
        </div>
      </div>
    </dialog>
  );
}

export function ReviewCard({ api, taggedRevision, onChanged }: ReviewCardProps) {
  const first = useLoad(() => api.reviewQueue(), [api, taggedRevision]);
  const firstPage: ReviewPage | null = first.state.status === 'ready' ? first.state.data : null;
  // Pages after the first, and what was approved or rejected since, are kept with the first page they follow, so reading it again drops them.
  const [later, setLater] = useState<{ after: ReviewPage; items: ReviewItem[]; hasMore: boolean } | null>(null);
  const [done, setDone] = useState<{ after: ReviewPage; gone: string[]; total: number } | null>(null);
  const acting = useAction();
  const loadingMore = useAction();
  const [confirming, setConfirming] = useState(false);

  const extra = later !== null && later.after === firstPage ? later : null;
  const changes = done !== null && done.after === firstPage ? done : null;
  const loaded = firstPage ? [...firstPage.items, ...(extra?.items ?? [])] : [];
  const items = loaded.filter((item) => !changes?.gone.includes(keyOf(item)));
  const total = changes?.total ?? firstPage?.total ?? 0;
  const hasMore = extra ? extra.hasMore : (firstPage?.hasMore ?? false);
  const busy = acting.busy || loadingMore.busy;

  const decide = async (item: ReviewItem, action: 'approve' | 'reject') => {
    if (!firstPage) return;
    let result: { total: number } | null = null;
    const ok = await acting.run(async () => { result = await (action === 'approve' ? api.approveReview : api.rejectReview)(item.fileId, item.tagId); });
    if (ok && result) {
      const { total: remaining } = result;
      setDone({ after: firstPage, gone: [...(changes?.gone ?? []), keyOf(item)], total: remaining });
      onChanged();
    }
  };

  const decideAll = async (action: 'approve' | 'reject') => {
    const ok = await acting.run(async () => { await (action === 'approve' ? api.approveAllReview() : api.rejectAllReview()); });
    setConfirming(false);
    if (ok) {
      first.reload();
      onChanged();
    }
  };

  const loadMore = async () => {
    if (!firstPage || loaded.length === 0) return;
    const before = reviewCursor(loaded[loaded.length - 1]);
    await loadingMore.run(async () => {
      const page = await api.reviewQueue({ before });
      setLater({ after: firstPage, items: [...(extra?.items ?? []), ...page.items], hasMore: page.hasMore });
    });
  };

  return (
    <SectionCard title="Review" description="Tags the model was less sure of than the threshold. Approve a tag to apply it to its file, or reject it to drop it.">
      <div className="flex flex-col gap-4">
        {first.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
        {first.state.status === 'error' ? <p role="alert" className="text-small text-bad">Could not read the review queue</p> : null}
        {firstPage && total === 0 && items.length === 0 ? <p className="text-small text-text-3">Nothing is waiting for review. Tags below the threshold will appear here.</p> : null}
        {firstPage && (total > 0 || items.length > 0) ? (
          <>
            <div className="flex items-center justify-between gap-3">
              <p role="status" className="text-small font-semibold">{tagCount(total)} waiting for review</p>
              <div className="flex items-center gap-2">
                <Button disabled={busy} onClick={() => void decideAll('approve')}>Approve all</Button>
                <Button variant="danger" disabled={busy} onClick={() => setConfirming(true)}>Reject all</Button>
              </div>
            </div>
            <ul aria-label="Review queue" className="flex flex-col gap-1">
              {items.map((item) => (
                <li key={keyOf(item)} className="flex items-center justify-between gap-3 rounded-lg bg-fill-2 px-3 py-2">
                  <span className="truncate font-mono text-small font-semibold" title={item.filePath}>{item.fileName}</span>
                  <div className="flex shrink-0 items-center gap-2">
                    <span className="rounded-full border border-dashed border-text-3 px-2 py-0.5 font-mono text-caption">{item.tagName} {confidenceText(item.confidence)}</span>
                    <Button disabled={busy} aria-label={`Approve ${item.tagName} on ${item.fileName}`} onClick={() => void decide(item, 'approve')}>Approve</Button>
                    <Button variant="ghost" disabled={busy} aria-label={`Reject ${item.tagName} on ${item.fileName}`} onClick={() => void decide(item, 'reject')}>Reject</Button>
                  </div>
                </li>
              ))}
            </ul>
          </>
        ) : null}
        {acting.error ? <p role="alert" className="text-small text-bad">{acting.error}</p> : null}
        {loadingMore.error ? <p role="alert" className="text-small text-bad">{loadingMore.error}</p> : null}
        {hasMore ? <Button disabled={busy} onClick={() => void loadMore()}>{loadingMore.busy ? 'Loading…' : 'Load more tags'}</Button> : null}
      </div>
      {confirming ? <RejectAllDialog total={total} busy={acting.busy} onConfirm={() => void decideAll('reject')} onClose={() => setConfirming(false)} /> : null}
    </SectionCard>
  );
}
