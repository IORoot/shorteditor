import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { makeCard } from '../../test/fixtures';
import { PassConsole } from './PassConsole';

function api(lines: { at: string; text: string }[]) {
  return { passLog: vi.fn().mockResolvedValue({ lines: lines.map((l) => l.text), entries: lines }) };
}

describe('PassConsole', () => {
  it('starts closed, then opens with a tab for each log', async () => {
    const card = makeCard({ status: 'review', batchId: 1, passId: 1 });
    const a = api([{ at: '2026-11-19T10:00:03.000Z', text: 'Scan folder started' }]);
    render(<PassConsole api={a} card={card} now={Date.now()} />);
    expect(screen.getByRole('button', { name: 'Logs' })).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('tab')).toBeNull();
    expect(a.passLog).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Logs' }));
    expect(await screen.findByRole('list', { name: 'Pipeline log lines' })).toHaveTextContent('Scan folder started');
    fireEvent.click(screen.getByRole('tab', { name: 'FFmpeg log' }));
    expect(await screen.findByRole('list', { name: 'FFmpeg log lines' })).toBeInTheDocument();
    expect(a.passLog).toHaveBeenCalledWith(1, 'ffmpeg');
  });

  it('says when a request has gone to the AI and no answer has come back', async () => {
    const card = makeCard({ status: 'running', batchId: 1, passId: 1 });
    const a = api([{ at: '2026-11-19T10:00:04.000Z', text: 'Sending 12 frames of a.mov to nvidia/nemotron' }]);
    render(<PassConsole api={a} card={card} now={Date.parse('2026-11-19T10:00:10.000Z')} />);
    fireEvent.click(screen.getByRole('button', { name: 'Logs' }));
    expect(await screen.findByRole('status')).toHaveTextContent(/Waiting for the AI since/);
  });
});

describe('AI detect tab', () => {
  const detectCard = (overrides = {}) =>
    makeCard({ status: 'review', batchId: 1, passId: 1, pipelineKeys: ['scan_folder', 'detect_action', 'render_output'], ...overrides });
  const call = {
    model: 'nvidia/nemotron-3.5-super-vl',
    mode: 'frames',
    chunk_start: 0,
    chunk_end: 60,
    overlap: 2,
    attempt: 1,
    frames: 12,
    proxy: null,
    intervals: [[3, 9.5]],
    error: null,
    responses: [{ text: '{"sections": [{"start": 3, "end": 9.5}]}', finish: 'stop', sections: [{ start: 3, end: 9.5 }] }],
  };

  it('is not shown when the pass has no Detect stage', () => {
    render(<PassConsole api={api([])} card={makeCard({ status: 'review', batchId: 1, passId: 1 })} now={Date.now()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Logs' }));
    expect(screen.queryByRole('tab', { name: 'AI detect' })).toBeNull();
  });

  it('loads the ai_detect log when the tab is opened', async () => {
    const a = api([{ at: '2026-11-19T10:00:05.000Z', text: JSON.stringify(call) }]);
    render(<PassConsole api={a} card={detectCard()} now={Date.now()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Logs' }));
    fireEvent.click(screen.getByRole('tab', { name: 'AI detect' }));
    expect(await screen.findByRole('list', { name: 'AI detect lines' })).toBeInTheDocument();
    expect(a.passLog).toHaveBeenCalledWith(1, 'ai_detect');
  });

  it('shows the fields of each model call', async () => {
    const a = api([{ at: '2026-11-19T10:00:05.000Z', text: JSON.stringify(call) }]);
    render(<PassConsole api={a} card={detectCard()} now={Date.now()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Logs' }));
    fireEvent.click(screen.getByRole('tab', { name: 'AI detect' }));
    expect(await screen.findByText('nvidia/nemotron-3.5-super-vl')).toBeInTheDocument();
    expect(screen.getByText('frames')).toBeInTheDocument();
    expect(screen.getByText('12 frames')).toBeInTheDocument();
    expect(screen.getByText('0 to 60 s')).toBeInTheDocument();
    expect(screen.getByText('2 s')).toBeInTheDocument();
    expect(screen.getByText('3 to 9.5 s')).toBeInTheDocument();
  });

  it('puts the raw response and the parsed JSON in blocks that start closed', async () => {
    const a = api([{ at: '2026-11-19T10:00:05.000Z', text: JSON.stringify(call) }]);
    render(<PassConsole api={a} card={detectCard()} now={Date.now()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Logs' }));
    fireEvent.click(screen.getByRole('tab', { name: 'AI detect' }));
    const raw = (await screen.findByText('Raw response 1')).closest('details');
    expect(raw).not.toHaveAttribute('open');
    expect(raw).toHaveTextContent('{"sections": [{"start": 3, "end": 9.5}]}');
    const parsed = screen.getByText('Parsed JSON 1').closest('details');
    expect(parsed).not.toHaveAttribute('open');
    expect(parsed).toHaveTextContent('"start": 3');
  });

  it('shows the proxy settings and the error of a failed call', async () => {
    const failed = { ...call, frames: null, proxy: { height: 480, crf: 30, fps: 2 }, intervals: [], error: 'OpenRouter refused the frames', responses: [] };
    const a = api([{ at: '2026-11-19T10:00:05.000Z', text: JSON.stringify(failed) }]);
    render(<PassConsole api={a} card={detectCard()} now={Date.now()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Logs' }));
    fireEvent.click(screen.getByRole('tab', { name: 'AI detect' }));
    expect(await screen.findByText('Proxy 480 p, CRF 30, 2 fps')).toBeInTheDocument();
    expect(screen.getByText('OpenRouter refused the frames')).toBeInTheDocument();
  });
});
