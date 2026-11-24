import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { makeCard } from '../../test/fixtures';
import type { Pass } from '../../lib/types';
import { PassFlow } from './PassFlow';

const version = { number: 1, createdAt: '2026-11-24T10:00:00+00:00', model: 'm', prompt: 'p', cuts: [[1, 2]], cutCount: 1, keptSeconds: 1 };
const done = (over: Partial<Pass> = {}): Pass => ({
  id: 1, batchId: 1, number: 1, status: 'review', stageIndex: 1, stageKey: '', blockedReason: null, blockedChoices: [], blockedItems: [],
  error: null, output: null, overrides: {}, createdAt: '2026-11-24T10:00:00Z', startedAt: '2026-11-24T10:00:00Z', finishedAt: '2026-11-24T10:01:00Z',
  stages: [{
    key: 'detect_action', title: 'Detect action', status: 'done', startedAt: '2026-11-24T10:00:02Z', finishedAt: '2026-11-24T10:00:30Z',
    details: { kind: 'clips', total: 1, clips: [{ name: 'a.mp4', start: 1, end: 2, length: 1 }], versions: [{ clipKey: 'k', name: 'a.mp4', start: 0, end: 60, status: 'new', version: 1, versions: [version] }] },
  }],
  ...over,
});

describe('PassFlow cut points', () => {
  const card = makeCard({ status: 'review', pipeline: ['Detect action'] });

  it('has a play button on Detect action that sends every clip in the card again, after asking on a finished card', () => {
    const onResendCuts = vi.fn();
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<PassFlow card={card} pass={done()} now={0} onChooseCut={vi.fn()} onResendCuts={onResendCuts} />);
    fireEvent.click(screen.getByRole('button', { name: 'Send every clip in this card to the model again' }));
    expect(onResendCuts).toHaveBeenCalledWith(null, true);
  });

  it('shows the stored or new cut points of each clip in the Detect action details', () => {
    render(<PassFlow card={card} pass={done()} now={0} onChooseCut={vi.fn()} onResendCuts={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Details' }));
    expect(screen.getByText('New · v1 of 1')).toBeInTheDocument();
  });

  it('has no play button while the card is running', () => {
    render(<PassFlow card={makeCard({ status: 'running', pipeline: ['Detect action'] })} pass={done({ status: 'running' })} now={0} onChooseCut={vi.fn()} onResendCuts={vi.fn()} />);
    expect(screen.queryByRole('button', { name: 'Send every clip in this card to the model again' })).toBeNull();
  });
});
