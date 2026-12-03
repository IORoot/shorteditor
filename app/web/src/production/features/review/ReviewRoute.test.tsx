import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ProductionApi } from '../../lib/api';
import type { BatchCard } from '../../lib/types';
import { makeCard } from '../../test/fixtures';
import { ReviewRoute } from './ReviewRoute';

const output = { path: '/out/a/pass-1/output.mp4', duration: 58, sizeBytes: 5_000_000 };

function setup(cardId: number, first: BatchCard[], ...rest: BatchCard[][]) {
  const cards = vi.fn().mockResolvedValueOnce(first);
  rest.forEach((list) => cards.mockResolvedValueOnce(list));
  cards.mockResolvedValue(rest.length ? rest[rest.length - 1] : first);
  const api = {
    cards,
    approve: vi.fn().mockResolvedValue({}),
    runAgain: vi.fn().mockResolvedValue({}),
    runCard: vi.fn().mockResolvedValue({}),
    resolve: vi.fn().mockResolvedValue({}),
    pipelines: vi.fn().mockResolvedValue([{ id: 1, name: 'Join clips', stageCount: 5 }]),
    outputUrl: (id: number) => `/api/production/passes/${id}/output`,
    batchDetail: vi.fn().mockResolvedValue({ batch: {}, passes: [] }),
    passLog: vi.fn().mockResolvedValue({ lines: [], entries: [] }),
  };
  const onBack = vi.fn();
  render(<ReviewRoute api={api as unknown as ProductionApi} cardId={cardId} onBack={onBack} />);
  return { api, onBack };
}

afterEach(() => {
  vi.useRealTimers();
});

const page = () => screen.getByRole('main', { name: 'Review' });

