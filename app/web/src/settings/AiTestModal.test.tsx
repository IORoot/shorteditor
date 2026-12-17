import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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
        responses: [{ text: '{"sections": [[1.5, 12.25]]}', finish: 'stop', sections: [[1.5, 12.25]] }],
      },
    ],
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
    aiTestRun: vi.fn().mockResolvedValue(result()),
    detectDefaults: vi.fn().mockResolvedValue(DEFAULTS),
    ...over,
  };
}

/** Opens the modal, waits for the Detect defaults, and picks the video through the picker. */
async function openWithVideo(a: ReturnType<typeof api>) {
  render(<AiTestModal api={a} model="model-x" onClose={() => undefined} />);
  await screen.findByLabelText('Prompt');
  fireEvent.click(screen.getByRole('button', { name: 'Choose video' }));
  fireEvent.click(await screen.findByRole('button', { name: 'clip.mp4' }));
  fireEvent.click(screen.getByRole('button', { name: 'Choose this video' }));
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
      settings: { sendMode: 'frames', proxyHeight: 720, proxyCrf: 32, proxyFps: 2, chunkSeconds: 60, chunkOverlap: 5, framesPerSecond: 2 },
    });
    const run = await screen.findByRole('region', { name: 'Run 1' });
    expect(within(run).getByText('1.5s to 12.25s')).toBeInTheDocument();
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

  it('shows the error the route gives when the run is refused', async () => {
    const a = api({ aiTestRun: vi.fn().mockRejectedValue(new Error('Video not found: /nas/clip.mp4')) });
    await openWithVideo(a);
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Video not found: /nas/clip.mp4');
    expect(screen.queryByRole('region', { name: 'Run 1' })).not.toBeInTheDocument();
  });

  it('logs a run with its settings, prompt, each call and its error', async () => {
    const a = api({ aiTestRun: vi.fn().mockResolvedValue(result({ error: 'The model refused the answer' })) });
    await openWithVideo(a);
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    const run = await screen.findByRole('region', { name: 'Run 1' });
    expect(within(run).getByText(PROMPT)).toBeInTheDocument();
    expect(within(run).getByText('Chunk 0s to 60s')).toBeInTheDocument();
    expect(within(run).getByText('Attempt 1')).toBeInTheDocument();
    expect(within(run).getByText('{"sections": [[1.5, 12.25]]}')).toBeInTheDocument();
    expect(within(run).getByText('The model refused the answer')).toBeInTheDocument();
  });

  it('keeps each run as it was run, and adds the next run below it', async () => {
    const a = api();
    await openWithVideo(a);
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByRole('region', { name: 'Run 1' });
    fireEvent.change(screen.getByLabelText('Prompt'), { target: { value: 'Second prompt.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    const second = await screen.findByRole('region', { name: 'Run 2' });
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
});
