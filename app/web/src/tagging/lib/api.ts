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

/** A tag on the controlled tag list. Names are in the stored form (lowercase, hyphens for spaces). */
export interface Tag {
  id: number;
  name: string;
  /** Other wordings that will rewrite to this tag. They are never put on files themselves. */
  aliases: string[];
  /** Whether the AI model is offered this tag when it tags a file. */
  offered: boolean;
}

export interface TagList {
  tags: Tag[];
  /** Goes up by one each time a change could alter what the model is asked or how its answers are rewritten. */
  vocabularyVersion: number;
}

export interface TagChange {
  name?: string;
  offered?: boolean;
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

  /** The tags, or with search text only those whose name or an alias contains it. */
  tags(search = ''): Promise<TagList> {
    return this.request<TagList>(search === '' ? `${BASE}/tags` : `${BASE}/tags?search=${encodeURIComponent(search)}`);
  }

  addTag(name: string): Promise<Tag> {
    return this.send<Tag>(`${BASE}/tags`, 'POST', { name });
  }

  changeTag(id: number, change: TagChange): Promise<Tag> {
    return this.send<Tag>(`${BASE}/tags/${id}`, 'PATCH', change);
  }

  addAlias(id: number, alias: string): Promise<Tag> {
    return this.send<Tag>(`${BASE}/tags/${id}/aliases`, 'POST', { alias });
  }

  removeAlias(id: number, alias: string): Promise<Tag> {
    return this.request<Tag>(`${BASE}/tags/${id}/aliases/${encodeURIComponent(alias)}`, { method: 'DELETE' });
  }
}

export const taggingApi = new TaggingApi();
