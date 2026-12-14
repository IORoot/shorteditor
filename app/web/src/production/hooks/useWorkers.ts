import { useCallback, useEffect, useState } from 'react';
import { workersApi, type WorkerRecord, type WorkersApi } from '../../shared/lib/workersApi';
import type { WorkersState } from '../features/board/WorkersContext';

/** How often the workers are reloaded, so a waiting card's last check time stays fresh. */
const REFRESH_MS = 10000;

/** Loads the workers and keeps them fresh. A failed load keeps the last list. */
export function useWorkers(client: Pick<WorkersApi, 'list' | 'check'> = workersApi, refreshMs = REFRESH_MS): WorkersState {
  const [workers, setWorkers] = useState<WorkerRecord[]>([]);
  const [checking, setChecking] = useState<string | null>(null);

  const load = useCallback(() => client.list().then(setWorkers).catch(() => undefined), [client]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), refreshMs);
    return () => clearInterval(timer);
  }, [load, refreshMs]);

  const checkNow = useCallback(
    async (workerId: string) => {
      setChecking(workerId);
      try {
        await client.check(workerId);
      } catch {
        // the reload below shows the worker still away, so the card keeps waiting
      } finally {
        setChecking(null);
        await load();
      }
    },
    [client, load],
  );

  return { workers, checkNow, checking };
}
