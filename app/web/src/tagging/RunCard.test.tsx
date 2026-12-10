import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { RunCard } from './RunCard';
import type { RunPreview, TaggingOptions } from './lib/api';
import { SAVED_OPTIONS, fakeRunApi, makeRun } from './testing/fakeRunApi';

function setup(initial = null as ReturnType<typeof makeRun> | null, options: Partial<TaggingOptions> = {}) {
  const runs = fakeRunApi(initial);
  const api = { ...runs, options: vi.fn(async () => ({ ...SAVED_OPTIONS, ...options }) as TaggingOptions) };
  const onProgress = vi.fn();
  const view = render(<RunCard api={api} onProgress={onProgress} />);
  return { runs, api, onProgress, ...view };
}

/** Previews for a library with 40 new files and 60 out of date ones: 100 together. */
const preview = (files: number, extra: Partial<RunPreview> = {}): RunPreview => ({ files, images: files, videos: 0, folders: 1, requests: files, imagesSent: files, pending: 40, stale: 60, ...extra });
const STALE_PREVIEWS = { pending: preview(40), retag: preview(60), all: preview(100) };

function setupWithStale() {
  const runs = fakeRunApi(null, STALE_PREVIEWS.pending, STALE_PREVIEWS);
  const api = { ...runs, options: vi.fn(async () => ({ ...SAVED_OPTIONS }) as TaggingOptions) };
  render(<RunCard api={api} onProgress={() => undefined} />);
  return runs;
}

const tickPoll = async (ms = 2000) => { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); };