describe('ReviewRoute', () => {
  it('shows the card with its path above it, and each level above the card goes back to it', async () => {
    // the card's name is its batch's name; the page's title is the folder, not the batch
    const { onBack } = setup(11, [makeCard({ name: 'Batch name', folder: '/clips/Coach Saturdays', status: 'review', output, batchId: 1, passId: 11 })]);
    expect(await screen.findByRole('heading', { name: 'Coach Saturdays' })).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Breadcrumb' });
    expect(nav.textContent).toContain('Production');
    fireEvent.click(screen.getByRole('button', { name: 'Production' }));
    expect(onBack).toHaveBeenLastCalledWith(null);
  });

  it('shows the render timeline of this card, built from its stages', async () => {
    const stages = [
      { key: 'scan_folder', title: 'Scan folder', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 300, clips: [{ name: 'class_01.mp4', start: 0, end: 300, length: 300 }] } },
      { key: 'detect_action', title: 'Detect action', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 60, clips: [{ name: 'class_01.mp4', start: 30, end: 90, length: 60 }] } },
    ];
    const card = makeCard({ name: 'Coach Saturdays', folder: '/clips/Coach Saturdays', status: 'review', output, batchId: 1, passId: 11 });
    const api = {
      cards: vi.fn().mockResolvedValue([card]),
      approve: vi.fn(), runAgain: vi.fn(), resolve: vi.fn(),
      pipelines: vi.fn().mockResolvedValue([]),
      outputUrl: (id: number) => `/api/production/passes/${id}/output`,
      batchDetail: vi.fn().mockResolvedValue({ batch: { name: 'Coach Saturdays batch' }, passes: [{ id: 11, stages }] }),
      passLog: vi.fn().mockResolvedValue({ lines: [], entries: [] }),
    };
    render(<ReviewRoute api={api as unknown as ProductionApi} cardId={11} onBack={vi.fn()} />);
    const region = await screen.findByRole('region', { name: 'Render timeline' });
    expect(within(region).getByText('class_01.mp4')).toBeInTheDocument();
    expect(within(region).getAllByRole('img', { name: /^Action clip/ })).toHaveLength(1);
  });

  it('puts the batch between Production and the card in the path, and goes back to the batch', async () => {
    const { onBack } = setup(11, [makeCard({ name: 'Coach Saturdays', folder: '/clips/Coach Saturdays', status: 'review', output, batchId: 1, passId: 11 })]);
    await screen.findByRole('heading', { name: 'Coach Saturdays' });
    fireEvent.click(screen.getByRole('button', { name: 'Batch' }));
    expect(onBack).toHaveBeenLastCalledWith(1);
  });

  it('approves the newest pass, reloads the batch and shows the new state', async () => {
    const review = makeCard({ name: 'A', status: 'review', output, batchId: 1, passId: 11 });
    const { api } = setup(11, [review], [{ ...review, status: 'approved' }]);
    fireEvent.click(await screen.findByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(within(page()).getByText('Approved')).toBeInTheDocument());
    expect(api.approve).toHaveBeenCalledWith(11);
    expect(api.cards).toHaveBeenCalledTimes(2);
  });

  it('sends only one request when Approve is clicked twice', { tags: ['full'] }, async () => {
    const { api } = setup(11, [makeCard({ name: 'A', status: 'review', output, batchId: 1, passId: 11 })]);
    api.approve.mockImplementation(() => new Promise(() => undefined));
    const approve = await screen.findByRole('button', { name: 'Approve' });
    fireEvent.click(approve);
    fireEvent.click(approve);
    expect(api.approve).toHaveBeenCalledTimes(1);
  });

  it('shows the server message on the page and keeps the page open', { tags: ['full'] }, async () => {
    const { api } = setup(11, [makeCard({ name: 'A', status: 'review', output, batchId: 1, passId: 11 })]);
    api.approve.mockRejectedValue(new Error('A newer pass exists for this batch.'));
    fireEvent.click(await screen.findByRole('button', { name: 'Approve' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('A newer pass exists for this batch.');
    expect(page()).toBeInTheDocument();
  });

  it('sends the chosen way out of a blocked batch', async () => {
    const { api } = setup(21, [makeCard({ name: 'B', status: 'blocked', blockedReason: 'Over', blockedChoices: ['keep_first'], batchId: 1, passId: 21 })]);
    fireEvent.click(await screen.findByRole('button', { name: 'Keep the first parts and trim the last' }));
    await act(async () => undefined);
    expect(api.resolve).toHaveBeenCalledWith(21, 'keep_first');
  });

  it('runs this card again on the pipeline picked, and only this card', { tags: ['full'] }, async () => {
    const card = makeCard({ name: 'C', status: 'review', output, pipelineId: 1, batchId: 7, passId: 31 });
    const { api } = setup(31, [card]);
    fireEvent.click(await screen.findByRole('button', { name: 'Run this card again' }));
    await act(async () => undefined);
    expect(api.runCard).toHaveBeenCalledWith(31, 1);
    expect(api.runAgain).not.toHaveBeenCalled();
  });

  it('offers no batch-wide run again on the card page', { tags: ['full'] }, async () => {
    const { api } = setup(31, [makeCard({ name: 'C', status: 'failed', error: 'Boom', batchId: 7, passId: 31 })]);
    await screen.findByRole('main', { name: 'Review' });
    expect(screen.queryByRole('button', { name: 'Run again' })).toBeNull();
    expect(screen.queryByLabelText('Pipeline for the next pass')).toBeNull();
    expect(api.runAgain).not.toHaveBeenCalled();
  });

  describe('clips and segments list', () => {
    const at = '2026-11-20T10:00:00Z';
    const stages = [
      { key: 'scan_folder', title: 'Scan folder', status: 'done', startedAt: at, finishedAt: null, details: { kind: 'clips', total: 420, clips: [{ name: 'class_01.mp4', start: 0, end: 300, length: 300 }, { name: 'class_02.mp4', start: 0, end: 120, length: 120 }] } },
      { key: 'detect_action', title: 'Detect action', status: 'done', startedAt: at, finishedAt: null, details: { kind: 'clips', total: 60, clips: [{ name: 'class_01.mp4', start: 30, end: 90, length: 60 }] } },
    ];
    function listPage(overrides: Record<string, unknown> = {}, extra: Partial<BatchCard> = {}) {
      const card = makeCard({ name: 'Coach Saturdays', folder: '/clips/Coach Saturdays', status: 'review', output, batchId: 1, passId: 11, ...extra });
      const api = {
        cards: vi.fn().mockResolvedValue([card]),
        approve: vi.fn(), runAgain: vi.fn(), resolve: vi.fn(),
        pipelines: vi.fn().mockResolvedValue([]),
        outputUrl: (id: number) => `/api/production/passes/${id}/output`,
        batchDetail: vi.fn().mockResolvedValue({ batch: { name: 'Coach Saturdays batch' }, passes: [{ id: 11, stages, overrides }] }),
        passLog: vi.fn().mockResolvedValue({ lines: [], entries: [] }),
        saveTrims: vi.fn().mockResolvedValue({}),
        resetTrims: vi.fn().mockResolvedValue({}),
        rerunFrom: vi.fn().mockResolvedValue({}),
        resendCuts: vi.fn(),
      };
      render(<ReviewRoute api={api as unknown as ProductionApi} cardId={11} onBack={vi.fn()} />);
      return api;
    }

    it('shows every clip as a heading, with each segment as its own row in m:ss.s', async () => {
      listPage();
      const list = await screen.findByRole('region', { name: 'Clips and segments' });
      expect(await within(list).findByRole('heading', { name: 'class_01.mp4' })).toBeInTheDocument();
      expect(within(list).getByRole('heading', { name: 'class_02.mp4' })).toBeInTheDocument();
      expect(within(list).getAllByRole('listitem')).toHaveLength(1);
      expect(within(list).getByRole('textbox', { name: 'In point, class_01.mp4 segment 1' })).toHaveValue('0:30.0');
      expect(within(list).getByRole('textbox', { name: 'Out point, class_01.mp4 segment 1' })).toHaveValue('1:30.0');
    });

    it('shows the AI cut for a clip with no segments of its own, and the card own cut when it has one', async () => {
      listPage({ apply_trims: { trims: { 'class_01.mp4': [{ start: 10, end: 20 }] } } });
      const list = await screen.findByRole('region', { name: 'Clips and segments' });
      expect(await within(list).findByRole('heading', { name: 'class_01.mp4' })).toBeInTheDocument();
      expect(within(list).getByRole('textbox', { name: 'In point, class_01.mp4 segment 1' })).toHaveValue('0:10.0');
      expect(within(list).getByRole('textbox', { name: 'Out point, class_01.mp4 segment 1' })).toHaveValue('0:20.0');
      expect(within(list).queryByRole('textbox', { name: 'In point, class_01.mp4 segment 2' })).toBeNull();
    });

    it('does not open a separate editor when a segment or clip is clicked', async () => {
      listPage();
      const list = await screen.findByRole('region', { name: 'Clips and segments' });
      fireEvent.click(await within(list).findByRole('textbox', { name: 'In point, class_01.mp4 segment 1' }));
      fireEvent.click(within(list).getByRole('heading', { name: 'class_01.mp4' }));
      expect(screen.queryByRole('region', { name: 'Clip player' })).toBeNull();
    });

    it('takes a typed time into the point, and refuses an invalid or out-of-clip one next to its field', async () => {
      const api = listPage();
      const list = await screen.findByRole('region', { name: 'Clips and segments' });
      const inField = await within(list).findByRole('textbox', { name: 'In point, class_01.mp4 segment 1' });
      fireEvent.change(inField, { target: { value: '0:12.5' } });
      fireEvent.blur(inField);
      expect(inField).toHaveValue('0:12.5');
      expect(within(list).queryByRole('alert')).toBeNull();
      fireEvent.change(inField, { target: { value: 'soon' } });
      fireEvent.blur(inField);
      expect(within(list).getByRole('alert')).toHaveTextContent('Type a time like 1:05.3');
      const outField = within(list).getByRole('textbox', { name: 'Out point, class_01.mp4 segment 1' });
      fireEvent.change(outField, { target: { value: '6:00.0' } });
      fireEvent.blur(outField);
      expect(within(list).getAllByRole('alert').map((node) => node.textContent).join(' ')).toContain('outside the clip');
      expect(api.saveTrims).not.toHaveBeenCalled();
    });

    it('moves a point by a tenth of a second with plus and minus, and stops at the clip start', async () => {
      listPage();
      const list = await screen.findByRole('region', { name: 'Clips and segments' });
      fireEvent.click(await within(list).findByRole('button', { name: 'Plus 0.1 second, out point, class_01.mp4 segment 1' }));
      expect(within(list).getByRole('textbox', { name: 'Out point, class_01.mp4 segment 1' })).toHaveValue('1:30.1');
      fireEvent.click(within(list).getByRole('button', { name: 'Minus 0.1 second, in point, class_01.mp4 segment 1' }));
      expect(within(list).getByRole('textbox', { name: 'In point, class_01.mp4 segment 1' })).toHaveValue('0:29.9');
      const inField = within(list).getByRole('textbox', { name: 'In point, class_01.mp4 segment 1' });
      fireEvent.change(inField, { target: { value: '0:00.0' } });
      fireEvent.blur(inField);
      fireEvent.click(within(list).getByRole('button', { name: 'Minus 0.1 second, in point, class_01.mp4 segment 1' }));
      expect(inField).toHaveValue('0:00.0');
    });

    it('resets one segment to the AI cut and leaves the other segments as they are', async () => {
      listPage();
      const list = await screen.findByRole('region', { name: 'Clips and segments' });
      const inField = await within(list).findByRole('textbox', { name: 'In point, class_01.mp4 segment 1' });
      fireEvent.change(inField, { target: { value: '0:40.0' } });
      fireEvent.blur(inField);
      expect(inField).toHaveValue('0:40.0');
      fireEvent.click(within(list).getByRole('button', { name: 'Reset segment 1, class_01.mp4' }));
      expect(within(list).getByRole('textbox', { name: 'In point, class_01.mp4 segment 1' })).toHaveValue('0:30.0');
    });

    it('resets a whole clip to the AI cut, through the reset of its saved trims', async () => {
      const api = listPage({ apply_trims: { trims: { 'class_01.mp4': [{ start: 10, end: 20 }] } } });
      const list = await screen.findByRole('region', { name: 'Clips and segments' });
      expect(within(list).getByRole('textbox', { name: 'In point, class_01.mp4 segment 1' })).toHaveValue('0:10.0');
      fireEvent.click(within(list).getByRole('button', { name: 'Reset clip class_01.mp4' }));
      await waitFor(() => expect(api.resetTrims).toHaveBeenCalledWith(11, 'class_01.mp4'));
      expect(api.saveTrims).not.toHaveBeenCalled();
    });

    it('shows each segment as the AI cut or as the card own cut', async () => {
      listPage({ apply_trims: { trims: { 'class_01.mp4': [{ start: 10, end: 20 }] } } });
      const list = await screen.findByRole('region', { name: 'Clips and segments' });
      expect(await within(list).findByText('Yours')).toBeInTheDocument();
      expect(within(list).getByText('Your cut')).toBeInTheDocument();
    });

    it('saves the changed points, then re-renders only this card from its trims stage, without asking the model', async () => {
      const api = listPage({}, { pipelineKeys: ['scan_folder', 'detect_action', 'apply_trims', 'render_output'] });
      const list = await screen.findByRole('region', { name: 'Clips and segments' });
      fireEvent.click(await within(list).findByRole('button', { name: 'Minus 0.1 second, in point, class_01.mp4 segment 1' }));
      fireEvent.click(within(list).getByRole('button', { name: 'Save and re-render this card' }));
      await waitFor(() => expect(api.rerunFrom).toHaveBeenCalledWith(11, 2));
      expect(api.saveTrims).toHaveBeenCalledWith(11, 'class_01.mp4', [{ start: 29.9, end: 90 }]);
      expect(api.saveTrims.mock.invocationCallOrder[0]).toBeLessThan(api.rerunFrom.mock.invocationCallOrder[0]);
      expect(api.resendCuts).not.toHaveBeenCalled();
    });

    it('does not offer save and re-render on a pipeline with no trims stage', async () => {
      listPage({}, { pipelineKeys: ['scan_folder', 'detect_action', 'render_output'] });
      const list = await screen.findByRole('region', { name: 'Clips and segments' });
      expect(await within(list).findByRole('button', { name: 'Save' })).toBeInTheDocument();
      expect(within(list).queryByRole('button', { name: 'Save and re-render this card' })).toBeNull();
    });

    it('locks every cut control and says why while the card runs', async () => {
      listPage({}, { status: 'running', pipelineKeys: ['scan_folder', 'detect_action', 'apply_trims', 'render_output'] });
      const list = await screen.findByRole('region', { name: 'Clips and segments' });
      expect(await within(list).findByRole('textbox', { name: 'In point, class_01.mp4 segment 1' })).toBeDisabled();
      expect(within(list).getByRole('button', { name: 'Minus 0.1 second, in point, class_01.mp4 segment 1' })).toBeDisabled();
      expect(within(list).getByRole('button', { name: 'Reset segment 1, class_01.mp4' })).toBeDisabled();
      expect(within(list).getByRole('button', { name: 'Save' })).toBeDisabled();
      expect(within(list).getByRole('button', { name: 'Save and re-render this card' })).toBeDisabled();
      expect(within(list).getByText('The cuts can change when the card stops.')).toBeInTheDocument();
    });

    it('shows a failed save next to the Save buttons, not on the page', async () => {
      const api = listPage();
      const list = await screen.findByRole('region', { name: 'Clips and segments' });
      api.saveTrims.mockRejectedValueOnce(new Error('The trims could not be stored.'));
      fireEvent.click(await within(list).findByRole('button', { name: 'Minus 0.1 second, in point, class_01.mp4 segment 1' }));
      fireEvent.click(within(list).getByRole('button', { name: 'Save' }));
      expect(await within(list).findByRole('alert')).toHaveTextContent('The trims could not be stored.');
      expect(api.rerunFrom).not.toHaveBeenCalled();
    });

    it('saves the changed points for the changed clip, without re-rendering the card', async () => {
      const api = listPage();
      const list = await screen.findByRole('region', { name: 'Clips and segments' });
      const save = within(list).getByRole('button', { name: 'Save' });
      expect(save).toBeDisabled();
      fireEvent.click(await within(list).findByRole('button', { name: 'Minus 0.1 second, in point, class_01.mp4 segment 1' }));
      fireEvent.click(save);
      await waitFor(() => expect(api.saveTrims).toHaveBeenCalledWith(11, 'class_01.mp4', [{ start: 29.9, end: 90 }]));
      expect(api.saveTrims).toHaveBeenCalledTimes(1);
      expect(api.rerunFrom).not.toHaveBeenCalled();
    });
  });

  it('follows the batch when a refresh brings a new state', { tags: ['full'] }, async () => {
    vi.useFakeTimers();
    const running = makeCard({ name: 'D', status: 'running', stageTitle: 'Render', stagePosition: 5, batchId: 4, passId: 41 });
    setup(41, [running], [{ ...running, status: 'review', output }]);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByText('Render · stage 5 of 5')).toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(2100); });
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument();
  });

  it('says so when the batch is no longer on the board', { tags: ['full'] }, async () => {
    vi.useFakeTimers();
    setup(99, [makeCard({ name: 'E', status: 'review', output, batchId: 5 })]);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByText('This batch is no longer on the board.')).toBeInTheDocument();
  });

  it('drops an old action error when a refresh brings a different pass', { tags: ['full'] }, async () => {
    vi.useFakeTimers();
    const review = makeCard({ name: 'G', status: 'review', output, batchId: 7, passId: 71 });
    const { api } = setup(71, [review], [{ ...review, passId: 72, status: 'running', stageTitle: 'Scan folder', stagePosition: 1, output: null }]);
    api.approve.mockRejectedValue(new Error('A newer pass exists for this batch.'));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByRole('alert')).toHaveTextContent('A newer pass exists');
    await act(async () => { await vi.advanceTimersByTimeAsync(10100); });
    expect(screen.queryByText(/A newer pass exists/)).toBeNull();
  });

  it('opens a clip from the library in the sidebar, and goes back to the output', async () => {
    const stages = [
      { key: 'scan_folder', title: 'Scan folder', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 6, clips: [{ name: 'class_01.mp4', start: 0, end: 6, length: 6 }] } },
      { key: 'detect_action', title: 'Detect action', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 2, clips: [{ name: 'class_01.mp4', start: 1, end: 3, length: 2 }] } },
    ];
    const card = makeCard({ name: 'Coach Saturdays', folder: '/clips/Coach Saturdays', status: 'review', output, batchId: 1, passId: 11 });
    const api = {
      cards: vi.fn().mockResolvedValue([card]),
      approve: vi.fn(), runAgain: vi.fn(), resolve: vi.fn(), cardActions: vi.fn(),
      pipelines: vi.fn().mockResolvedValue([]),
      outputUrl: (id: number) => `/api/production/passes/${id}/output`,
      clipUrl: (id: number, clip: string) => `/api/production/passes/${id}/clip?clip=${clip}`,
      saveTrims: vi.fn(), resetTrims: vi.fn(),
      batchDetail: vi.fn().mockResolvedValue({ batch: { name: 'Coach Saturdays batch' }, passes: [{ id: 11, stages, overrides: {} }] }),
      passLog: vi.fn().mockResolvedValue({ lines: [], entries: [] }),
    };
    render(<ReviewRoute api={api as unknown as ProductionApi} cardId={11} onBack={vi.fn()} />);
    // the clip list row (inside its list item), not the timeline's bar for the same video
    fireEvent.click((await screen.findAllByRole('button', { name: /class_01\.mp4/ })).find((button) => button.closest('li') && !button.getAttribute('aria-label')) as HTMLElement);
    // the open clip takes the top panel, and the output is hidden while it is open
    const top = screen.getByRole('region', { name: 'Top panel' });
    expect(await within(top).findByRole('region', { name: 'Clip player' })).toHaveTextContent('class_01.mp4');
    expect(document.querySelectorAll('video')).toHaveLength(1);
    expect(top.querySelector('video')?.getAttribute('src')).toContain('/clip?clip=');
    // its settings are in the right column
    expect(screen.getByRole('complementary', { name: 'Output' })).toContainElement(screen.getByRole('region', { name: 'Clip settings' }));
    fireEvent.click(screen.getByRole('button', { name: 'Back to output' }));
    expect(screen.queryByRole('region', { name: 'Clip player' })).toBeNull();
    expect(screen.getByRole('region', { name: 'Top panel' }).querySelector('video')).toHaveAttribute('src', '/api/production/passes/11/output');
    expect(screen.getByRole('complementary', { name: 'Output' })).not.toContainElement(screen.queryByRole('region', { name: 'Clip settings' }) as HTMLElement);
  });

  it('keeps Repost disabled while the trims and source match the last queued record', async () => {
    const stages = [
      { key: 'scan_folder', title: 'Scan folder', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 6, clips: [{ name: 'class_01.mp4', start: 0, end: 6, length: 6 }] } },
      { key: 'apply_trims', title: 'Apply my trims', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 1, clips: [{ name: 'class_01.mp4', start: 1, end: 3, length: 2 }] } },
    ];
    const trims = { 'class_01.mp4': [{ start: 1, end: 3 }] };
    const card = makeCard({
      name: 'Coach Saturdays', folder: '/clips/Coach Saturdays', status: 'approved', output, batchId: 1, passId: 11,
      pipelineKeys: ['scan_folder', 'apply_trims', 'postiz_export'], changed: [false, true, false],
    });
    const api = {
      cards: vi.fn().mockResolvedValue([card]),
      approve: vi.fn(), runAgain: vi.fn(), resolve: vi.fn(), cardActions: vi.fn(), rerunFrom: vi.fn(),
      exportRecord: vi.fn().mockResolvedValue({ kind: 'post', status: 'queued' }),
      queuedExport: vi.fn().mockResolvedValue({ kind: 'post', status: 'queued', trims, source: '' }),
      pipelines: vi.fn().mockResolvedValue([]),
      outputUrl: (id: number) => `/api/production/passes/${id}/output`,
      clipUrl: (id: number, clip: string) => `/api/production/passes/${id}/clip?clip=${clip}`,
      saveTrims: vi.fn(), resetTrims: vi.fn(),
      batchDetail: vi.fn().mockResolvedValue({ batch: { name: 'Coach Saturdays batch' }, passes: [{ id: 11, stages, overrides: { apply_trims: { trims } } }] }),
      passLog: vi.fn().mockResolvedValue({ lines: [], entries: [] }),
    };
    render(<ReviewRoute api={api as unknown as ProductionApi} cardId={11} onBack={vi.fn()} />);
    fireEvent.click((await screen.findAllByRole('button', { name: /class_01\.mp4/ })).find((button) => button.closest('li') && !button.getAttribute('aria-label')) as HTMLElement);
    expect(await screen.findByRole('button', { name: 'Repost' })).toBeDisabled();
  });

  it('enables Repost when the trims differ from the last queued record, or that record has no cut saved', async () => {
    const stages = [
      { key: 'scan_folder', title: 'Scan folder', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 6, clips: [{ name: 'class_01.mp4', start: 0, end: 6, length: 6 }] } },
      { key: 'apply_trims', title: 'Apply my trims', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 1, clips: [{ name: 'class_01.mp4', start: 1, end: 3, length: 2 }] } },
    ];
    const card = makeCard({
      name: 'Coach Saturdays', folder: '/clips/Coach Saturdays', status: 'approved', output, batchId: 1, passId: 11,
      pipelineKeys: ['scan_folder', 'apply_trims', 'postiz_export'], changed: [false, false, false],
    });
    const apiFor = (queued: object) => ({
      cards: vi.fn().mockResolvedValue([card]),
      approve: vi.fn(), runAgain: vi.fn(), resolve: vi.fn(), cardActions: vi.fn(), rerunFrom: vi.fn(),
      exportRecord: vi.fn().mockResolvedValue({ kind: 'post', status: 'queued' }),
      queuedExport: vi.fn().mockResolvedValue(queued),
      pipelines: vi.fn().mockResolvedValue([]),
      outputUrl: (id: number) => `/api/production/passes/${id}/output`,
      clipUrl: (id: number, clip: string) => `/api/production/passes/${id}/clip?clip=${clip}`,
      saveTrims: vi.fn(), resetTrims: vi.fn(),
      batchDetail: vi.fn().mockResolvedValue({ batch: { name: 'Coach Saturdays batch' }, passes: [{ id: 11, stages, overrides: { apply_trims: { trims: { 'class_01.mp4': [{ start: 1, end: 3 }] } } } }] }),
      passLog: vi.fn().mockResolvedValue({ lines: [], entries: [] }),
    });
    // the queued record kept no trims: an older record counts as changed
    const older = render(<ReviewRoute api={apiFor({ kind: 'post', status: 'queued', trims: null, source: null }) as unknown as ProductionApi} cardId={11} onBack={vi.fn()} />);
    fireEvent.click((await screen.findAllByRole('button', { name: /class_01\.mp4/ })).find((button) => button.closest('li') && !button.getAttribute('aria-label')) as HTMLElement);
    expect(await screen.findByRole('button', { name: 'Repost' })).toBeEnabled();
    older.unmount();
    // the queued record kept different trims: the card's cut changed since it was queued
    render(<ReviewRoute api={apiFor({ kind: 'post', status: 'queued', trims: {}, source: '' }) as unknown as ProductionApi} cardId={11} onBack={vi.fn()} />);
    fireEvent.click((await screen.findAllByRole('button', { name: /class_01\.mp4/ })).find((button) => button.closest('li') && !button.getAttribute('aria-label')) as HTMLElement);
    expect(await screen.findByRole('button', { name: 'Repost' })).toBeEnabled();
  });

  it('reposts a sent card from its apply-trims stage, and only after the replace is confirmed', async () => {
    const stages = [
      { key: 'scan_folder', title: 'Scan folder', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 6, clips: [{ name: 'class_01.mp4', start: 0, end: 6, length: 6 }] } },
      { key: 'apply_trims', title: 'Apply my trims', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 1, clips: [{ name: 'class_01.mp4', start: 1, end: 3, length: 2 }] } },
    ];
    const card = makeCard({
      name: 'Coach Saturdays', folder: '/clips/Coach Saturdays', status: 'approved', output, batchId: 1, passId: 11,
      pipelineKeys: ['scan_folder', 'apply_trims', 'postiz_export'], changed: [false, true, false],
    });
    const rerunFrom = vi.fn()
      .mockRejectedValueOnce(new Error('This run replaces the video on 2 channels queued in Postiz. Only the video changes'))
      .mockResolvedValue({});
    const api = {
      cards: vi.fn().mockResolvedValue([card]),
      approve: vi.fn(), runAgain: vi.fn(), resolve: vi.fn(), cardActions: vi.fn(), rerunFrom,
      exportRecord: vi.fn().mockResolvedValue({ kind: 'post', status: 'queued' }),
      queuedExport: vi.fn().mockResolvedValue({ kind: 'post', status: 'queued', trims: null, source: null }),
      pipelines: vi.fn().mockResolvedValue([]),
      outputUrl: (id: number) => `/api/production/passes/${id}/output`,
      clipUrl: (id: number, clip: string) => `/api/production/passes/${id}/clip?clip=${clip}`,
      saveTrims: vi.fn(), resetTrims: vi.fn(),
      batchDetail: vi.fn().mockResolvedValue({ batch: { name: 'Coach Saturdays batch' }, passes: [{ id: 11, stages, overrides: {} }] }),
      passLog: vi.fn().mockResolvedValue({ lines: [], entries: [] }),
    };
    render(<ReviewRoute api={api as unknown as ProductionApi} cardId={11} onBack={vi.fn()} />);
    fireEvent.click((await screen.findAllByRole('button', { name: /class_01\.mp4/ })).find((button) => button.closest('li') && !button.getAttribute('aria-label')) as HTMLElement);
    fireEvent.click(await screen.findByRole('button', { name: 'Repost' }));
    // the server asks first: nothing is replaced until the user confirms
    const ask = await screen.findByRole('dialog', { name: 'Replace the video in Postiz?' });
    expect(rerunFrom).toHaveBeenLastCalledWith(11, 1);
    fireEvent.click(within(ask).getByRole('button', { name: 'Replace in Postiz' }));
    await waitFor(() => expect(rerunFrom).toHaveBeenLastCalledWith(11, 1, true));
  });

  it('rolls a sent card back to its previous cut through the repost path, and asks first like a repost', async () => {
    const stages = [
      { key: 'scan_folder', title: 'Scan folder', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 6, clips: [{ name: 'class_01.mp4', start: 0, end: 6, length: 6 }] } },
      { key: 'apply_trims', title: 'Apply my trims', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 1, clips: [{ name: 'class_01.mp4', start: 1, end: 3, length: 2 }] } },
    ];
    const card = makeCard({
      name: 'Coach Saturdays', folder: '/clips/Coach Saturdays', status: 'approved', output, batchId: 1, passId: 11,
      pipelineKeys: ['scan_folder', 'apply_trims', 'postiz_export'], changed: [false, false, false], hasPreviousCut: true,
    });
    const rerunFrom = vi.fn()
      .mockRejectedValueOnce(new Error('This run replaces the video on 2 channels queued in Postiz. Only the video changes'))
      .mockResolvedValue({});
    const api = {
      cards: vi.fn().mockResolvedValue([card]),
      approve: vi.fn(), runAgain: vi.fn(), resolve: vi.fn(), cardActions: vi.fn(), rerunFrom,
      exportRecord: vi.fn().mockResolvedValue({ kind: 'post', status: 'queued' }),
      queuedExport: vi.fn().mockResolvedValue({ kind: 'post', status: 'queued', trims: {}, source: '' }),
      pipelines: vi.fn().mockResolvedValue([]),
      outputUrl: (id: number) => `/api/production/passes/${id}/output`,
      clipUrl: (id: number, clip: string) => `/api/production/passes/${id}/clip?clip=${clip}`,
      saveTrims: vi.fn(), resetTrims: vi.fn(),
      batchDetail: vi.fn().mockResolvedValue({ batch: { name: 'Coach Saturdays batch' }, passes: [{ id: 11, stages, overrides: {} }] }),
      passLog: vi.fn().mockResolvedValue({ lines: [], entries: [] }),
    };
    render(<ReviewRoute api={api as unknown as ProductionApi} cardId={11} onBack={vi.fn()} />);
    fireEvent.click((await screen.findAllByRole('button', { name: /class_01\.mp4/ })).find((button) => button.closest('li') && !button.getAttribute('aria-label')) as HTMLElement);
    fireEvent.click(await screen.findByRole('button', { name: 'Roll back to the previous cut' }));
    const ask = await screen.findByRole('dialog', { name: 'Replace the video in Postiz?' });
    expect(rerunFrom).toHaveBeenLastCalledWith(11, 1, false, undefined, true);
    fireEvent.click(within(ask).getByRole('button', { name: 'Replace in Postiz' }));
    await waitFor(() => expect(rerunFrom).toHaveBeenLastCalledWith(11, 1, true, undefined, true));
  });

  it('offers no roll back when the card keeps no previous cut', async () => {
    const stages = [
      { key: 'scan_folder', title: 'Scan folder', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 6, clips: [{ name: 'class_01.mp4', start: 0, end: 6, length: 6 }] } },
      { key: 'apply_trims', title: 'Apply my trims', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 1, clips: [{ name: 'class_01.mp4', start: 1, end: 3, length: 2 }] } },
    ];
    const card = makeCard({
      name: 'Coach Saturdays', folder: '/clips/Coach Saturdays', status: 'approved', output, batchId: 1, passId: 11,
      pipelineKeys: ['scan_folder', 'apply_trims', 'postiz_export'], changed: [false, false, false], hasPreviousCut: false,
    });
    const api = {
      cards: vi.fn().mockResolvedValue([card]),
      approve: vi.fn(), runAgain: vi.fn(), resolve: vi.fn(), cardActions: vi.fn(), rerunFrom: vi.fn(),
      exportRecord: vi.fn().mockResolvedValue({ kind: 'post', status: 'queued' }),
      queuedExport: vi.fn().mockResolvedValue({ kind: 'post', status: 'queued', trims: {}, source: '' }),
      pipelines: vi.fn().mockResolvedValue([]),
      outputUrl: (id: number) => `/api/production/passes/${id}/output`,
      clipUrl: (id: number, clip: string) => `/api/production/passes/${id}/clip?clip=${clip}`,
      saveTrims: vi.fn(), resetTrims: vi.fn(),
      batchDetail: vi.fn().mockResolvedValue({ batch: { name: 'Coach Saturdays batch' }, passes: [{ id: 11, stages, overrides: {} }] }),
      passLog: vi.fn().mockResolvedValue({ lines: [], entries: [] }),
    };
    render(<ReviewRoute api={api as unknown as ProductionApi} cardId={11} onBack={vi.fn()} />);
    fireEvent.click((await screen.findAllByRole('button', { name: /class_01\.mp4/ })).find((button) => button.closest('li') && !button.getAttribute('aria-label')) as HTMLElement);
    expect(await screen.findByRole('button', { name: 'Repost' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Roll back to the previous cut' })).toBeNull();
  });

  it('reposts a sent card with a new source video from the scan, and asks first like a trims repost', async () => {
    const stages = [
      { key: 'scan_folder', title: 'Scan folder', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 6, clips: [{ name: 'class_01.mp4', start: 0, end: 6, length: 6 }] } },
      { key: 'apply_trims', title: 'Apply my trims', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 1, clips: [{ name: 'class_01.mp4', start: 1, end: 3, length: 2 }] } },
    ];
    const card = makeCard({
      name: 'Coach Saturdays', folder: '/clips/Coach Saturdays', status: 'approved', output, batchId: 1, passId: 11,
      pipelineKeys: ['scan_folder', 'apply_trims', 'postiz_export'], changed: [false, false, false],
    });
    const rerunFrom = vi.fn()
      .mockRejectedValueOnce(new Error('This run replaces the video on 2 channels queued in Postiz. Only the video changes'))
      .mockResolvedValue({});
    const api = {
      cards: vi.fn().mockResolvedValue([card]),
      approve: vi.fn(), runAgain: vi.fn(), resolve: vi.fn(), cardActions: vi.fn(), rerunFrom,
      exportRecord: vi.fn().mockResolvedValue({ kind: 'post', status: 'queued' }),
      queuedExport: vi.fn().mockResolvedValue({ kind: 'post', status: 'queued', trims: {}, source: '' }),
      sourceChoices: vi.fn().mockResolvedValue({ current: '', options: ['class_01.mp4', 'class_02.mp4'] }),
      pipelines: vi.fn().mockResolvedValue([]),
      outputUrl: (id: number) => `/api/production/passes/${id}/output`,
      clipUrl: (id: number, clip: string) => `/api/production/passes/${id}/clip?clip=${clip}`,
      saveTrims: vi.fn(), resetTrims: vi.fn(),
      batchDetail: vi.fn().mockResolvedValue({ batch: { name: 'Coach Saturdays batch' }, passes: [{ id: 11, stages, overrides: {} }] }),
      passLog: vi.fn().mockResolvedValue({ lines: [], entries: [] }),
    };
    render(<ReviewRoute api={api as unknown as ProductionApi} cardId={11} onBack={vi.fn()} />);
    fireEvent.click((await screen.findAllByRole('button', { name: /class_01\.mp4/ })).find((button) => button.closest('li') && !button.getAttribute('aria-label')) as HTMLElement);
    expect(await screen.findByRole('button', { name: 'Repost' })).toBeDisabled();
    fireEvent.change(await screen.findByRole('combobox', { name: 'Source video' }), { target: { value: 'class_02.mp4' } });
    expect(screen.getByRole('button', { name: 'Repost' })).toBeEnabled();
    fireEvent.click(screen.getByRole('button', { name: 'Repost' }));
    const ask = await screen.findByRole('dialog', { name: 'Replace the video in Postiz?' });
    // the new source runs from the scan, which is stage 0, and the chosen video goes with the run
    expect(rerunFrom).toHaveBeenLastCalledWith(11, 0, false, 'class_02.mp4');
    fireEvent.click(within(ask).getByRole('button', { name: 'Replace in Postiz' }));
    await waitFor(() => expect(rerunFrom).toHaveBeenLastCalledWith(11, 0, true, 'class_02.mp4'));
  });
});
