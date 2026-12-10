import { HttpClient } from '../../shared/lib/http';

const BASE = '/api/tagging';

/** A folder on the Tagging tab's list. */
export interface TaggingFolder {
  id: number;
  path: string;
  /** Files registered from this folder that have not been tagged yet. */
  pendingCount: number;
}

/** What a scan of a folder found. */
export interface ScanResult {
  new: number;
  moved: number;
  alreadyKnown: number;
  /** Second paths with the same contents as a file already registered; only the first is kept. */
  duplicateCopies: number;
  unreadable: number;
}

export class TaggingApi extends HttpClient {
  folders(): Promise<TaggingFolder[]> {
    return this.request<TaggingFolder[]>(`${BASE}/folders`);
  }

  addFolder(path: string): Promise<TaggingFolder> {
    return this.send<TaggingFolder>(`${BASE}/folders`, 'POST', { path });
  }

  scanFolder(id: number): Promise<ScanResult> {
    return this.send<ScanResult>(`${BASE}/folders/${id}/scan`, 'POST', {});
  }

  removeFolder(id: number): Promise<void> {
    return this.remove(`${BASE}/folders/${id}`);
  }
}

export const taggingApi = new TaggingApi();
