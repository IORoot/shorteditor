import { useEffect, useRef, useState, type RefObject } from 'react';

export interface VideoPlayerProps {
  src: string;
  videoRef?: RefObject<HTMLVideoElement | null>;
  onTime?: (seconds: number) => void;
  /** Moves the video to `at` seconds whenever `key` changes, so the same time can be asked for twice. */
  seekTo?: { at: number; key: number } | null;
}

export function VideoPlayer({ src, videoRef, onTime, seekTo }: VideoPlayerProps) {
  const [failed, setFailed] = useState(false);
  const own = useRef<HTMLVideoElement | null>(null);
  const video = videoRef ?? own;

  // move to the asked time once the video knows its length (and again when the source changes)
  useEffect(() => {
    const el = video.current;
    if (!seekTo || !el) return;
    const go = () => {
      el.currentTime = seekTo.at;
    };
    if (el.readyState >= 1) go();
    else el.addEventListener('loadedmetadata', go, { once: true });
    return () => el.removeEventListener('loadedmetadata', go);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seekTo?.key, src]);

  if (failed) {
    return <p role="alert" className="rounded-xl bg-warn-soft px-4 py-3 text-small text-warn">The video is not available on the server any more.</p>;
  }
  return (
    <video
      ref={video}
      controls
      preload="metadata"
      src={src}
      onTimeUpdate={(event) => onTime?.(event.currentTarget.currentTime)}
      onError={() => setFailed(true)}
      className="h-[min(70vh,640px)] w-full rounded-xl bg-black"
    />
  );
}
