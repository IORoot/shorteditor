export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

export interface DownloadedFile {
  blob: Blob;
  fileName: string | null;
}

/** The file name in a Content-Disposition header, such as `attachment; filename="a.db"`, or null when there is none. */
export function fileNameFrom(disposition: string | null): string | null {
  const match = disposition?.match(/filename="?([^";]+)"?/);
  return match ? match[1] : null;
}

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export class HttpClient {
  private readonly fetchImpl: FetchLike;

  constructor(fetchImpl: FetchLike = (input, init) => fetch(input, init)) {
    this.fetchImpl = fetchImpl;
  }

  protected send<T>(url: string, method: string, body: unknown): Promise<T> {
    return this.request<T>(url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
  }

  protected async request<T>(url: string, init?: RequestInit): Promise<T> {
    const response = await this.fetchImpl(url, init);
    if (!response.ok) {
      throw new ApiError(response.status, await this.errorMessage(response, url));
    }
    return (await response.json()) as T;
  }

  /** DELETE where the backend answers 204 with no body, so this doesn't parse JSON. */
  protected async remove(url: string): Promise<void> {
    const response = await this.fetchImpl(url, { method: 'DELETE' });
    if (!response.ok) {
      throw new ApiError(response.status, await this.errorMessage(response, url));
    }
  }

  /** A file to download, such as a backup. The name is the one the server sends, or null when it sends none. */
  protected async file(url: string): Promise<DownloadedFile> {
    const response = await this.fetchImpl(url);
    if (!response.ok) {
      throw new ApiError(response.status, await this.errorMessage(response, url));
    }
    return { blob: await response.blob(), fileName: fileNameFrom(response.headers.get('Content-Disposition')) };
  }

  private async errorMessage(response: Response, url: string): Promise<string> {
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === 'string') return body.detail;
      // FastAPI describes a badly shaped request as a list of problems
      if (Array.isArray(body.detail)) {
        const first = body.detail.find((item): item is { msg: string } => typeof item?.msg === 'string');
        if (first) return `The request was not accepted: ${first.msg}`;
      }
    } catch {
      // fall through to the generic message
    }
    return `Request to ${url} failed with ${response.status}`;
  }
}
