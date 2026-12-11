/** A confidence from 0 to 1 as a whole percentage. */
export function confidenceText(confidence: number): string {
  return `${Math.round(confidence * 100)}%`;
}

/** What a file's tagging stamp says was sent to the model, for a video ("6 frames", "frame at 50%"), or null when there is nothing to add. */
export function inputSummary(settings: Record<string, unknown>): string | null {
  if (settings.kind !== 'video') return null;
  if (settings.mode === 'spread' && typeof settings.frames === 'number') return `${settings.frames} frames`;
  if (settings.mode === 'proxy' && typeof settings.quality === 'string') return `${settings.quality} quality proxy`;
  if (settings.mode === 'single' && typeof settings.position === 'number') return `frame at ${settings.position}%`;
  return null;
}