describe('RunCard', () => {
  describe('choosing what to tag', () => {
    it('offers no choice while no file is out of date', async () => {
      setup();
      fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
      const dialog = await screen.findByRole('dialog', { name: 'Tag now' });
      expect(within(dialog).queryByRole('radio')).toBeNull();
    });

    it('offers new files only, out of date files only, or both, with their numbers and new files only chosen', async () => {
      setupWithStale();
      fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
      const dialog = await screen.findByRole('dialog', { name: 'Tag now' });
      expect(within(dialog).getByRole('radio', { name: 'New files only (40)' })).toBeChecked();
      expect(within(dialog).getByRole('radio', { name: 'Out of date files only (60)' })).not.toBeChecked();
      expect(within(dialog).getByRole('radio', { name: 'Both (100)' })).not.toBeChecked();
      expect(within(dialog).getByText(/Tag 40 files/)).toBeInTheDocument();
    });

    it('reads the preview again for the mode chosen and starts a run of that mode', async () => {
      const runs = setupWithStale();
      fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
      const dialog = await screen.findByRole('dialog', { name: 'Tag now' });
      fireEvent.click(within(dialog).getByRole('radio', { name: 'Out of date files only (60)' }));
      await waitFor(() => expect(runs.runPreview).toHaveBeenLastCalledWith('retag'));
      expect(await within(dialog).findByText(/Tag 60 files/)).toBeInTheDocument();
      expect(within(dialog).getByRole('radio', { name: 'Out of date files only (60)' })).toBeChecked();
      fireEvent.click(within(dialog).getByRole('radio', { name: 'Both (100)' }));
      expect(await within(dialog).findByText(/Tag 100 files/)).toBeInTheDocument();
      fireEvent.click(within(dialog).getByRole('button', { name: 'Start' }));
      await waitFor(() => expect(runs.startRun).toHaveBeenCalledWith('all'));
    });

    it('starts a run of new files only by default', async () => {
      const runs = setupWithStale();
      fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
      fireEvent.click(await screen.findByRole('button', { name: 'Start' }));
      await waitFor(() => expect(runs.startRun).toHaveBeenCalledWith('pending'));
    });

    it('says nothing is waiting for a choice with no files, keeps the choices, and offers no Start', async () => {
      const none = preview(0, { pending: 0, stale: 60 });
      const runs = fakeRunApi(null, none, { retag: preview(60, { pending: 0 }), all: preview(60, { pending: 0 }) });
      render(<RunCard api={{ ...runs, options: async () => ({ ...SAVED_OPTIONS }) as TaggingOptions }} onProgress={() => undefined} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
      const dialog = await screen.findByRole('dialog', { name: 'Tag now' });
      expect(within(dialog).getByText(/Nothing to tag: there are no pending files/)).toBeInTheDocument();
      expect(within(dialog).queryByRole('button', { name: 'Start' })).toBeNull();
      fireEvent.click(within(dialog).getByRole('radio', { name: 'Out of date files only (60)' }));
      expect(await within(dialog).findByRole('button', { name: 'Start' })).toBeEnabled();
    });
  });

  it('offers Tag now and nothing else while there is no run', async () => {
    setup();
    expect(await screen.findByRole('button', { name: 'Tag now' })).toBeEnabled();
    for (const name of ['Pause', 'Resume', 'Stop']) expect(screen.queryByRole('button', { name })).toBeNull();
    expect(screen.queryByRole('progressbar')).toBeNull();
  });

  it('asks for confirmation in plain words before starting, and shows the model', async () => {
    const { runs } = setup(null, { model: 'vendor/vision' });
    fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
    const dialog = await screen.findByRole('dialog', { name: 'Tag now' });
    expect(within(dialog).getByText(/Tag 1,240 files \(1,100 images, 140 videos\) from 3 folders\./)).toBeInTheDocument();
    expect(within(dialog).getByText(/About 2,060 images and videos will be sent to the model, one request per file\./)).toBeInTheDocument();
    expect(within(dialog).getByText(/The model is vendor\/vision\./)).toBeInTheDocument();
    expect(runs.startRun).not.toHaveBeenCalled();
  });

  it('says Apple Vision runs on this Mac, with nothing sent and no cost, instead of naming a model', async () => {
    setup(null, { engine: 'apple', model: 'vendor/vision' });
    fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
    const dialog = await screen.findByRole('dialog', { name: 'Tag now' });
    expect(within(dialog).getByText(/Tag 1,240 files \(1,100 images, 140 videos\) from 3 folders\./)).toBeInTheDocument();
    expect(within(dialog).getByText(/Apple Vision classifies them on this Mac\. Nothing is sent over the internet, and it costs nothing\./)).toBeInTheDocument();
    expect(within(dialog).queryByText(/The model is/)).toBeNull();
    expect(within(dialog).queryByText(/charges for each request/)).toBeNull();
  });

  it('names the pipeline model when no model is chosen', async () => {
    setup();
    fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
    expect(await screen.findByText(/The model is pipe\/model\./)).toBeInTheDocument();
  });

  it('uses the singular for one file in one folder', async () => {
    const runs = fakeRunApi(null, { files: 1, images: 1, videos: 0, folders: 1, requests: 1, imagesSent: 1, pending: 1, stale: 0 });
    render(<RunCard api={{ ...runs, options: async () => ({ ...SAVED_OPTIONS }) as TaggingOptions }} onProgress={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
    expect(await screen.findByText(/Tag 1 file \(1 image, 0 videos\) from 1 folder\./)).toBeInTheDocument();
    expect(screen.getByText(/About 1 image or video will be sent/)).toBeInTheDocument();
  });

  it('cancels without starting a run', async () => {
    const { runs } = setup();
    fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(runs.startRun).not.toHaveBeenCalled();
  });

  it('starts the run on Start and then shows its progress', async () => {
    const { runs } = setup();
    fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Start' }));
    await waitFor(() => expect(runs.startRun).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole('progressbar')).toHaveAttribute('aria-valuemax', '1240');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByRole('button', { name: 'Tag now' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Pause' })).toBeEnabled();
  });

  it('says there is nothing to tag, and offers no Start, when no file is pending', async () => {
    const runs = fakeRunApi(null, { files: 0, images: 0, videos: 0, folders: 0, requests: 0, imagesSent: 0, pending: 0, stale: 0 });
    render(<RunCard api={{ ...runs, options: async () => ({ ...SAVED_OPTIONS }) as TaggingOptions }} onProgress={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
    expect(await screen.findByText('Nothing to tag: there are no pending files. Scan a folder first.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Start' })).toBeNull();
  });

  it('shows the server message when the run cannot start', async () => {
    const runs = fakeRunApi(null);
    runs.startRun.mockRejectedValueOnce(new Error('A run is already going. Pause or stop it first'));
    render(<RunCard api={{ ...runs, options: async () => ({ ...SAVED_OPTIONS }) as TaggingOptions }} onProgress={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Start' }));
    expect(await screen.findByText('A run is already going. Pause or stop it first')).toBeInTheDocument();
  });

  it('shows progress as done, failed and skipped over the total, with the counts', async () => {
    setup(makeRun({ total: 200, done: 120, failed: 3, skipped: 2, queued: 73, running: 2 }));
    const bar = await screen.findByRole('progressbar', { name: 'Tagging progress' });
    expect(bar).toHaveAttribute('aria-valuenow', '125');
    expect(bar).toHaveAttribute('aria-valuemax', '200');
    expect(screen.getByRole('status')).toHaveTextContent('Running: 125 of 200 files handled, 2 at a time');
    const counts = screen.getByRole('list', { name: 'Run counts' });
    for (const text of ['120 tagged', '3 failed', '2 skipped', '73 waiting', '2 being tagged']) expect(within(counts).getByText(text)).toBeInTheDocument();
  });

  it('pauses and resumes', async () => {
    const { runs } = setup(makeRun());
    fireEvent.click(await screen.findByRole('button', { name: 'Pause' }));
    expect(await screen.findByRole('button', { name: 'Resume' })).toBeEnabled();
    expect(runs.pauseRun).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('status')).toHaveTextContent(/Paused/);
    expect(screen.queryByRole('button', { name: 'Pause' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Resume' }));
    expect(await screen.findByRole('button', { name: 'Pause' })).toBeEnabled();
    expect(runs.resumeRun).toHaveBeenCalledTimes(1);
  });

  it('asks before stopping, and does nothing on Cancel', async () => {
    const { runs } = setup(makeRun({ queued: 40, done: 60 }));
    fireEvent.click(await screen.findByRole('button', { name: 'Stop' }));
    const dialog = await screen.findByRole('dialog', { name: 'Stop the run?' });
    expect(within(dialog).getByText(/40 files not yet started will be skipped/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(runs.stopRun).not.toHaveBeenCalled();
  });

  it('stops the run once confirmed, then offers Tag now again', async () => {
    const { runs } = setup(makeRun({ queued: 40, done: 60 }));
    fireEvent.click(await screen.findByRole('button', { name: 'Stop' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Stop the run' }));
    await waitFor(() => expect(runs.stopRun).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole('button', { name: 'Tag now' })).toBeEnabled();
    expect(screen.getByRole('status')).toHaveTextContent(/Stopped/);
    expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull();
  });

  it('shows why a run paused itself', async () => {
    setup(makeRun({ status: 'paused', message: 'The run was paused after 5 files in a row failed for a reason that trying more files will not fix: Add your OpenRouter key in Settings. Fix it, then resume', failed: 5 }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Add your OpenRouter key in Settings');
    expect(screen.getByRole('button', { name: 'Resume' })).toBeEnabled();
  });

  it('shows the failed files with their messages in a collapsible list', async () => {
    setup(makeRun({ failed: 3, failures: [{ fileId: 9, fileName: 'clip-9.jpg', message: 'That image could not be read' }, { fileId: 4, fileName: 'clip-4.mov', message: 'That video has no length, so no frames could be taken from it' }] }));
    const details = (await screen.findByText('Failed files (3)')).closest('details')!;
    expect(details).not.toHaveAttribute('open');
    const list = within(details).getByRole('list', { name: 'Failed files' });
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent('clip-9.jpg');
    expect(items[0]).toHaveTextContent('That image could not be read');
    expect(items[1]).toHaveTextContent('clip-4.mov');
  });

  it('says only the latest are shown when more files failed than are listed', async () => {
    const failures = Array.from({ length: 20 }, (_, i) => ({ fileId: i, fileName: `f${i}.jpg`, message: 'Unreadable' }));
    setup(makeRun({ failed: 45, failures }));
    expect(await screen.findByText('Failed files (45)')).toBeInTheDocument();
    expect(screen.getByText('Showing the latest 20.')).toBeInTheDocument();
  });

  it('summarises a finished run', async () => {
    setup(makeRun({ status: 'finished', total: 10, done: 9, failed: 1, queued: 0, finishedAt: '2026-12-10T11:00:00+00:00' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Finished: 10 of 10 files handled');
    expect(screen.getByRole('button', { name: 'Tag now' })).toBeEnabled();
  });

  describe('when the first read fails', () => {
    it('shows the error with Try again, and Tag now still works; Try again reads the run', async () => {
      const runs = fakeRunApi(makeRun({ status: 'paused', done: 4 }));
      runs.currentRun.mockRejectedValueOnce(new Error('down'));
      render(<RunCard api={{ ...runs, options: async () => ({ ...SAVED_OPTIONS }) as TaggingOptions }} onProgress={() => undefined} />);
      expect(await screen.findByText('Could not read the run')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Tag now' })).toBeEnabled();
      fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
      expect(await screen.findByRole('status')).toHaveTextContent(/Paused/);
      expect(screen.queryByText('Could not read the run')).toBeNull();
    });

    it('shows the servers message when starting meets a run that is already going', async () => {
      const runs = fakeRunApi(null);
      runs.currentRun.mockRejectedValueOnce(new Error('down'));
      runs.startRun.mockRejectedValueOnce(new Error('A run is already going. Pause or stop it first'));
      render(<RunCard api={{ ...runs, options: async () => ({ ...SAVED_OPTIONS }) as TaggingOptions }} onProgress={() => undefined} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Tag now' }));
      fireEvent.click(await screen.findByRole('button', { name: 'Start' }));
      expect(await screen.findByText('A run is already going. Pause or stop it first')).toBeInTheDocument();
    });
  });

  describe('polling', () => {
    beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: false }); });
    afterEach(() => { vi.useRealTimers(); });

    it('reads the run again every 2 seconds while it is running, and shows the new counts', async () => {
      const { runs } = setup(makeRun({ total: 10, done: 1, queued: 9 }));
      await tickPoll(0);
      expect(runs.currentRun).toHaveBeenCalledTimes(1);
      runs.set(makeRun({ total: 10, done: 4, queued: 6 }));
      await tickPoll(1999);
      expect(runs.currentRun).toHaveBeenCalledTimes(1);
      await tickPoll(1);
      expect(runs.currentRun).toHaveBeenCalledTimes(2);
      expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '4');
      await tickPoll(2000);
      expect(runs.currentRun).toHaveBeenCalledTimes(3);
    });

    it('stops polling once the run is finished', async () => {
      const { runs } = setup(makeRun({ total: 10, done: 8, queued: 2 }));
      await tickPoll(0);
      runs.set(makeRun({ status: 'finished', total: 10, done: 10, queued: 0, finishedAt: 'x' }));
      await tickPoll(2000);
      expect(screen.getByRole('status')).toHaveTextContent(/Finished/);
      const calls = runs.currentRun.mock.calls.length;
      await tickPoll(10000);
      expect(runs.currentRun).toHaveBeenCalledTimes(calls);
    });

    it('does not poll while the run is paused or when there is none', async () => {
      const paused = setup(makeRun({ status: 'paused' }));
      await tickPoll(0);
      const calls = paused.runs.currentRun.mock.calls.length;
      await tickPoll(10000);
      expect(paused.runs.currentRun).toHaveBeenCalledTimes(calls);
      paused.unmount();
      const none = setup(null);
      await tickPoll(0);
      const noneCalls = none.runs.currentRun.mock.calls.length;
      await tickPoll(10000);
      expect(none.runs.currentRun).toHaveBeenCalledTimes(noneCalls);
    });

    it('starts polling when a paused run is resumed', async () => {
      const { runs } = setup(makeRun({ status: 'paused' }));
      await tickPoll(0);
      fireEvent.click(screen.getByRole('button', { name: 'Resume' }));
      await tickPoll(0);
      const calls = runs.currentRun.mock.calls.length;
      await tickPoll(2000);
      expect(runs.currentRun.mock.calls.length).toBeGreaterThan(calls);
    });

    it('clears its timer when the card goes away', async () => {
      const { runs, unmount } = setup(makeRun());
      await tickPoll(0);
      unmount();
      const calls = runs.currentRun.mock.calls.length;
      await tickPoll(10000);
      expect(runs.currentRun).toHaveBeenCalledTimes(calls);
    });

    it('tells the page when files have been tagged, at most every few seconds, and when the run ends', async () => {
      const { runs, onProgress } = setup(makeRun({ total: 100, done: 0, queued: 100 }));
      await tickPoll(0);
      expect(onProgress).not.toHaveBeenCalled();
      runs.set(makeRun({ done: 5, queued: 95 }));
      await tickPoll(2000);
      expect(onProgress).toHaveBeenCalledTimes(1);
      runs.set(makeRun({ done: 9, queued: 91 }));
      await tickPoll(2000);
      expect(onProgress).toHaveBeenCalledTimes(1); // too soon after the last
      runs.set(makeRun({ done: 15, queued: 85 }));
      await tickPoll(4000);
      expect(onProgress).toHaveBeenCalledTimes(2);
      runs.set(makeRun({ status: 'finished', done: 100, queued: 0, finishedAt: 'x' }));
      await tickPoll(2000);
      expect(onProgress).toHaveBeenCalledTimes(3); // at once when it ends, however soon
    });

    it('keeps polling after a pause while files are still finishing, then reports the final counts and stops', async () => {
      const { runs, onProgress } = setup(makeRun({ total: 10, done: 3, queued: 5, running: 2 }));
      await tickPoll(0);
      fireEvent.click(screen.getByRole('button', { name: 'Pause' }));
      await tickPoll(0);
      expect(screen.getByRole('status')).toHaveTextContent(/Paused/);
      onProgress.mockClear();
      runs.set(makeRun({ status: 'paused', total: 10, done: 4, queued: 5, running: 1 }));
      await tickPoll(2000);
      expect(screen.getByText('1 being tagged')).toBeInTheDocument();
      runs.set(makeRun({ status: 'paused', total: 10, done: 5, queued: 5, running: 0 }));
      await tickPoll(2000);
      expect(screen.getByText('0 being tagged')).toBeInTheDocument();
      expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '5');
      expect(onProgress).toHaveBeenCalled(); // the trailing change reaches the page at once, not throttled away
      const calls = runs.currentRun.mock.calls.length;
      const told = onProgress.mock.calls.length;
      await tickPoll(10000);
      expect(runs.currentRun).toHaveBeenCalledTimes(calls);
      expect(onProgress).toHaveBeenCalledTimes(told);
    });

    it('tells the page at once when a run is stopped, and keeps polling until its files are done', async () => {
      const { runs, onProgress } = setup(makeRun({ total: 10, done: 3, queued: 5, running: 2 }));
      await tickPoll(0);
      fireEvent.click(screen.getByRole('button', { name: 'Stop' }));
      await tickPoll(0);
      fireEvent.click(screen.getByRole('button', { name: 'Stop the run' }));
      await tickPoll(0);
      expect(onProgress).toHaveBeenCalledTimes(1);
      runs.set(makeRun({ status: 'stopped', total: 10, done: 5, skipped: 5, queued: 0, running: 0, finishedAt: 'x' }));
      await tickPoll(2000);
      expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '10');
      expect(onProgress).toHaveBeenCalledTimes(2);
    });

    it('clears its timer on unmount while files are still finishing after a pause', async () => {
      const { runs, unmount } = setup(makeRun({ status: 'paused', running: 2 }));
      await tickPoll(0);
      await tickPoll(2000);
      unmount();
      const calls = runs.currentRun.mock.calls.length;
      await tickPoll(10000);
      expect(runs.currentRun).toHaveBeenCalledTimes(calls);
    });

    it('says so when a poll fails, keeps the last counts, keeps polling, and clears the message on the next success', async () => {
      const { runs } = setup(makeRun({ total: 10, done: 2, queued: 8 }));
      await tickPoll(0);
      runs.currentRun.mockRejectedValueOnce(new Error('network'));
      await tickPoll(2000);
      expect(screen.getByText('Could not refresh the run. Trying again.')).toBeInTheDocument();
      expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '2');
      runs.set(makeRun({ total: 10, done: 6, queued: 4 }));
      await tickPoll(2000);
      expect(screen.queryByText('Could not refresh the run. Trying again.')).toBeNull();
      expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '6');
    });

    it('does not tell the page anything when no count changed', async () => {
      const { onProgress } = setup(makeRun({ total: 100, done: 5, queued: 95 }));
      await tickPoll(0);
      await tickPoll(8000);
      expect(onProgress).not.toHaveBeenCalled();
    });
  });
});
