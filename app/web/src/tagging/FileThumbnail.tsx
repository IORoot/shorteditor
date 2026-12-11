import { ImageOff } from 'lucide-react';
import { useState } from 'react';
import type { FileEntry } from './lib/api';
import { thumbnailUrl } from './lib/api';

/** A file's thumbnail, loaded as it scrolls into view. A missing file, or one whose thumbnail fails, shows a placeholder instead. The size classes default to the list row's thumbnail. */
export function FileThumbnail({ file, size = 'h-12 w-20' }: { file: FileEntry; size?: string }) {
  const [failed, setFailed] = useState(false);
  if (file.missing || failed) {
    return (
      <div role="img" aria-label={`No thumbnail for ${file.name}`} className={`flex ${size} shrink-0 items-center justify-center rounded-md bg-surface text-text-3`}>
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
      className={`${size} shrink-0 rounded-md bg-surface object-cover`}
    />
  );
}
