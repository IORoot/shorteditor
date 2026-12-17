import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AiTestModal } from './AiTestModal';

const PROMPT = 'Find the clips in {{SOURCE_NAME}}.';

const DEFAULTS = {
  prompt: PROMPT,
  sendMode: 'frames',
  proxyHeight: 720,
  proxyCrf: 32,
  proxyFps: 2,
  chunkSeconds: 60,
  chunkOverlap: 5,
  framesPerSecond: 1,
  paddingBefore: 0.25,
  paddingAfter: 0.25,
  mergeGap: 1,
  minAction: 0.5,
  retryPrompt: 'Answer again.',
  outputLimitRetryPrompt: 'Answer shorter.',
  noSectionsRetryPrompt: 'Look again.',
  invalidTimestampPrompt: 'Fix {{PROBLEMS}}.',
  variables: { MAX_MODEL_SECTION_SECONDS: '30', MAX_CLASS_CUT_SECONDS: '60' },
};

function result(over: Record<string, unknown> = {}) {
  return {
    video: '/nas/clip.mp4',
    duration: 60,
    intervals: [[1.5, 12.25]],
    calls: [
      {
        model: 'model-x',
        mode: 'frames',
        chunkStart: 0,
        chunkEnd: 60,
        overlap: 5,
        attempt: 1,
        frames: 60,
        proxy: null,
        intervals: [[1.5, 12.25]],
        error: null,
        responses: [
          {
            text: '{"sections": [[1.5, 12.25]]}',
            finish: 'stop',
            sections: [[1.5, 12.25]],
            request: [{ role: 'user', content: [{ type: 'text', text: 'Find the clips in clip.mp4.' }, { type: 'image', description: 'frame 1 of 1' }] }],
            intervals: [[1.5, 12.25]],
            error: null,
          },
        ],
      },
    ],
    cutPoints: 'always_send',
    error: null,
    ...over,
  };
}

function api(over: Record<string, unknown> = {}) {
  return {
    browseVideos: vi.fn().mockResolvedValue({
      path: '/nas',
      parent: null,
      entries: [{ name: 'clip.mp4', path: '/nas/clip.mp4', isFile: true }],
    }),
    allowVideoFolder: vi.fn().mockResolvedValue({ folder: '/nas' }),
    aiTestRun: vi.fn().mockResolvedValue(result()),
    detectDefaults: vi.fn().mockResolvedValue(DEFAULTS),
    ...over,
  };
}

function openTab(name: string) {
  fireEvent.click(screen.getByRole('tab', { name }));
}

