import { HttpClient } from '../../shared/lib/http';

const BASE = '/api/tagging';

/** A folder on the Tagging tab's list. */
export interface TaggingFolder {
  id: number;
  path: string;
}

export class TaggingApi extends HttpClient {
  folders(): Promise<TaggingFolder[]> {
    return this.request<TaggingFolder[]>(`${BASE}/folders`);
  }

  addFolder(path: string): Promise<TaggingFolder> {
    return this.send<TaggingFolder>(`${BASE}/folders`, 'POST', { path });
  }

  removeFolder(id: number): Promise<void> {
    return this.remove(`${BASE}/folders/${id}`);
  }
}

export const taggingApi = new TaggingApi();
