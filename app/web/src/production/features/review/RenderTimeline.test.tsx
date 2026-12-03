import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { StageRun } from '../../lib/types';
import { RenderTimeline } from './RenderTimeline';

const stage = (key: string, clips: { name: string; start: number; end: number; length: number }[]): StageRun => ({
  key,
  title: key,
  status: 'done',
  startedAt: '2026-11-20T10:00:00Z',
  finishedAt: '2026-11-20T10:01:00Z',
  details: { kind: 'clips', clips, total: clips.reduce((sum, c) => sum + c.length, 0) },
});

// three clips; class_01 keeps two segments (60 s + 60 s), class_02 two (40 s + 40 s), class_03 two (60 s + 30 s)
const stages: StageRun[] = [
  stage('scan_folder', [
    { name: 'class_01.mp4', start: 0, end: 300, length: 300 },
    { name: 'class_02.mp4', start: 0, end: 200, length: 200 },
    { name: 'class_03.mp4', start: 0, end: 280, length: 280 },
  ]),
  stage('detect_action', [
    { name: 'class_01.mp4', start: 30, end: 90, length: 60 },
    { name: 'class_01.mp4', start: 180, end: 240, length: 60 },
    { name: 'class_02.mp4', start: 20, end: 60, length: 40 },
    { name: 'class_02.mp4', start: 110, end: 150, length: 40 },
    { name: 'class_03.mp4', start: 60, end: 120, length: 60 },
    { name: 'class_03.mp4', start: 200, end: 230, length: 30 },
  ]),
];

const row = (name: string) => screen.getByRole('group', { name: `Timeline of ${name}` });

describe('RenderTimeline', () => {
  it('shows one row per clip, each spanning the whole clip', () => {
    render(<RenderTimeline passId={9} stages={stages} />);
    expect(screen.getAllByRole('group')).toHaveLength(3);
    expect(within(row('class_02.mp4')).getByRole('button', { name: 'Seek in class_02.mp4' })).toHaveClass('w-full');
  });

  it('draws each segment inside its own clip row at its place in the clip', () => {
    render(<RenderTimeline passId={9} stages={stages} />);
    const boxes = within(row('class_01.mp4')).getAllByRole('img', { name: /^Action clip/ });
    expect(boxes).toHaveLength(2);
    expect(boxes[0]).toHaveAttribute('aria-label', 'Action clip 00:30–01:30');
    expect(boxes[0].style.left).toBe('10%');
    expect(boxes[0].style.width).toBe('20%');
  });

  it('places the playhead in the clip row that the output video is playing, at the source time', () => {
    // output 30 s is 30 s into class_01's first segment, which starts at 30 s in the clip: 60 s in, a fifth of 300 s
    render(<RenderTimeline passId={9} stages={stages} playhead={30} />);
    expect(within(row('class_01.mp4')).getByLabelText('Playhead').style.left).toBe('20%');
    expect(within(row('class_02.mp4')).queryByLabelText('Playhead')).toBeNull();
  });

  it('moves the output video to the clicked time of a clip', () => {
    const onSeek = vi.fn();
    render(<RenderTimeline passId={9} stages={stages} onSeek={onSeek} />);
    const bar = within(row('class_02.mp4')).getByRole('button', { name: 'Seek in class_02.mp4' });
    bar.getBoundingClientRect = () => ({ left: 0, width: 200, top: 0, right: 200, bottom: 0, height: 0, x: 0, y: 0, toJSON: () => ({}) }) as DOMRect;
    // 20 px of 200 px is 10% of a 200 s clip: 20 s, the start of class_02's first segment, which comes after class_01's 120 s
    fireEvent.click(bar, { clientX: 20 });
    expect(onSeek).toHaveBeenCalledWith(120);
  });

  it('shows nothing before the scan has listed any videos', () => {
    render(<RenderTimeline passId={9} stages={[]} />);
    expect(screen.queryByRole('region', { name: 'Render timeline' })).toBeNull();
  });
});
