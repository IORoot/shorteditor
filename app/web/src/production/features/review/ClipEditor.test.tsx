import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { ProductionApi } from '../../lib/api';
import type { ClipRow } from '../../lib/clips';
import { ClipPlayer, ClipSettings, useClipEditor, type RepostPick } from './ClipEditor';
import { TrimTimeline } from './TrimTimeline';

// The player and the settings sit in different places on the page, so the test holds their shared state the way the page does.
function Editor({ api, passId, row, running = false, onSaved = vi.fn(), onClose = vi.fn(), repost }: {
  api: Pick<ProductionApi, 'saveTrims' | 'resetTrims' | 'clipUrl'>; passId: number; row: ClipRow; running?: boolean;
  onSaved?: () => void; onClose?: () => void; repost?: RepostPick;
}) {
  const editor = useClipEditor({ api, passId, row, running, onSaved });
  return (
    <>
      <ClipPlayer api={api} passId={passId} row={row} editor={editor} />
      <ClipSettings row={row} running={running} editor={editor} onClose={onClose} repost={repost} />
    </>
  );
}

const row: ClipRow = { name: 'a.mp4', length: 10, fps: 10, parts: [{ start: 2, end: 4 }, { start: 6, end: 8 }], trims: [], stillAt: 2, found: 'found' };

function setup(over: Partial<ClipRow> = {}, running = false) {
  const api = {
    saveTrims: vi.fn().mockResolvedValue({}),
    resetTrims: vi.fn().mockResolvedValue({}),
    clipUrl: (passId: number, clip: string) => `/api/production/passes/${passId}/clip?clip=${clip}`,
  };
  const onSaved = vi.fn();
  const onClose = vi.fn();
  render(<Editor api={api} passId={9} row={{ ...row, ...over }} running={running} onSaved={onSaved} onClose={onClose} />);
  return { api, onSaved, onClose };
}

