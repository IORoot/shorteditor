import { type DownloadedFile, HttpClient } from '../../shared/lib/http';
import type { BrowseResult } from '../../shared/lib/types';

const BASE = '/api/settings';

/** The URL that streams a video the AI test modal picked from the NAS. The server serves only videos inside its allowed folders. */
export function aiTestVideoUrl(path: string): string {
  return `/api/production/ai-tests/video?path=${encodeURIComponent(path)}`;
}

export interface AiKeyState {
  keySet: boolean;
  keyHint: string | null;
  /** The OpenRouter model the AI stages ask. */
  model: string;
}

/** One check of the AI connection test. error is the text to show when passed is false. */
export interface AiCheck {
  passed: boolean;
  error: string | null;
}

/** The result of Test connection: the key, the model, and the input types the model reports. Sends no frames or video. */
export interface AiConnection {
  keyAccepted: AiCheck;
  modelExists: AiCheck;
  /** Empty when the model reports none. */
  inputTypes: string[];
}

/** The Detect action settings the AI test modal edits. Each name is the one the Detect stage uses (camelCase of DetectSettings). The prompt is sent separately. */
export interface AiTestSettings {
  sendMode: 'frames' | 'proxy';
  proxyHeight: number;
  proxyCrf: number;
  proxyFps: number;
  chunkSeconds: number;
  chunkOverlap: number;
  framesPerSecond: number;
  paddingBefore: number;
  paddingAfter: number;
  mergeGap: number;
  minAction: number;
  variables: Record<string, string>;
  retryPrompt: string;
  outputLimitRetryPrompt: string;
  noSectionsRetryPrompt: string;
  invalidTimestampPrompt: string;
}

export interface AiTestRequest {
  video: string;
  model: string;
  prompt: string;
  settings: AiTestSettings;
}

/** One model call of a test run, in the AI detect log's shape. responses holds each raw answer and the sections read from it. */
/** One part of a message as the model was sent it: its text, or a description of the media (the data itself is never sent back). */
export type AiTestPart = { type: 'text'; text: string } | { type: 'image' | 'video'; description: string };

/** One message of a request as sent: its text, or the parts of a message that has media. */
export interface AiTestMessage {
  role: string;
  content: string | AiTestPart[];
}

/** One attempt at a model call: the request as sent, and what came back. A failed send has no text, only its error. */
export interface AiTestAttempt {
  text: string | null;
  finish: string | null;
  sections: unknown[] | null;
  request: AiTestMessage[];
  /** The intervals this attempt gave, in clip seconds. */
  intervals: number[][];
  error: string | null;
}

export interface AiTestCall {
  model: string;
  mode: string;
  chunkStart: number;
  chunkEnd: number;
  overlap: number;
  attempt: number;
  error: string | null;
  responses: AiTestAttempt[];
}

/** A model call as the server writes it, in snake case. */
interface AiTestCallWire {
  model: string;
  mode: string;
  chunk_start: number;
  chunk_end: number;
  overlap: number;
  attempt: number;
  error: string | null;
  responses: AiTestAttempt[];
}

interface AiTestResultWire extends Omit<AiTestResult, 'calls'> {
  calls: AiTestCallWire[];
}

export interface AiTestResult {
  video: string;
  duration: number | null;
  /** The proposed clips, as [start, end] in seconds from the start of the video. */
  intervals: number[][];
  calls: AiTestCall[];
  /** The cut points the run used. A test run always sends the clip, so this is always_send. */
  cutPoints: 'use_stored' | 'always_send';
  error: string | null;
}

export interface PostizState {
  /** The saved address, in full form (https://host/api), or null. */
  url: string | null;
  /** A LAN or Tailscale address, used instead of the public one when set. */
  localUrl: string | null;
  keySet: boolean;
  keyHint: string | null;
}

export interface PostizChannel {
  id: string;
  name: string;
  /** The platform, for example instagram. */
  identifier: string;
}

export interface PostizFolder {
  id: string;
  name: string;
}

export interface PostizTest {
  channels: PostizChannel[];
  folders: number;
}

/** Where the SSH key comes from, what it is, and whether a key can be pasted now. Never the key itself. */
export interface SshKeyState {
  /** environment (SHORT_EDITOR_SSH_KEY), file (the ssh_key file in the data folder), pasted (stored encrypted), or none. */
  source: 'environment' | 'file' | 'pasted' | 'none';
  keyType: string | null;
  fingerprint: string | null;
  /** Why the key in use cannot be read, or null. */
  error: string | null;
  /** Why a key cannot be pasted now, or null when it can. */
  pasteBlocked: string | null;
}

/** Whether one SSH worker has a key of its own. Never the key itself. */
export interface WorkerKeyState {
  workerId: string;
  keySet: boolean;
  keyType: string | null;
  fingerprint: string | null;
  /** Why the worker's own key cannot be read, or null. */
  error: string | null;
}

/** The build this server runs, from its Docker image. Both are null for a development build with no image. */
export interface VersionInfo {
  commit: string | null;
  build: number | null;
}

export interface BackupImport {
  /** The copy of the database from before the import, in the backups folder. */
  backupName: string;
}

export class SettingsApi extends HttpClient {
  aiKey(): Promise<AiKeyState> {
    return this.request<AiKeyState>(`${BASE}/ai`);
  }

