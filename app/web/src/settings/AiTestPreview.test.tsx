import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AiTestPreview } from './AiTestPreview';

describe('AiTestPreview', () => {
  it('says the preview is unavailable when no route can serve the video', () => {
    render(<AiTestPreview src={null} seek={null} />);
    expect(screen.getByText(/preview unavailable/i)).toBeInTheDocument();
    expect(document.querySelector('video')).toBeNull();
  });

  it('plays the video and moves it to each seek request', () => {
    const { rerender } = render(<AiTestPreview src="/videos/clip.mp4" seek={null} />);
    const video = document.querySelector('video');
    expect(video).not.toBeNull();
    expect(video).toHaveAttribute('src', '/videos/clip.mp4');
    rerender(<AiTestPreview src="/videos/clip.mp4" seek={{ at: 42, nonce: 1 }} />);
    expect(video?.currentTime).toBe(42);
  });
});
