import { useState } from 'react';
import type { ExportRecord } from '../../lib/types';

const KIND_LABEL: Record<ExportRecord['kind'], string> = { post: 'Posted', replace: 'Replaced', upload: 'Uploaded' };

/** Copies the media ID to the clipboard, and says so for a moment. */
function CopyMediaId({ value }: { value: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      aria-label="Copy media ID"
      onClick={() => {
        void navigator.clipboard?.writeText(value).then(() => setCopied(true), () => setCopied(false));
      }}
      className="shrink-0 rounded-full bg-fill-2 px-2 py-0.5 text-caption font-medium text-text-2 hover:bg-fill-3"
    >
      {copied ? 'Copied' : 'Copy'}
    </button>
  );
}

/** What the card last sent to Postiz. A replace shows the media it replaced and the media that replaced it. With a downloadUrl, it links to the cut that was sent. */
export function ExportMeta({ record, downloadUrl }: { record: ExportRecord; downloadUrl?: string }) {
  // the media row is the one whose ID can be copied: the new media of a replace, or the media of a post
  const rows: [string, string, boolean][] = record.kind === 'replace'
    ? [['KIND', KIND_LABEL.replace, false], ['OLD MEDIA', record.replacedMediaId ?? '-', false], ['NEW MEDIA', record.mediaId ?? '-', true]]
    : [['KIND', KIND_LABEL[record.kind], false], ['MEDIA', record.mediaId ?? '-', true]];
  return (
    <div className="flex flex-col gap-3">
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {rows.map(([key, value, copyable]) => (
          <div key={key} className="flex min-w-0 flex-col gap-0.5">
            <dt className="text-label font-semibold tracking-wide text-text-3">{key}</dt>
            <dd className="flex min-w-0 items-center gap-2">
              <span title={value} className="truncate text-small font-medium">{value}</span>
              {copyable && value !== '-' ? <CopyMediaId value={value} /> : null}
            </dd>
          </div>
        ))}
      </dl>
      {downloadUrl ? (
        <a href={downloadUrl} download className="w-fit rounded-full bg-accent-soft px-3 py-1 text-small font-semibold text-primary hover:opacity-90">
          Download the cut
        </a>
      ) : null}
    </div>
  );
}
