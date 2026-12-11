import { ImageOff } from 'lucide-react';
import { useState } from 'react';
import type { FileEntry } from './lib/api';
import { thumbnailUrl } from './lib/api';

/** A file's thumbnail, loaded as it scrolls into view. A missing file, or one whose thumbnail fails, shows a placeholder instead. */
export function FileThumbnail({ file }: { file: FileEntry }) {
  const [failed, setFailed] = useState(false);
  if (file.missing || failed) {
    return (
      <div role="img" aria-label={`No thumbnail for ${file.name}`} className="flex h-12 w-20 shrink-0 items-center justify-center rounded-md bg-surface text-text-3">
        <ImageOff size={16} aria-hidden="true" />
      </div>
    );
  }
  return (
    <img
      src={thumbnailUrl(file.id)}
      alt={`Thumbnail of ${file.name}`}
      loading="lazy"
      onError={() => setFailed(true)}
      className="h-12 w-20 shrink-0 rounded-md bg-surface object-cover"
    />
  );
}
