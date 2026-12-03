export type Tone = 'ok' | 'warn' | 'bad' | 'info' | 'neutral' | 'indigo' | 'teal' | 'violet' | 'orange';

export interface BrowseEntry {
  name: string;
  path: string;
}

export interface BrowseResult {
  path: string;
  parent: string | null;
  entries: BrowseEntry[];
}
