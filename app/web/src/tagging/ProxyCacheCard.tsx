import { useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import { formatBytes } from '../shared/lib/format';
import type { ProxyCacheStats, TaggingApi } from './lib/api';

export interface ProxyCacheCardProps {
  api: Pick<TaggingApi, 'proxyCache' | 'clearProxyCache'>;
  /** Goes up each time something that can add or remove proxies has happened (a file tagged, a review decision), so the count is read again. */
  revision: number;
}

const proxyCount = (n: number) => `${n} ${n === 1 ? 'proxy' : 'proxies'}`;

interface ClearDialogProps {
  count: number;
  busy: boolean;
  onConfirm: () => void;
  onClose: () => void;
}

function ClearDialog({ count, busy, onConfirm, onClose }: ClearDialogProps) {
  return (
    <dialog open aria-label="Clear proxy cache" className="modal modal-open" onClick={(event) => { if (!busy && event.target === event.currentTarget) onClose(); }}>
      <div className="modal-box flex w-[480px] max-w-full flex-col gap-5 rounded-3xl bg-surface p-7">
        <h2 className="text-h3 font-semibold">Clear the proxy cache?</h2>
        <p className="text-small text-text-2">This removes {proxyCount(count)} made for tagging. The videos themselves are not touched, and a proxy is made again when it is needed.</p>
        <div className="flex justify-end gap-2.5">
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="danger" disabled={busy} onClick={onConfirm}>{busy ? 'Clearing…' : 'Clear proxies'}</Button>
        </div>
      </div>
    </dialog>
  );
}

export function ProxyCacheCard({ api, revision }: ProxyCacheCardProps) {
  const stats = useLoad(() => api.proxyCache(), [api, revision]);
  const clearing = useAction();
  const [confirming, setConfirming] = useState(false);

  const clear = async () => {
    const ok = await clearing.run(() => api.clearProxyCache());
    setConfirming(false);
    if (ok) stats.reload();
  };

  // Keep the last answer on screen while a newer one loads, so the card does not flicker back to "Loading…" at each revision.
  const [shown, setShown] = useState<ProxyCacheStats | null>(null);
  if (stats.state.status === 'ready' && stats.state.data !== shown) setShown(stats.state.data);
  const data = stats.state.status === 'error' ? null : shown;
  const count = data?.count ?? 0;
  return (
    <SectionCard title="Proxy cache" description="Low-resolution copies of videos, made for tagging with a proxy. They are kept in the app’s own data folder, never beside your videos, and each is removed once its file has nothing waiting for review.">
      <div className="flex items-center justify-between gap-3">
        <p role="status" className="text-small text-text-2">
          {stats.state.status === 'error' ? 'Could not read the proxy cache' : null}
          {stats.state.status !== 'error' && data === null ? 'Loading…' : null}
          {data !== null ? (data.count === 0 ? 'No proxies kept.' : `${proxyCount(data.count)}, ${formatBytes(data.bytes)}`) : null}
        </p>
        <Button disabled={clearing.busy || count === 0} onClick={() => setConfirming(true)}>Clear proxy cache</Button>
      </div>
      {clearing.error ? <p role="alert" className="mt-2 text-small text-bad">{clearing.error}</p> : null}
      {confirming ? <ClearDialog count={count} busy={clearing.busy} onConfirm={() => void clear()} onClose={() => setConfirming(false)} /> : null}
    </SectionCard>
  );
}
