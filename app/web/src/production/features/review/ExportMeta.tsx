import type { ExportRecord } from '../../lib/types';

const KIND_LABEL: Record<ExportRecord['kind'], string> = { post: 'Posted', replace: 'Replaced', upload: 'Uploaded' };

/** What the card last sent to Postiz. A replace shows the media it replaced and the media that replaced it. */
export function ExportMeta({ record }: { record: ExportRecord }) {
  const rows: [string, string][] = record.kind === 'replace'
    ? [['KIND', KIND_LABEL.replace], ['OLD MEDIA', record.replacedMediaId ?? '-'], ['NEW MEDIA', record.mediaId ?? '-']]
    : [['KIND', KIND_LABEL[record.kind]], ['MEDIA', record.mediaId ?? '-']];
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {rows.map(([key, value]) => (
        <div key={key} className="flex min-w-0 flex-col gap-0.5">
          <dt className="text-label font-semibold tracking-wide text-text-3">{key}</dt>
          <dd title={value} className="truncate text-small font-medium">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
