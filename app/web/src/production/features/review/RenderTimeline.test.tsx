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

const base = { passId: 9, stages, overrides: {}, drafts: {}, disabled: false };
const strip = (name: string) => screen.getByRole('group', { name: `Timeline of ${name}` });

const rect = (width: number) => ({ left: 0, width, top: 0, right: width, bottom: 0, height: 0, x: 0, y: 0, toJSON: () => ({}) }) as DOMRect;

describe('RenderTimeline', () => {
  it('lays the videos out in one strip, one video after another', () => {
    render(<RenderTimeline {...base} onDraft={vi.fn()} />);
    expect(screen.getAllByRole('group')).toHaveLength(3);
    expect(screen.queryByRole('list')).toBeNull();
  });

  it('draws each segment inside its video at its place in the video', () => {
    render(<RenderTimeline {...base} onDraft={vi.fn()} />);
    const boxes = within(strip('class_01.mp4')).getAllByRole('img', { name: /^Action clip/ });
    expect(boxes).toHaveLength(2);
    expect(boxes[0]).toHaveAttribute('aria-label', 'Action clip 00:30–01:30');
    expect(boxes[0].style.left).toBe('10%');
    expect(boxes[0].style.width).toBe('20%');
  });

  it('shows the cut being edited, not the saved one, when there is a draft', () => {
    const drafts = { 'class_01.mp4': [{ start: 0, end: 300 }] };
    render(<RenderTimeline {...base} drafts={drafts} onDraft={vi.fn()} />);
    const boxes = within(strip('class_01.mp4')).getAllByRole('img', { name: /^Action clip/ });
    expect(boxes).toHaveLength(1);
    expect(boxes[0].style.width).toBe('100%');
  });

  it('places the playhead in the video that the output is playing, at the source time', () => {
    // output 30 s is 30 s into class_01's first segment, which starts at 30 s in the video: 60 s in, a fifth of 300 s
    render(<RenderTimeline {...base} playhead={30} onDraft={vi.fn()} />);
    expect(within(strip('class_01.mp4')).getByLabelText('Playhead').style.left).toBe('20%');
    expect(within(strip('class_02.mp4')).queryByLabelText('Playhead')).toBeNull();
  });

  it('moves the output video to the clicked time of a video', () => {
    const onSeek = vi.fn();
    render(<RenderTimeline {...base} onSeek={onSeek} onDraft={vi.fn()} />);
    const group = strip('class_02.mp4');
    group.getBoundingClientRect = () => rect(200);
    // 20 px of 200 px is 10% of a 200 s video: 20 s, the start of class_02's first segment, which comes after class_01's 120 s
    fireEvent.click(group, { clientX: 20 });
    expect(onSeek).toHaveBeenCalledWith(120);
  });

  it('moves a segment end when its edge is dragged, and reports the new cut', () => {
    const onDraft = vi.fn();
    const onPoint = vi.fn();
    render(<RenderTimeline {...base} onDraft={onDraft} onPoint={onPoint} />);
    const group = strip('class_01.mp4');
    group.getBoundingClientRect = () => rect(300);
    const outEdge = within(group).getAllByTitle('Drag to move the out point')[0];
    fireEvent.pointerDown(outEdge);
    // 150 px of 300 px is 150 s of a 300 s video: the first segment's out point moves there
    fireEvent.pointerMove(group, { clientX: 150 });
    fireEvent.pointerUp(group);
    expect(onDraft).toHaveBeenCalledWith('class_01.mp4', [{ start: 30, end: 150 }, { start: 180, end: 240 }], true);
    // the preview is asked to show the point that moved
    expect(onPoint).toHaveBeenLastCalledWith('class_01.mp4', 150);
  });

  it('slides a whole segment along its clip when its body is dragged', () => {
    const onDraft = vi.fn();
    const onPoint = vi.fn();
    render(<RenderTimeline {...base} onDraft={onDraft} onPoint={onPoint} />);
    const group = strip('class_01.mp4');
    group.getBoundingClientRect = () => rect(300);
    const body = within(group).getAllByRole('img', { name: /^Action clip/ })[0];
    // the pointer goes down 30 s into the 60 s segment that starts at 30 s, then moves to 100 s: the segment starts at 70 s
    fireEvent.pointerDown(body, { clientX: 60 });
    fireEvent.pointerMove(group, { clientX: 100 });
    fireEvent.pointerUp(group);
    expect(onDraft).toHaveBeenLastCalledWith('class_01.mp4', [{ start: 70, end: 130 }, { start: 180, end: 240 }], true);
    expect(onPoint).toHaveBeenLastCalledWith('class_01.mp4', 70);
  });

  it('does not offer edges to drag while the card runs', () => {
    render(<RenderTimeline {...base} disabled onDraft={vi.fn()} />);
    expect(screen.queryByTitle('Drag to move the in point')).toBeNull();
    expect(screen.getByText('The cuts are locked while the card runs.')).toBeInTheDocument();
  });

  it('zooms the strip in and out, and the strip scrolls when it is wider than the panel', () => {
    render(<RenderTimeline {...base} onDraft={vi.fn()} />);
    const strip = screen.getByRole('group', { name: 'Timeline of class_01.mp4' }).parentElement!.parentElement!;
    expect(strip.style.width).toBe('100%');
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in timeline' }));
    expect(strip.style.width).toBe('150%');
    expect(strip.parentElement).toHaveClass('overflow-x-auto');
    fireEvent.click(screen.getByRole('button', { name: 'Zoom out timeline' }));
    expect(strip.style.width).toBe('100%');
    expect(screen.getByRole('button', { name: 'Zoom out timeline' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in timeline' }));
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in timeline' }));
    fireEvent.click(screen.getByRole('button', { name: 'Reset timeline zoom' }));
    expect(strip.style.width).toBe('100%');
  });

  it('shows nothing before the scan has listed any videos', () => {
    render(<RenderTimeline {...base} stages={[]} onDraft={vi.fn()} />);
    expect(screen.queryByRole('region', { name: 'Render timeline' })).toBeNull();
  });
});
