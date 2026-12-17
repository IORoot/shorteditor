import { type DownloadedFile, HttpClient } from '../../shared/lib/http';

const BASE = '/api/settings';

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