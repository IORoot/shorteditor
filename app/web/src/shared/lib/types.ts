export type Tone = 'ok' | 'warn' | 'bad' | 'info' | 'neutral' | 'indigo' | 'teal' | 'violet' | 'orange';

export interface BrowseEntry {
  name: string;
  path: string;
  /** True for a video file in the videos mode of the browser; false for a folder. Always sent. */
  isFile: boolean;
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
