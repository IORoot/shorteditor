import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AiTestTimeline, type TimelineRow } from './AiTestTimeline';

function row(over: Partial<TimelineRow> = {}): TimelineRow {
  return { key: 1, label: 'Run 1: clip.mp4', color: '#2563eb', intervals: [[10, 20]], chunks: [], ...over };
}

describe('AiTestTimeline', () => {
  it('draws each proposed interval as a bar in proportion to the video and labels it with its start and end', () => {
    render(<AiTestTimeline rows={[row({ intervals: [[10, 20], [50, 100]] })]} seconds={200} />);
    const first = screen.getByRole('button', { name: '10s–20s' });
    expect(first.style.left).toBe('5%');
    expect(first.style.width).toBe('5%');
    const second = screen.getByRole('button', { name: '50s–100s' });
    expect(second.style.left).toBe('25%');
    expect(second.style.width).toBe('25%');
  });

  it('marks each chunk boundary faintly on the track', () => {
    render(<AiTestTimeline rows={[row({ chunks: [0, 60, 120] })]} seconds={200} />);
    const marks = screen.getAllByLabelText(/^Chunk boundary/);
    expect(marks.map((mark) => mark.getAttribute('aria-label'))).toEqual(['Chunk boundary at 0s', 'Chunk boundary at 60s', 'Chunk boundary at 120s']);
    expect(marks[1].style.left).toBe('30%');
  });

  it('seeks the preview to a bar start when the bar is clicked', () => {
    const onSeek = vi.fn();
    render(<AiTestTimeline rows={[row({ intervals: [[10, 20]] })]} seconds={200} onSeek={onSeek} />);
    fireEvent.click(screen.getByRole('button', { name: '10s–20s' }));
    expect(onSeek).toHaveBeenCalledWith(10);
  });

  it('gives each row its own colour, so selected runs can be told apart', () => {
    render(
      <AiTestTimeline
        rows={[row({ key: 1, label: 'Run 1', color: '#2563eb', intervals: [[0, 10]] }), row({ key: 2, label: 'Run 2', color: '#f97316', intervals: [[0, 10]] })]}
        seconds={100}
      />,
    );
    const bars = screen.getAllByRole('button', { name: '0s–10s' });
    expect(bars[0].style.backgroundColor).toBe('rgb(37, 99, 235)');
    expect(bars[1].style.backgroundColor).toBe('rgb(249, 115, 22)');
    expect(screen.getByText('Run 1')).toBeInTheDocument();
    expect(screen.getByText('Run 2')).toBeInTheDocument();
  });

  it('says so when the length of the video was estimated from the furthest clip end', () => {
    const { rerender } = render(<AiTestTimeline rows={[row()]} seconds={20} />);
    expect(screen.queryByText(/estimated/i)).not.toBeInTheDocument();
    rerender(<AiTestTimeline rows={[row()]} seconds={20} estimated />);
    expect(screen.getByText(/length of the video could not be read/i)).toBeInTheDocument();
  });
});
