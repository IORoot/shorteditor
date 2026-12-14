/** What the folder browser says it is browsing: the one place the local and remote wording lives. */
export function browseLabel(workerName: string | null): string {
  return workerName === null ? 'Browsing this computer (local disk)' : `Browsing worker ${workerName} over SSH`;
}
