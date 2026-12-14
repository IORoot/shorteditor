import { createContext } from 'react';
import type { WorkerRecord } from '../../../shared/lib/workersApi';

/** The workers, and Check now, for the cards that wait for one. Provided by the board and batch pages. */
export interface WorkersState {
  workers: WorkerRecord[];
  /** Checks one worker now, then reloads the workers. */
  checkNow: (workerId: string) => Promise<void>;
  /** The worker being checked right now, or null. */
  checking: string | null;
}

export const NO_WORKERS: WorkersState = { workers: [], checkNow: async () => undefined, checking: null };

export const WorkersContext = createContext<WorkersState>(NO_WORKERS);