describe('ClipEditor', () => {
  it('starts from the AI parts when the clip has no trims of its own, and plays the clip', () => {
    const { } = setup();
    expect(screen.getByRole('button', { name: 'AI parts' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('list', { name: 'Parts list' })).toHaveTextContent('2.00');
    expect(document.querySelector('video')).toHaveAttribute('src', '/api/production/passes/9/clip?clip=a.mp4');
  });

  it('puts the player with the timeline under it in one region, and the clip settings in another', () => {
    setup();
    const player = screen.getByRole('region', { name: 'Clip player' });
    const settings = screen.getByRole('region', { name: 'Clip settings' });
    const video = document.querySelector('video') as HTMLElement;
    const timeline = screen.getByRole('group', { name: 'Clip timeline' });
    expect(player).toContainElement(video);
    expect(player).toContainElement(timeline);
    expect(settings).toContainElement(screen.getByRole('list', { name: 'Parts list' }));
    expect(settings).toContainElement(screen.getByRole('button', { name: 'Save trims' }));
    expect(settings).not.toContainElement(video);
    // the player comes first, and the timeline follows it
    expect(video.compareDocumentPosition(timeline) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('starts from the trims of its own when it has some', () => {
    setup({ trims: [{ start: 1, end: 3 }] });
    expect(screen.getByRole('button', { name: 'My trims' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByLabelText('Start of part 1')).toHaveValue(1);
  });

  it('changes a part from its typed start and end', () => {
    setup();
    fireEvent.change(screen.getByLabelText('End of part 1'), { target: { value: '3.5' } });
    expect(screen.getByLabelText('End of part 1')).toHaveValue(3.5);
  });

  it('deletes a part from the list', () => {
    setup();
    fireEvent.click(screen.getByRole('button', { name: 'Delete part 1' }));
    // the second part becomes the first
    expect(screen.getByLabelText('Start of part 1')).toHaveValue(6);
    expect(screen.queryByLabelText('Start of part 2')).toBeNull();
  });

  it('saves the parts as this clip\'s trims, then tells the page to read the card again', async () => {
    const { api, onSaved } = setup();
    fireEvent.click(screen.getByRole('button', { name: 'Delete part 1' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save trims' }));
    await vi.waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(api.saveTrims).toHaveBeenCalledWith(9, 'a.mp4', [{ start: 6, end: 8 }]);
  });

  it('does not save a list that is the same as the AI parts: it removes the trims instead', async () => {
    const { api, onSaved } = setup({ trims: [{ start: 1, end: 3 }] });
    fireEvent.click(screen.getByRole('button', { name: 'AI parts' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save trims' }));
    await vi.waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(api.resetTrims).toHaveBeenCalledWith(9, 'a.mp4');
    expect(api.saveTrims).not.toHaveBeenCalled();
  });

  it('keeps Save off until the parts change', () => {
    setup();
    expect(screen.getByRole('button', { name: 'Save trims' })).toBeDisabled();
  });

  it('refuses to save an empty list and says what to do', () => {
    const { api } = setup();
    fireEvent.click(screen.getByRole('button', { name: 'Delete part 1' }));
    fireEvent.click(screen.getByRole('button', { name: 'Delete part 1' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save trims' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Keep at least one part');
    expect(api.saveTrims).not.toHaveBeenCalled();
  });

  it('resets a clip to the AI parts only when it has trims of its own', () => {
    const { api } = setup({ trims: [{ start: 1, end: 3 }] });
    fireEvent.click(screen.getByRole('button', { name: 'Reset to AI' }));
    expect(api.resetTrims).toHaveBeenCalledWith(9, 'a.mp4');
  });

  it('turns the whole clip into one part with the same controls', () => {
    setup();
    fireEvent.click(screen.getByRole('button', { name: 'Whole clip' }));
    expect(screen.getByLabelText('End of part 1')).toHaveValue(10);
  });

  it('shows the refusal when a trim is saved on a card that is not its newest run', async () => {
    const { api } = setup();
    api.saveTrims.mockRejectedValueOnce(new Error('A newer run exists for this batch. Act on the newest run'));
    fireEvent.click(screen.getByRole('button', { name: 'Whole clip' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save trims' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('A newer run exists for this batch. Act on the newest run');
  });

  it('locks the editing while the card runs', () => {
    setup({}, true);
    expect(screen.getByRole('button', { name: 'Save trims' })).toBeDisabled();
    expect(screen.getByLabelText('Start of part 1')).toBeDisabled();
    expect(screen.getByRole('status')).toHaveTextContent('The card is running');
  });

  it('unlocks the editing when the run finishes', () => {
    const api = { saveTrims: vi.fn(), resetTrims: vi.fn(), clipUrl: () => '' };
    const props = { api, passId: 9, row, onSaved: vi.fn(), onClose: vi.fn() };
    const { rerender } = render(<Editor {...props} running />);
    expect(screen.getByRole('status')).toHaveTextContent('The card is running');
    rerender(<Editor {...props} running={false} />);
    expect(screen.queryByRole('status')).toBeNull();
    expect(screen.getByLabelText('Start of part 1')).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Start at playhead' })).toBeEnabled();
  });

  it('goes back to the output', () => {
    const { onClose } = setup();
    fireEvent.click(screen.getByRole('button', { name: 'Back to output' }));
    expect(onClose).toHaveBeenCalled();
  });
});

describe('ClipEditor repost', () => {
  function repostSetup(changed: boolean, running = false) {
    const api = { saveTrims: vi.fn(), resetTrims: vi.fn(), clipUrl: () => '' };
    const onRepost = vi.fn();
    render(<Editor api={api} passId={9} row={row} running={running} onSaved={vi.fn()} onClose={vi.fn()} repost={{ changed, onRepost }} />);
    return { onRepost };
  }

  it('keeps Repost disabled until the in or out points, or the source video, have changed', () => {
    repostSetup(false);
    expect(screen.getByRole('button', { name: 'Repost' })).toBeDisabled();
  });

  it('enables Repost once something has changed, and asks the page to repost on click', () => {
    const { onRepost } = repostSetup(true);
    fireEvent.click(screen.getByRole('button', { name: 'Repost' }));
    expect(onRepost).toHaveBeenCalled();
  });

  it('offers a roll back to the previous cut, which is not held back by an unchanged cut', () => {
    const api = { saveTrims: vi.fn(), resetTrims: vi.fn(), clipUrl: () => '' };
    const onRollBack = vi.fn();
    render(<Editor api={api} passId={9} row={row} running={false} onSaved={vi.fn()} onClose={vi.fn()} repost={{ changed: false, onRepost: vi.fn(), onRollBack }} />);
    const rollBack = screen.getByRole('button', { name: 'Roll back to the previous cut' });
    expect(rollBack).toBeEnabled();
    fireEvent.click(rollBack);
    expect(onRollBack).toHaveBeenCalled();
  });

  it('keeps the roll back disabled while the card runs', () => {
    const api = { saveTrims: vi.fn(), resetTrims: vi.fn(), clipUrl: () => '' };
    render(<Editor api={api} passId={9} row={row} running onSaved={vi.fn()} onClose={vi.fn()} repost={{ changed: true, onRepost: vi.fn(), onRollBack: vi.fn() }} />);
    expect(screen.getByRole('button', { name: 'Roll back to the previous cut' })).toBeDisabled();
  });

  it('keeps Repost disabled while the card runs', () => {
    repostSetup(true, true);
    expect(screen.getByRole('button', { name: 'Repost' })).toBeDisabled();
  });
});

describe('ClipEditor frames', () => {
  it('steps the player one frame with the arrow keys, using the clip frame rate', () => {
    setup();
    const video = document.querySelector('video') as HTMLVideoElement;
    video.currentTime = 1.0;
    fireEvent.keyDown(screen.getByRole('region', { name: 'Clip player' }), { key: 'ArrowRight' });
    expect(video.currentTime).toBeCloseTo(1.1, 6);
    fireEvent.keyDown(screen.getByRole('region', { name: 'Clip player' }), { key: 'ArrowLeft' });
    fireEvent.keyDown(screen.getByRole('region', { name: 'Clip player' }), { key: 'ArrowLeft' });
    expect(video.currentTime).toBeCloseTo(0.9, 6);
  });

  it('says the frame rate is unknown and does not step when the clip has none', () => {
    setup({ fps: null });
    const video = document.querySelector('video') as HTMLVideoElement;
    video.currentTime = 1.0;
    fireEvent.keyDown(screen.getByRole('region', { name: 'Clip player' }), { key: 'ArrowRight' });
    expect(video.currentTime).toBe(1.0);
    expect(screen.getByText(/frame rate is not known/i)).toBeInTheDocument();
  });
});

describe('TrimTimeline frames', () => {
  const rect = () => vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ left: 0, width: 100, top: 0, height: 10, right: 100, bottom: 10, x: 0, y: 0, toJSON: () => ({}) } as DOMRect);

  it('snaps a dragged handle to a whole frame and seeks the player to that frame', () => {
    rect();
    const onChange = vi.fn();
    const onScrub = vi.fn();
    render(<TrimTimeline length={10} fps={10} aiParts={[]} draft={[{ start: 1, end: 5 }]} selected={0} disabled={false} onChange={onChange} onSelect={vi.fn()} onRefused={vi.fn()} onScrub={onScrub} />);
    fireEvent.pointerDown(document.querySelector('[data-handle="end"]')!, { pointerId: 1, clientX: 50 });
    fireEvent.pointerMove(screen.getByRole('group', { name: 'Clip timeline' }), { clientX: 32.7 });
    expect(onScrub).toHaveBeenLastCalledWith(3.3);
    expect(onChange).toHaveBeenLastCalledWith([{ start: 1, end: 3.3 }]);
    vi.restoreAllMocks();
  });

  it('does not snap when the frame rate is unknown', () => {
    rect();
    const onChange = vi.fn();
    render(<TrimTimeline length={10} fps={null} aiParts={[]} draft={[{ start: 1, end: 5 }]} selected={0} disabled={false} onChange={onChange} onSelect={vi.fn()} onRefused={vi.fn()} onScrub={vi.fn()} />);
    fireEvent.pointerDown(document.querySelector('[data-handle="end"]')!, { pointerId: 1, clientX: 50 });
    fireEvent.pointerMove(screen.getByRole('group', { name: 'Clip timeline' }), { clientX: 32.7 });
    expect(onChange).toHaveBeenLastCalledWith([{ start: 1, end: 3.27 }]);
    vi.restoreAllMocks();
  });
});

describe('TrimTimeline', () => {
  it('selects a part when it is clicked, and removes the selected part with Delete', () => {
    const onChange = vi.fn();
    const onSelect = vi.fn();
    render(<TrimTimeline length={10} fps={null} aiParts={[]} draft={[{ start: 1, end: 2 }, { start: 4, end: 6 }]} selected={1} disabled={false} onChange={onChange} onSelect={onSelect} onRefused={vi.fn()} />);
    fireEvent.pointerDown(screen.getByRole('img', { name: /Part 1,/ }), { pointerId: 1 });
    expect(onSelect).toHaveBeenCalledWith(0);
    fireEvent.keyDown(screen.getByRole('group', { name: 'Clip timeline' }), { key: 'Delete' });
    expect(onChange).toHaveBeenCalledWith([{ start: 1, end: 2 }]);
  });

  it('draws nothing to edit while disabled', () => {
    const onChange = vi.fn();
    render(<TrimTimeline length={10} fps={null} aiParts={[]} draft={[{ start: 1, end: 2 }]} selected={0} disabled onChange={onChange} onSelect={vi.fn()} onRefused={vi.fn()} />);
    fireEvent.keyDown(screen.getByRole('group', { name: 'Clip timeline' }), { key: 'Delete' });
    expect(onChange).not.toHaveBeenCalled();
  });
});

describe('ClipEditor source video', () => {
  it('offers every video of the card as its source, and reports the one picked', () => {
    const api = { saveTrims: vi.fn(), resetTrims: vi.fn(), clipUrl: () => '' };
    const onPick = vi.fn();
    render(<Editor api={api} passId={9} row={row} running={false} onSaved={vi.fn()} onClose={vi.fn()} repost={{ changed: false, onRepost: vi.fn(), source: { current: '', options: ['a.mp4', 'b.mp4'], picked: null, onPick } }} />);
    const pick = screen.getByRole('combobox', { name: 'Source video' });
    expect(within(pick).getAllByRole('option').map((option) => option.textContent)).toEqual(['Every video in the folder', 'a.mp4', 'b.mp4']);
    fireEvent.change(pick, { target: { value: 'b.mp4' } });
    expect(onPick).toHaveBeenCalledWith('b.mp4');
  });
});
