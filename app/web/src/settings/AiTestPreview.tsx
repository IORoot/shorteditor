import { useEffect, useRef } from 'react';

export interface AiTestPreviewProps {
  /** The URL that streams the picked video, or null when the app has no route for it. */
  src: string | null;
  /** Moves the preview to `at` seconds. A new nonce asks again for the same time. */
  seek: { at: number; nonce: number } | null;
}

/** A small preview of the picked video. Without a URL it says so, and bar clicks have nothing to move. */
export function AiTestPreview({ src, seek }: AiTestPreviewProps) {
  const video = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    if (video.current && seek) video.current.currentTime = seek.at;
  }, [seek]);

  if (src === null) {
    return (
      <p role="status" className="rounded-xl bg-fill-2 p-3 text-small text-text-3">
        Preview unavailable: the app has no route that streams a video from the NAS by its path.
      </p>
    );
  }
  return <video ref={video} src={src} controls preload="metadata" className="max-h-64 w-full rounded-xl bg-black" />;
}