  /** null leaves the key alone; an empty string removes it. */
  saveAiKey(key: string | null): Promise<AiKeyState> {
    return this.send<AiKeyState>(`${BASE}/ai`, 'PUT', { key });
  }

  /** null leaves the model alone; an empty string goes back to the default model. */
  saveAiModel(model: string | null): Promise<AiKeyState> {
    return this.send<AiKeyState>(`${BASE}/ai`, 'PUT', { model });
  }

  /** Checks the saved key and model with OpenRouter. Sends no frames or video. */
  testAi(): Promise<AiConnection> {
    return this.request<AiConnection>(`${BASE}/ai/test`);
  }

  /** The folders and the .mp4 and .mov files in a folder on the NAS, for the AI test's video picker. */
  browseVideos(path?: string): Promise<BrowseResult> {
    const query = path ? `&path=${encodeURIComponent(path)}` : '';
    return this.request<BrowseResult>(`/api/fs/browse?mode=videos${query}`);
  }

  /** Records the folder of a video the picker chose, so the AI test preview may serve the videos in it. */
  allowVideoFolder(folder: string): Promise<{ folder: string }> {
    return this.send<{ folder: string }>('/api/production/ai-tests/allow', 'POST', { folder });
  }

  /** Runs the Detect action on one whole video. Nothing is written to batches, cards or logs. */
  async aiTestRun(body: AiTestRequest): Promise<AiTestResult> {
    const result = await this.send<AiTestResultWire>('/api/production/ai-tests', 'POST', body);
    return {
      ...result,
      calls: result.calls.map((call) => ({
        model: call.model,
        mode: call.mode,
        chunkStart: call.chunk_start,
        chunkEnd: call.chunk_end,
        overlap: call.overlap,
        attempt: call.attempt,
        error: call.error,
        responses: call.responses,
      })),
    };
  }

  /** The Detect action's settings and their defaults, from the pipeline's stage list. */
  async detectDefaults(): Promise<Record<string, unknown>> {
    const stages = await this.request<{ key: string; settingsSchema: { properties?: Record<string, { default?: unknown }> } }[]>('/api/pipeline/stages');
    const detect = stages.find((stage) => stage.key === 'detect_action');
    if (!detect) throw new Error('The Detect action stage was not found');
    const defaults: Record<string, unknown> = {};
    for (const [name, property] of Object.entries(detect.settingsSchema.properties ?? {})) {
      if ('default' in property) defaults[name] = property.default;
    }
    return defaults;
  }

  sshKey(): Promise<SshKeyState> {
    return this.request<SshKeyState>(`${BASE}/ssh-key`);
  }

  /** Stores a pasted key, encrypted. The key is sent once and is not kept by the page. */
  pasteSshKey(key: string): Promise<SshKeyState> {
    return this.send<SshKeyState>(`${BASE}/ssh-key`, 'PUT', { key });
  }

  removeSshKey(): Promise<SshKeyState> {
    return this.request<SshKeyState>(`${BASE}/ssh-key`, { method: 'DELETE' });
  }

  workerKeys(): Promise<WorkerKeyState[]> {
    return this.request<WorkerKeyState[]>(`${BASE}/ssh-key/workers`);
  }

  /** Stores a key for one worker, encrypted. The key is sent once and is not kept by the page. */
  pasteWorkerKey(workerId: string, key: string): Promise<WorkerKeyState> {
    return this.send<WorkerKeyState>(`${BASE}/ssh-key/workers/${encodeURIComponent(workerId)}`, 'PUT', { key });
  }

  removeWorkerKey(workerId: string): Promise<WorkerKeyState> {
    return this.request<WorkerKeyState>(`${BASE}/ssh-key/workers/${encodeURIComponent(workerId)}`, { method: 'DELETE' });
  }

  version(): Promise<VersionInfo> {
    return this.request<VersionInfo>(`${BASE}/version`);
  }

  postiz(): Promise<PostizState> {
    return this.request<PostizState>(`${BASE}/postiz`);
  }

  /** A missing field is left alone; an empty string removes it. */
  savePostiz(update: { url?: string; localUrl?: string; key?: string }): Promise<PostizState> {
    return this.send<PostizState>(`${BASE}/postiz`, 'PUT', update);
  }

  testPostiz(): Promise<PostizTest> {
    return this.send<PostizTest>(`${BASE}/postiz/test`, 'POST', {});
  }

  postedCount(): Promise<number> {
    return this.request<{ count: number }>(`${BASE}/postiz/posted`).then((row) => row.count);
  }

  forgetPosted(): Promise<number> {
    return this.request<{ count: number }>(`${BASE}/postiz/posted/forget`, { method: 'POST' }).then((row) => row.count);
  }

  postizChannels(): Promise<PostizChannel[]> {
    return this.request<PostizChannel[]>(`${BASE}/postiz/channels`);
  }

  postizFolders(): Promise<PostizFolder[]> {
    return this.request<PostizFolder[]>(`${BASE}/postiz/folders`);
  }

  /** The database with the secret settings removed. */
  /** A copy of the database without the secret settings, with the name the server gave it. */
  exportBackup(): Promise<DownloadedFile> {
    return this.file(`${BASE}/backup/export`);
  }

  /** Replaces the database with the file. The secret settings from before stay. */
  importBackup(file: Blob): Promise<BackupImport> {
    return this.request<BackupImport>(`${BASE}/backup/import`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: file,
    });
  }
}

export const settingsApi = new SettingsApi();