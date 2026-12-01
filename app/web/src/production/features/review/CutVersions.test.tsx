import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { CutVersions } from './CutVersions';
import type { CutClip } from '../../lib/types';

const version = (number: number, cuts: number[][]) => ({
  number, createdAt: '2026-11-24T10:00:00+00:00', model: 'nvidia/nemotron', prompt: 'Find the action', cuts,
  cutCount: cuts.length, keptSeconds: cuts.reduce((sum, [a, b]) => sum + b - a, 0),
});

const clip = (over: Partial<CutClip> = {}): CutClip => ({
  clipKey: 'abc', name: 'a.mp4', start: 0, end: 60, status: 'stored', version: 2,
  versions: [version(1, [[2, 5]]), version(2, [[10, 12], [20, 25]]), version(3, [[30, 40]])], ...over,
});

function setup(over: Partial<CutClip> = {}, status = 'review') {
  const onChoose = vi.fn();
  const onResend = vi.fn();
  render(<CutVersions clips={[clip(over)]} cardStatus={status} busy={false} onChoose={onChoose} onResend={onResend} />);
  return { onChoose, onResend };
}

describe('CutVersions', () => {
  it('says whether a clip uses stored or new cut points and which version', () => {
    setup();
    expect(screen.getByText('Stored · v2 of 3')).toBeInTheDocument();
  });

  it('says New for a version made in this run', () => {
    setup({ status: 'new', version: 3 });
    expect(screen.getByText('New · v3 of 3')).toBeInTheDocument();
  });

  it('lists every version with its cut count and kept time, and marks the one in use', () => {
    setup();
    const options = within(screen.getByLabelText('Version of a.mp4')).getAllByRole('option');
    expect(options.map((o) => o.textContent)).toEqual(['v1 · 1 cut · 0:03', 'v2 · 2 cuts · 0:07', 'v3 · 1 cut · 0:10']);
    expect(screen.getByLabelText('Version of a.mp4')).toHaveValue('2');
  });

  it('draws every version as a row on the timeline with the one in use highlighted', () => {
    setup();
    const rows = screen.getAllByTestId('cut-row');
    expect(rows).toHaveLength(3);
    expect(rows.map((row) => row.getAttribute('aria-current'))).toEqual([null, 'true', null]);
  });

  it('asks before changing a finished card, then chooses the version', () => {
    const { onChoose } = setup();
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    fireEvent.change(screen.getByLabelText('Version of a.mp4'), { target: { value: '1' } });
    expect(window.confirm).toHaveBeenCalled();
    expect(onChoose).toHaveBeenCalledWith('abc', 1, true);
  });

  it('does nothing when the confirmation is refused', () => {
    const { onChoose } = setup();
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    fireEvent.change(screen.getByLabelText('Version of a.mp4'), { target: { value: '1' } });
    expect(onChoose).not.toHaveBeenCalled();
  });

  it('does not ask on a card that is not finished', () => {
    const { onChoose } = setup({}, 'failed');
    const confirm = vi.spyOn(window, 'confirm');
    fireEvent.change(screen.getByLabelText('Version of a.mp4'), { target: { value: '3' } });
    expect(confirm).not.toHaveBeenCalled();
    expect(onChoose).toHaveBeenCalledWith('abc', 3, false);
  });

  it('sends one clip again', () => {
    const { onResend } = setup();
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    fireEvent.click(screen.getByRole('button', { name: 'Send a.mp4 again' }));
    expect(onResend).toHaveBeenCalledWith('abc', true);
  });
});