/** Opens the modal, waits for the Detect defaults, and picks the video through the picker. */
async function openWithVideo(a: ReturnType<typeof api>) {
  render(<AiTestModal api={a} model="model-x" onClose={() => undefined} />);
  await screen.findByLabelText('Prompt');
  fireEvent.click(screen.getByRole('button', { name: 'Choose video' }));
  fireEvent.click(await screen.findByRole('button', { name: 'clip.mp4' }));
  fireEvent.click(screen.getByRole('button', { name: 'Choose this video' }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Run' })).toBeEnabled());
}

describe('AiTestModal', () => {
  it('starts from the Detect defaults and the saved model, every setting editable', async () => {
    render(<AiTestModal api={api()} model="model-x" onClose={() => undefined} />);
    expect(await screen.findByLabelText('Prompt')).toHaveValue(PROMPT);
    expect(screen.getByLabelText('Model')).toHaveValue('model-x');
    expect(screen.getByLabelText('Send')).toHaveValue('frames');
    expect(screen.getByLabelText('Proxy height')).toHaveValue('720');
    expect(screen.getByLabelText('Proxy CRF')).toHaveValue(32);
    expect(screen.getByLabelText('Proxy frame rate')).toHaveValue(2);
    expect(screen.getByLabelText('Chunk length (seconds)')).toHaveValue(60);
    expect(screen.getByLabelText('Chunk overlap (seconds)')).toHaveValue(5);
    expect(screen.getByLabelText('Frames per second')).toHaveValue(1);
    expect(screen.getByLabelText('Padding before (seconds)')).toHaveValue(0.25);
    expect(screen.getByLabelText('Padding after (seconds)')).toHaveValue(0.25);
    expect(screen.getByLabelText('Join actions closer than (seconds)')).toHaveValue(1);
    expect(screen.getByLabelText('Drop actions shorter than (seconds)')).toHaveValue(0.5);
    expect(screen.queryByLabelText('Cut points')).not.toBeInTheDocument();
    expect(screen.getByText('Test runs always send the clip to the model, so cut points have no effect here.')).toBeInTheDocument();
    expect(screen.getByLabelText('Variables')).toHaveValue('MAX_MODEL_SECTION_SECONDS = 30\nMAX_CLASS_CUT_SECONDS = 60');
    expect(screen.getByLabelText('Retry prompt')).toHaveValue('Answer again.');
    expect(screen.getByLabelText('Output-limit retry prompt')).toHaveValue('Answer shorter.');
    expect(screen.getByLabelText('Invalid timestamp prompt')).toHaveValue('Fix {{PROBLEMS}}.');
    fireEvent.change(screen.getByLabelText('Chunk length (seconds)'), { target: { value: '30' } });
    expect(screen.getByLabelText('Chunk length (seconds)')).toHaveValue(30);
  });

  it('keeps Run disabled until a video is chosen', async () => {
    const a = api();
    render(<AiTestModal api={a} model="model-x" onClose={() => undefined} />);
    await screen.findByLabelText('Prompt');
    expect(screen.getByRole('button', { name: 'Run' })).toBeDisabled();
  });

  it('runs the chosen video with the edited settings and prompt, and lists the intervals', async () => {
    const a = api();
    await openWithVideo(a);
    fireEvent.change(screen.getByLabelText('Prompt'), { target: { value: 'Only jumps.' } });
    fireEvent.change(screen.getByLabelText('Frames per second'), { target: { value: '2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await waitFor(() => expect(a.aiTestRun).toHaveBeenCalledTimes(1));
    expect(a.aiTestRun).toHaveBeenCalledWith({
      video: '/nas/clip.mp4',
      model: 'model-x',
      prompt: 'Only jumps.',
      settings: {
        sendMode: 'frames',
        proxyHeight: 720,
        proxyCrf: 32,
        proxyFps: 2,
        chunkSeconds: 60,
        chunkOverlap: 5,
        framesPerSecond: 2,
        paddingBefore: 0.25,
        paddingAfter: 0.25,
        mergeGap: 1,
        minAction: 0.5,
        retryPrompt: 'Answer again.',
        outputLimitRetryPrompt: 'Answer shorter.',
        noSectionsRetryPrompt: 'Look again.',
        invalidTimestampPrompt: 'Fix {{PROBLEMS}}.',
        variables: { MAX_MODEL_SECTION_SECONDS: '30', MAX_CLASS_CUT_SECONDS: '60' },
      },
    });
    expect(await screen.findByRole('button', { name: '1.5s–12.25s' })).toBeInTheDocument();
    openTab('Log');
    const run = screen.getByRole('region', { name: 'Run 1' });
    expect(within(run).getByText('1.5s to 12.25s')).toBeInTheDocument();
  });

  it('sends the edited padding, joining, dropping, retry prompts and variables', async () => {
    const a = api();
    await openWithVideo(a);
    fireEvent.change(screen.getByLabelText('Padding before (seconds)'), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText('Join actions closer than (seconds)'), { target: { value: '3' } });
    fireEvent.change(screen.getByLabelText('Drop actions shorter than (seconds)'), { target: { value: '1.5' } });
    fireEvent.change(screen.getByLabelText('Retry prompt'), { target: { value: 'Retry now.' } });
    fireEvent.change(screen.getByLabelText('Variables'), { target: { value: 'MAX_CLASS_CUT_SECONDS = 45\nCLIP_NOTE = close-up' } });
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await waitFor(() => expect(a.aiTestRun).toHaveBeenCalledTimes(1));
    const sent = a.aiTestRun.mock.calls[0][0];
    expect(sent.settings).toMatchObject({ paddingBefore: 2, mergeGap: 3, minAction: 1.5, retryPrompt: 'Retry now.' });
    expect(sent.settings.variables).toEqual({ MAX_CLASS_CUT_SECONDS: '45', CLIP_NOTE: 'close-up' });
  });

  it('shows the run as a row on the timeline, with its bars', async () => {
    await openWithVideo(api());
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    expect(await screen.findByRole('button', { name: '1.5s–12.25s' })).toBeInTheDocument();
    expect(screen.queryByText(/preview unavailable/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/could not be read/i)).not.toBeInTheDocument();
  });

  it('shows the preview as unavailable until a video is picked', async () => {
    render(<AiTestModal api={api()} model="model-x" onClose={() => undefined} />);
    await screen.findByLabelText('Prompt');
    expect(screen.getByText(/preview unavailable/i)).toBeInTheDocument();
    expect(document.querySelector('video')).toBeNull();
  });

  it('plays the picked video through the preview route, and a bar click seeks it to that clip start', async () => {
    await openWithVideo(api());
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByRole('button', { name: '1.5s–12.25s' });
    const video = document.querySelector('video');
    expect(video).toHaveAttribute('src', '/api/production/ai-tests/video?path=%2Fnas%2Fclip.mp4');
    fireEvent.click(screen.getByRole('button', { name: '1.5s–12.25s' }));
    expect(video?.currentTime).toBe(1.5);
  });

  it('encodes the picked path in the preview URL', async () => {
    const a = api({
      browseVideos: vi.fn().mockResolvedValue({ path: '/nas', parent: null, entries: [{ name: 'my clip&1.mov', path: '/nas/my clip&1.mov', isFile: true }] }),
    });
    render(<AiTestModal api={a} model="model-x" onClose={() => undefined} />);
    await screen.findByLabelText('Prompt');
    fireEvent.click(screen.getByRole('button', { name: 'Choose video' }));
    fireEvent.click(await screen.findByRole('button', { name: 'my clip&1.mov' }));
    fireEvent.click(screen.getByRole('button', { name: 'Choose this video' }));
    await waitFor(() => expect(document.querySelector('video')).toHaveAttribute('src', '/api/production/ai-tests/video?path=%2Fnas%2Fmy%20clip%261.mov'));
  });

  it('allows the folder of the chosen video, and loads the preview only after that', async () => {
    let finishAllow: () => void = () => undefined;
    const a = api({
      allowVideoFolder: vi.fn(() => new Promise<{ folder: string }>((resolve) => { finishAllow = () => resolve({ folder: '/nas' }); })),
    });
    render(<AiTestModal api={a} model="model-x" onClose={() => undefined} />);
    await screen.findByLabelText('Prompt');
    fireEvent.click(screen.getByRole('button', { name: 'Choose video' }));
    fireEvent.click(await screen.findByRole('button', { name: 'clip.mp4' }));
    fireEvent.click(screen.getByRole('button', { name: 'Choose this video' }));
    expect(a.allowVideoFolder).toHaveBeenCalledWith('/nas');
    expect(document.querySelector('video')).toBeNull();
    await act(async () => finishAllow());
    await waitFor(() => expect(document.querySelector('video')).toHaveAttribute('src', '/api/production/ai-tests/video?path=%2Fnas%2Fclip.mp4'));
  });

  it('shows the error when the video folder cannot be allowed, and does not preview or run that video', async () => {
    const a = api({ allowVideoFolder: vi.fn().mockRejectedValue(new Error('Folder not found')) });
    render(<AiTestModal api={a} model="model-x" onClose={() => undefined} />);
    await screen.findByLabelText('Prompt');
    fireEvent.click(screen.getByRole('button', { name: 'Choose video' }));
    fireEvent.click(await screen.findByRole('button', { name: 'clip.mp4' }));
    fireEvent.click(screen.getByRole('button', { name: 'Choose this video' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Folder not found');
    expect(document.querySelector('video')).toBeNull();
    expect(screen.getByRole('button', { name: 'Run' })).toBeDisabled();
  });

  it('notes that the axis is estimated when the run has no video length', async () => {
    await openWithVideo(api({ aiTestRun: vi.fn().mockResolvedValue(result({ duration: null })) }));
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByRole('button', { name: '1.5s–12.25s' });
    expect(screen.getByText(/length of the video could not be read/i)).toBeInTheDocument();
  });

  it('draws the selected runs together for comparison, each in its own colour', async () => {
    const a = api();
    await openWithVideo(a);
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByRole('checkbox', { name: 'Compare run 1' });
    fireEvent.change(screen.getByLabelText('Prompt'), { target: { value: 'Second prompt.' } });
    a.aiTestRun.mockResolvedValueOnce(result({ intervals: [[30, 40]] }));
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByRole('checkbox', { name: 'Compare run 2' });

    expect(screen.queryByRole('region', { name: 'Comparison' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Compare run 1' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Compare run 2' }));
    const comparison = screen.getByRole('region', { name: 'Comparison' });
    const bars = within(comparison).getAllByRole('button');
    expect(bars.map((bar) => bar.textContent)).toEqual(['1.5s–12.25s', '30s–40s']);
    expect(bars[0].style.backgroundColor).not.toBe(bars[1].style.backgroundColor);
  });

  it('shows the busy state while the run is in flight', async () => {
    let finish: (value: unknown) => void = () => undefined;
    const a = api({ aiTestRun: vi.fn(() => new Promise((resolve) => { finish = resolve; })) });
    await openWithVideo(a);
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    expect(await screen.findByRole('button', { name: 'Running…' })).toBeDisabled();
    finish(result());
    expect(await screen.findByRole('button', { name: 'Run' })).toBeEnabled();
  });

  it('shows the error the route gives when the run is refused, and logs the refused run with it', async () => {
    const a = api({ aiTestRun: vi.fn().mockRejectedValue(new Error('Video not found: /nas/clip.mp4')) });
    await openWithVideo(a);
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Video not found: /nas/clip.mp4');
    await screen.findByRole('checkbox', { name: 'Compare run 1' });
    openTab('Log');
    const run = screen.getByRole('region', { name: 'Run 1' });
    expect(within(run).getByText('Video not found: /nas/clip.mp4')).toBeInTheDocument();
    expect(within(run).getByText('No model calls.')).toBeInTheDocument();
  });

  it('logs a refused run for an unknown variable as a row with its error', async () => {
    const a = api({ aiTestRun: vi.fn().mockRejectedValue(new Error('The prompt uses {{NOPE}}, which is not a variable.')) });
    await openWithVideo(a);
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByRole('alert');
    openTab('Log');
    const run = screen.getByRole('region', { name: 'Run 1' });
    expect(within(run).getByText('The prompt uses {{NOPE}}, which is not a variable.')).toBeInTheDocument();
  });

  it('logs a run with its settings, prompt, each call and its error', async () => {
    const a = api({ aiTestRun: vi.fn().mockResolvedValue(result({ error: 'The model refused the answer' })) });
    await openWithVideo(a);
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByRole('checkbox', { name: 'Compare run 1' });
    openTab('Log');
    const run = screen.getByRole('region', { name: 'Run 1' });
    expect(within(run).getByText(PROMPT)).toBeInTheDocument();
    expect(within(run).getByText(/Always send/)).toBeInTheDocument();
    expect(within(run).getByText('Attempt 1: chunk 0s to 60s, video retry 1: 1 intervals')).toBeInTheDocument();
    expect(within(run).getByText('{"sections": [[1.5, 12.25]]}')).toBeInTheDocument();
    expect(within(run).getByText('The model refused the answer')).toBeInTheDocument();
  });

  it('leaves the retry label off the first call, and shows the retry count after it', async () => {
    const first = result({ calls: [{ ...result().calls[0], attempt: 0, chunkStart: 0, chunkEnd: 30 }, { ...result().calls[0], attempt: 2, chunkStart: 30, chunkEnd: 60 }] });
    await openWithVideo(api({ aiTestRun: vi.fn().mockResolvedValue(first) }));
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByRole('checkbox', { name: 'Compare run 1' });
    openTab('Log');
    const run = screen.getByRole('region', { name: 'Run 1' });
    expect(within(run).getByText('Attempt 1: chunk 0s to 30s: 1 intervals')).toBeInTheDocument();
    expect(within(run).getByText('Attempt 2: chunk 30s to 60s, video retry 2: 1 intervals')).toBeInTheDocument();
    expect(within(run).queryByText(/video retry 0/)).not.toBeInTheDocument();
  });

  it('keeps each run as it was run, and adds the next run below it', async () => {
    const a = api();
    await openWithVideo(a);
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByRole('checkbox', { name: 'Compare run 1' });
    fireEvent.change(screen.getByLabelText('Prompt'), { target: { value: 'Second prompt.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByRole('checkbox', { name: 'Compare run 2' });
    openTab('Log');
    const second = screen.getByRole('region', { name: 'Run 2' });
    expect(within(second).getByText('Second prompt.')).toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: 'Run 1' })).getByText(PROMPT)).toBeInTheDocument();
  });

  it('never shows an API key, and closes through the Close button', async () => {
    const onClose = vi.fn();
    render(<AiTestModal api={api()} model="model-x" onClose={onClose} />);
    await screen.findByLabelText('Prompt');
    expect(screen.queryByText(/sk-or/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
  it('opens on the video and timeline tab, with the four tabs in order', async () => {
    render(<AiTestModal api={api()} model="model-x" onClose={() => undefined} />);
    await screen.findByLabelText('Prompt');
    expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual(['Video and timeline', 'Model settings', 'Prompts', 'Log']);
    expect(screen.getByRole('tab', { name: 'Video and timeline' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('button', { name: 'Choose video' })).toBeVisible();
    openTab('Model settings');
    expect(screen.getByRole('tabpanel', { name: 'Model settings' })).toBeVisible();
    expect(document.getElementById('ai-test-panel-video')).not.toBeVisible();
  });

  it('keeps the settings and prompt editable on their tabs and used by the next run', async () => {
    const a = api();
    await openWithVideo(a);
    openTab('Model settings');
    fireEvent.change(screen.getByLabelText('Chunk length (seconds)'), { target: { value: '45' } });
    openTab('Prompts');
    fireEvent.change(screen.getByLabelText('Prompt'), { target: { value: 'Only jumps.' } });
    openTab('Video and timeline');
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await waitFor(() => expect(a.aiTestRun).toHaveBeenCalledTimes(1));
    expect(a.aiTestRun.mock.calls[0][0]).toMatchObject({ prompt: 'Only jumps.', settings: { chunkSeconds: 45 } });
  });

  it('keeps each log row collapsed until it is opened, then shows the request as sent', async () => {
    await openWithVideo(api());
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByRole('checkbox', { name: 'Compare run 1' });
    openTab('Log');
    const run = screen.getByRole('region', { name: 'Run 1' });
    const rows = run.querySelectorAll('details');
    expect(rows).toHaveLength(2);
    expect(rows[0]).not.toHaveAttribute('open');
    expect(rows[1]).not.toHaveAttribute('open');
    fireEvent.click(within(run).getByText('Attempt 1: chunk 0s to 60s, video retry 1: 1 intervals'));
    expect(rows[1]).toHaveAttribute('open');
    expect(within(run).getByText('frame 1 of 1', { exact: false })).toBeInTheDocument();
    expect(within(run).getAllByText('Find the clips in clip.mp4.').length).toBeGreaterThan(0);
  });

  it('shows the settings snapshot of each run collapsed at the top of its entry', async () => {
    await openWithVideo(api());
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByRole('checkbox', { name: 'Compare run 1' });
    openTab('Log');
    const run = screen.getByRole('region', { name: 'Run 1' });
    const snapshot = within(run).getByText('Settings and prompt').closest('details');
    expect(snapshot).not.toHaveAttribute('open');
    expect(run.querySelector('details')).toBe(snapshot);
  });

  it('makes the modal 80% of the viewport wide, without a fixed pixel width', () => {
    render(<AiTestModal api={api()} model="model-x" onClose={() => undefined} />);
    const box = document.querySelector('.modal-box');
    expect(box).toHaveClass('w-[80vw]');
    expect(box).toHaveClass('max-w-full');
    expect(box?.className).not.toMatch(/w-\[\d+px\]/);
  });
});
