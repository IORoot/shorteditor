import { HttpClient } from './http';

const BASE = '/api/production/workers';

export type WorkerKind = 'local' | 'ssh';

/** The cards-at-once limit for a worker: the server accepts MIN to MAX, and a new worker starts at DEFAULT. */
export const MIN_CONCURRENCY = 1;
export const DEFAULT_CONCURRENCY = 2;
export const MAX_CONCURRENCY = 10;

/** Where a worker keeps process-on-worker copies unless its settings say otherwise. */
export const DEFAULT_WORK_FOLDER = '/tmp/short-editor-process';

/** A worker as the Workers API returns it. It holds no key material. */
/** The "Run on" and source choice that uses the Settings order, ending on this computer. */
export const FALLBACK_ID = 'fallback';
export const FALLBACK_LABEL = 'Fallback order';

export interface WorkerRecord {
  id: string;
  name: string;
  kind: WorkerKind;
  /** Tried in this order. */
  addresses: string[];
  sshUser: string;
  port: number;
  ffmpegPath: string;
  ffprobePath: string;
  /** How many process-on-worker cards run on this worker at once. */
  concurrency: number;
  /** The folder on the worker where process-on-worker cards copy their clips and render. */
  workFolder: string;
  /** The order "Any" tries the SSH workers in. */
  position: number;
  /** The address that last answered, or null. */
  lastAddress: string | null;
  lastCheckedAt: string | null;
  /** ok, unreachable, key_refused, host_key_changed, program_not_found or work_folder_unusable, or null when never checked. */
  lastCheckResult: string | null;
}

export interface WorkerSettings {
  name: string;
  addresses: string[];
  sshUser: string;
  port: number;
  ffmpegPath: string;
  ffprobePath: string;
  concurrency: number;
  /** Blank saves DEFAULT_WORK_FOLDER. */
  workFolder: string;
}

export interface WorkerCheck {
  result: string;
  /** What the check found, in words. */
  message: string;
  /** The address that answered, when one did. */
  address: string | null;
  checkedAt: string;
}

export class WorkersApi extends HttpClient {
  list(): Promise<WorkerRecord[]> {
    return this.request<WorkerRecord[]>(BASE);
  }

  add(settings: WorkerSettings): Promise<WorkerRecord> {
    return this.send<WorkerRecord>(BASE, 'POST', settings);
  }

  update(workerId: string, settings: WorkerSettings): Promise<WorkerRecord> {
    return this.send<WorkerRecord>(`${BASE}/${workerId}`, 'PUT', settings);
  }

  /** The SSH workers' ids, in the order "Any" should try them. */
  reorder(ids: string[]): Promise<WorkerRecord[]> {
    return this.send<WorkerRecord[]>(`${BASE}/order`, 'PUT', { ids });
  }

  removeWorker(workerId: string): Promise<void> {
    return this.remove(`${BASE}/${workerId}`);
  }

  /** Test connection, and Check now on a waiting card. Logs in, runs FFmpeg and records the result. */
  check(workerId: string): Promise<WorkerCheck> {
    return this.request<WorkerCheck>(`${BASE}/${workerId}/check`, { method: 'POST' });
  }
}

export const workersApi = new WorkersApi();
