import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { makeCard } from '../../test/fixtures';
import type { Pass } from '../../lib/types';
import { PassFlow } from './PassFlow';

const pass = (over: Partial<Pass> = {}): Pass => ({
  id: 1, batchId: 1, number: 1, status: 'running', stageIndex: 1, stageKey: 'detect_action', blockedReason: null, blockedChoices: [], blockedItems: [],
  error: null, output: null, overrides: {}, createdAt: '2026-11-19T10:00:00Z', startedAt: '2026-11-19T10:00:00Z', finishedAt: null,
  stages: [
    { key: 'scan_folder', title: 'Scan folder', status: 'done', startedAt: '2026-11-19T10:00:00Z', finishedAt: '2026-11-19T10:00:02Z' },
    { key: 'detect_action', title: 'Detect action', status: 'running', startedAt: '2026-11-19T10:00:02Z', finishedAt: null },
  ],
  ...over,
});

describe('PassFlow', () => {
  it('shows every stage of the card in order, with the one running marked as the current step', () => {
    const card = makeCard({ status: 'running', pipeline: ['Scan folder', 'Detect action', 'Render'], stageTitle: 'Detect action' });
    render(<PassFlow card={card} pass={pass()} now={Date.parse('2026-11-19T10:00:10Z')} />);
    const stages = screen.getByRole('list', { name: 'Stages' });
    expect(within(stages).getAllByRole('listitem')).toHaveLength(3);
    expect(stages).toHaveTextContent('Scan folder');
    expect(stages).toHaveTextContent('Render');
    expect(screen.getByRole('listitem', { current: 'step' } as never)).toHaveTextContent('Detect action');
    expect(screen.getByText('Waiting')).toBeInTheDocument();
  });

  it('gives every stage box the same fixed height and scrolls its content, so a long stage cannot make one box taller', () => {
    const card = makeCard({ status: 'running', pipeline: ['Scan folder', 'Detect action', 'Render'], stageTitle: 'Detect action' });
    render(<PassFlow card={card} pass={pass()} now={Date.parse('2026-11-19T10:00:10Z')} />);
    const boxes = within(screen.getByRole('list', { name: 'Stages' })).getAllByRole('listitem').map((item) => item.firstElementChild as HTMLElement);
    expect(boxes).toHaveLength(3);
    for (const box of boxes) expect(box).toHaveClass('h-44', 'overflow-y-auto');
  });

  it('gives the reason and the stage when a pass failed', () => {
    const failed = pass({ status: 'failed', error: 'OpenRouter did not accept the key. Check it in Settings', finishedAt: '2026-11-19T10:01:00Z', stages: [
      { key: 'detect_action', title: 'Detect action', status: 'failed', startedAt: '2026-11-19T10:00:02Z', finishedAt: '2026-11-19T10:01:00Z' },
    ] });
    const card = makeCard({ status: 'failed', pipeline: ['Detect action'], error: 'OpenRouter did not accept the key. Check it in Settings' });
    render(<PassFlow card={card} pass={failed} now={Date.parse('2026-11-19T10:02:00Z')} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Failed in "Detect action"');
    expect(screen.getByText('OpenRouter did not accept the key. Check it in Settings', { selector: 'p' })).toBeInTheDocument();
  });

  it('marks the running stage with the accent box and shows a finished stage as done with its times', () => {
    const card = makeCard({ status: 'running', pipeline: ['Scan folder', 'Detect action', 'Render'], stageTitle: 'Detect action' });
    render(<PassFlow card={card} pass={pass()} now={Date.parse('2026-11-19T10:00:10Z')} />);
    const running = screen.getByRole('listitem', { current: 'step' } as never).firstElementChild as HTMLElement;
    expect(running).toHaveClass('border-accent', 'bg-accent-soft');
    const done = screen.getByText('Scan folder').closest('div')!.parentElement!;
    expect(done).toHaveTextContent('Done');
    expect(done).toHaveTextContent('took 0:02');
  });

  it('says a stage has not started yet when it is still waiting', () => {
    const card = makeCard({ status: 'running', pipeline: ['Scan folder', 'Detect action', 'Render'], stageTitle: 'Detect action' });
    render(<PassFlow card={card} pass={pass()} now={Date.parse('2026-11-19T10:00:10Z')} />);
    expect(screen.getByText('Not started')).toBeInTheDocument();
  });

  it('opens one stage at a time: each stage with details has its own toggle and the panel shows only that stage', () => {
    const done = pass({ status: 'review', stageKey: 'render_output', stageIndex: 1, finishedAt: '2026-11-19T10:01:00Z', stages: [
      { key: 'scan_folder', title: 'Scan folder', status: 'done', startedAt: '2026-11-19T10:00:00Z', finishedAt: '2026-11-19T10:00:02Z',
        details: { kind: 'clips', clips: [{ name: 'a.mp4', start: 0, end: 5, length: 5 }], total: 5 } },
      { key: 'render_output', title: 'Render', status: 'done', startedAt: '2026-11-19T10:00:02Z', finishedAt: '2026-11-19T10:01:00Z',
        details: { kind: 'video', name: 'output.mp4', duration: 58, sizeBytes: 149_000_000, width: 1080, height: 1920, fps: 30, attempts: 2 } },
    ] });
    const card = makeCard({ status: 'review', pipeline: ['Scan folder', 'Render'], stageTitle: 'Render' });
    render(<PassFlow card={card} pass={done} now={Date.parse('2026-11-19T10:02:00Z')} />);
    const toggles = screen.getAllByRole('button', { name: 'Details' });
    expect(toggles).toHaveLength(2);
    expect(screen.getByText('149.0 MB')).toBeInTheDocument();
    expect(screen.getByText('Re-rendered once to fit the limit')).toBeInTheDocument();

    fireEvent.click(toggles[1]);
    const panel = screen.getByRole('region', { name: 'Render details' });
    expect(panel).toHaveTextContent('1080 × 1920');
    expect(screen.queryByRole('region', { name: 'Scan folder details' })).toBeNull();
    expect(toggles[1]).toHaveAttribute('aria-expanded', 'true');

    fireEvent.click(screen.getByRole('button', { name: 'Hide details' }));
    expect(screen.queryByRole('region', { name: 'Render details' })).toBeNull();
  });

  it('shows a play button only on stages that can run on their own', () => {
    const onPlayFrom = vi.fn();
    const card = makeCard({ status: 'failed', pipeline: ['Render', 'Post-iz'], canResumeFrom: [false, true] });
    const failed = pass({ status: 'failed', stages: [
      { key: 'render_output', title: 'Render', status: 'done', startedAt: '2026-11-19T10:00:00Z', finishedAt: '2026-11-19T10:00:02Z' },
      { key: 'postiz_export', title: 'Post-iz', status: 'failed', startedAt: '2026-11-19T10:00:02Z', finishedAt: '2026-11-19T10:00:03Z' },
    ] });
    render(<PassFlow card={card} pass={failed} now={Date.parse('2026-11-19T10:02:00Z')} onPlayFrom={onPlayFrom} />);
    expect(screen.queryByRole('button', { name: 'Run again from Render' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Run again from Post-iz' }));
    expect(onPlayFrom).toHaveBeenCalledWith(1);
  });

  it('shows the card pipeline name, which opens that pipeline when it can be opened', () => {
    const open = vi.fn();
    render(<PassFlow card={makeCard({ pipelineId: 4, pipelineName: 'Saturday' })} pass={pass()} now={Date.parse('2026-11-19T10:00:10Z')} onOpenPipeline={open} />);
    fireEvent.click(screen.getByRole('button', { name: 'Saturday' }));
    expect(open).toHaveBeenCalledWith(4);
  });

  it('shows Own steps, not a link, when the card has no pipeline', () => {
    render(<PassFlow card={makeCard({ pipelineId: null, pipelineName: null })} pass={pass()} now={Date.parse('2026-11-19T10:00:10Z')} onOpenPipeline={vi.fn()} />);
    expect(screen.getByText('Own steps')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Own steps' })).toBeNull();
  });

  const order = () => within(screen.getByRole('list', { name: 'Stages' })).getAllByRole('listitem').map((item) => /Copying (back from|to) worker|Scan folder|Order clips|Render|Post-iz/.exec(item.textContent ?? '')?.[0]);

  it('puts the copy cards before the first stage that works on the clips and after the render stage', () => {
    const card = makeCard({ status: 'queued', pipeline: ['Scan folder', 'Order clips', 'Render', 'Post-iz'], pipelineKeys: ['scan_folder', 'order_clips', 'render_output', 'postiz_export'] });
    render(<PassFlow card={card} pass={undefined} now={0} copyCards />);
    expect(order()).toEqual(['Scan folder', 'Copying to worker', 'Order clips', 'Render', 'Copying back from worker', 'Post-iz']);
  });

  it('shows no copy cards unless asked for', () => {
    const card = makeCard({ status: 'queued', pipeline: ['Scan folder', 'Render'], pipelineKeys: ['scan_folder', 'render_output'] });
    render(<PassFlow card={card} pass={undefined} now={0} />);
    expect(order()).toEqual(['Scan folder', 'Render']);
  });
});

describe('PassFlow timers', () => {
  const card = makeCard({ status: 'running', pipeline: ['Scan folder', 'Order clips', 'Render'], stageTitle: 'Order clips' });

  it('times a finished stage that shows what it made, and the copy that is running', () => {
    const copying = pass({
      copyTimes: { to: { startedAt: '2026-11-19T10:00:00Z', finishedAt: null } },
      stages: [{ key: 'scan_folder', title: 'Scan folder', status: 'done', startedAt: '2026-11-19T10:00:00Z', finishedAt: '2026-11-19T10:00:07Z', details: { kind: 'clips', total: 30, clips: [] } as never }],
    });
    render(<PassFlow card={card} pass={copying} now={Date.parse('2026-11-19T10:01:05Z')} copyCards />);
    expect(screen.getByText('took 0:07')).toBeInTheDocument();
    expect(screen.getByText('1:05 so far')).toBeInTheDocument();
  });
});
