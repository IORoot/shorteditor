import { useState, type RefObject } from 'react';

export function VideoPlayer({ src, videoRef, onTime }: { src: string; videoRef?: RefObject<HTMLVideoElement | null>; onTime?: (seconds: number) => void }) {
  const [failed, setFailed] = useState(false);
  if (failed) {
    return <p role="alert" className="rounded-xl bg-warn-soft px-4 py-3 text-small text-warn">The video is not available on the server any more.</p>;
  }
  return (
    <video
      ref={videoRef}
      controls
      preload="metadata"
      src={src}
      onTimeUpdate={(event) => onTime?.(event.currentTarget.currentTime)}
      onError={() => setFailed(true)}
      className="h-[min(70vh,640px)] w-full rounded-xl bg-black"
    />
  );
}
