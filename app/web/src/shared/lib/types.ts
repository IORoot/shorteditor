export type Tone = 'ok' | 'warn' | 'bad' | 'info';

export interface BrowseEntry {
  name: string;
  path: string;
}

export interface BrowseResult {
  path: string;
  parent: string | null;
  entries: BrowseEntry[];
}

export interface StageStep {
  key: string;
  settings: Record<string, unknown>;
  enabled: boolean;
}

export interface StageInfo {
  key: string;
  title: string;
  description: string;
  transitions: Record<string, string>;
  position: string;
  settingsSchema: Record<string, unknown>;
}
