import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { makeCard } from '../../test/fixtures';
import { BatchCard } from './BatchCard';
import { Board } from './Board';
import { StageStrip } from './StageStrip';
import { WaitingBar } from './WaitingBar';
import { WorkersContext, type WorkersState } from './WorkersContext';
import type { WorkerRecord } from '../../../shared/lib/workersApi';

const output = { path: '/out/a.mp4', duration: 58.4, sizeBytes: 48_450_000 };

describe('StageStrip', () => {
  it('renders one segment per stage with its state', { tags: ['full'] }, () => {
    render(<StageStrip segments={['done', 'run', 'todo']} />);
    const states = within(screen.getByTestId('stage-strip')).getAllByTestId('stage-segment').map((el) => el.getAttribute('data-state'));
    expect(states).toEqual(['done', 'run', 'todo']);
  });
});

describe('BatchCard', () => {
  it('shows the stage of a running batch with its strip and chip', { tags: ['full'] }, () => {
    render(<BatchCard card={makeCard({ name: 'Class Tuesdays', status: 'running', stageTitle: 'Join in order', stagePosition: 4 })} selected={false} onOpen={() => undefined} />);
    const card = screen.getByRole('button', { name: 'Class Tuesdays, Running' });
    expect(within(card).getByText('Join in order')).toBeInTheDocument();
    expect(within(card).getAllByTestId('stage-segment').map((el) => el.getAttribute('data-state'))).toEqual(['done', 'done', 'done', 'run', 'todo']);
  });

  it('marks a sent card as Posted with its last export status, and opens it on click', { tags: ['full'] }, () => {
    const onOpen = vi.fn();
    const lastExport = { id: 1, kind: 'post', status: 'queued', mediaId: 'm1' } as unknown as NonNullable<Parameters<typeof makeCard>[0]>['lastExport'];
    render(<BatchCard card={makeCard({ status: 'approved', lastExport })} selected={false} onOpen={onOpen} />);
    const card = screen.getByRole('button');
    expect(within(card).getByText('Posted')).toBeInTheDocument();
    expect(within(card).getByText('Queued')).toBeInTheDocument();
    fireEvent.click(card);
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it('labels a split video Part 1 of 3, and gives the later parts a highlighted pill', { tags: ['full'] }, () => {
    const { rerender } = render(<BatchCard card={makeCard({ name: 'Coach', partNumber: 1, partCount: 3 })} selected={false} onOpen={() => undefined} />);
    expect(screen.getByText('Part 1 of 3')).toBeInTheDocument();
    expect(screen.getByText('Part 1 of 3')).not.toHaveAttribute('data-part-pill');
    rerender(<BatchCard card={makeCard({ name: 'Coach', splitOf: 7, partNumber: 2, partCount: 3 })} selected={false} onOpen={() => undefined} />);
    expect(screen.getByText('Part 2 of 3')).toHaveAttribute('data-part-pill', 'true');
  });

  it('says which card a part card was split from, next to its part label', { tags: ['full'] }, () => {
    render(<BatchCard card={makeCard({ name: 'Coach', splitOf: 7, splitOfPassNumber: 4, partNumber: 2, partCount: 3 })} selected={false} onOpen={() => undefined} />);
    expect(screen.getByText('Part 2 of 3')).toBeInTheDocument();
    expect(screen.getByText('from pass 4')).toBeInTheDocument();
  });

  it('shows no from line on a card that was not split from another', { tags: ['full'] }, () => {
    render(<BatchCard card={makeCard({ name: 'Coach', partNumber: 1, partCount: 3, splitOf: null, splitOfPassNumber: null })} selected={false} onOpen={() => undefined} />);
    expect(screen.queryByText(/^from pass/)).not.toBeInTheDocument();
  });

  it('shows no part label on a video that was not split', { tags: ['full'] }, () => {
    render(<BatchCard card={makeCard({ name: 'Coach', partNumber: null, partCount: null, splitOf: null })} selected={false} onOpen={() => undefined} />);
    expect(screen.queryByText(/^Part \d+ of \d+$/)).not.toBeInTheDocument();
  });

  it('says when a queued batch will start', { tags: ['full'] }, () => {
    const { rerender } = render(<BatchCard card={makeCard({ status: 'queued', queuePosition: 0 })} selected={false} onOpen={() => undefined} />);
    expect(screen.getByText('Next')).toBeInTheDocument();
    rerender(<BatchCard card={makeCard({ status: 'queued', queuePosition: 2 })} selected={false} onOpen={() => undefined} />);
    expect(screen.getByText('Starts after 2 cards')).toBeInTheDocument();
  });

  it('shows why a blocked batch is waiting and what went wrong with a failed one', { tags: ['full'] }, () => {
    const { rerender } = render(<BatchCard card={makeCard({ status: 'blocked', blockedReason: 'The video is 75 s, 15 s over the 60 s limit' })} selected={false} onOpen={() => undefined} />);
    expect(screen.getByText('The video is 75 s, 15 s over the 60 s limit')).toBeInTheDocument();
    expect(screen.getByText('Blocked')).toBeInTheDocument();
    rerender(<BatchCard card={makeCard({ status: 'failed', error: 'No clips found in /clips/x' })} selected={false} onOpen={() => undefined} />);
    expect(screen.getByText('No clips found in /clips/x')).toBeInTheDocument();
    expect(screen.getByText('Failed')).toBeInTheDocument();
  });

  it('shows a still from the first clip, and the film icon when there is no picture', () => {
    const { container } = render(<BatchCard card={makeCard({ batchId: 7, passId: 70, status: 'review', output })} selected={false} onOpen={() => undefined} />);
    const img = container.querySelector('img');
    expect(img).toHaveAttribute('src', '/api/production/passes/70/thumbnail');
    fireEvent.error(img as HTMLImageElement);
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('svg')).not.toBeNull();
  });

  it('shows the size and length of a finished video, and nothing odd when there is no output', { tags: ['full'] }, () => {
    const { rerender, container } = render(<BatchCard card={makeCard({ status: 'review', output })} selected={false} onOpen={() => undefined} />);
    expect(screen.getByText('48.5 MB · 00:58')).toBeInTheDocument();
    rerender(<BatchCard card={makeCard({ status: 'review', output: null })} selected={false} onOpen={() => undefined} />);
    expect(container.textContent).not.toMatch(/NaN|undefined|null/);
  });

  it('keeps a very long name and path from breaking the card but keeps them readable', { tags: ['full'] }, () => {
    const name = 'N'.repeat(200);
    render(<BatchCard card={makeCard({ name: 'Batch', folder: `/clips/${name}` })} selected={false} onOpen={() => undefined} />);
    const title = screen.getByText(name);
    expect(title).toHaveAttribute('title', `/clips/${name}`);
    expect(title.className).toMatch(/truncate/);
  });

  it('says stage in the singular for a one-stage pipeline', { tags: ['full'] }, () => {
    render(<BatchCard card={makeCard({ pipeline: ['Render'], stageCount: 1 })} selected={false} onOpen={() => undefined} />);
    expect(screen.getByText(/· 1 stage$/)).toBeInTheDocument();
  });

  it('keeps the stage strip out of block elements, which a button may not contain', { tags: ['full'] }, () => {
    render(<StageStrip segments={['done']} />);
    expect(screen.getByTestId('stage-strip').tagName).toBe('SPAN');
  });

  it('shows the whole error as a tooltip when the line is cut short', { tags: ['full'] }, () => {
    render(<BatchCard card={makeCard({ status: 'failed', error: 'No clips found in /very/long/path' })} selected={false} onOpen={() => undefined} />);
    expect(screen.getByTitle('No clips found in /very/long/path')).toBeInTheDocument();
  });

  it('opens on click and shows the selected state', { tags: ['full'] }, () => {
    const onOpen = vi.fn();
    const card = makeCard({ name: 'A' });
    render(<BatchCard card={card} selected onOpen={onOpen} />);
    const button = screen.getByRole('button', { name: /^A,/ });
    expect(button).toHaveAttribute('aria-current', 'true');
    fireEvent.click(button);
    expect(onOpen).toHaveBeenCalledWith(card);
  });
});

describe('Board', () => {
  const cards = [
    makeCard({ name: 'Ready one', folder: '/clips/Ready one', status: 'review', output }),
    makeCard({ name: 'Blocked one', folder: '/clips/Blocked one', status: 'blocked', blockedReason: 'Over' }),
    makeCard({ name: 'Failed one', folder: '/clips/Failed one', status: 'failed', error: 'Boom' }),
    makeCard({ name: 'Running one', folder: '/clips/Running one', status: 'running', stagePosition: 2, stageTitle: 'Order clips' }),
    makeCard({ name: 'Queued one', folder: '/clips/Queued one', status: 'queued', queuePosition: 0 }),
    makeCard({ name: 'Done one', folder: '/clips/Done one', status: 'approved', output }),
  ];

  it('puts each batch in its column with a count', () => {
    render(<Board cards={cards} selectedBatchId={null} onOpen={() => undefined} />);
    const column = (name: string) => screen.getByRole('region', { name });
    expect(within(column('Review')).getByText('Ready one')).toBeInTheDocument();
    expect(within(column('Review')).getByText('Blocked one')).toBeInTheDocument();
    expect(within(column('Review')).getByText('Failed one')).toBeInTheDocument();
    expect(within(column('Review')).getByText('3')).toBeInTheDocument();
    expect(within(column('Running')).getByText('Running one')).toBeInTheDocument();
    expect(within(column('Queued')).getByText('Queued one')).toBeInTheDocument();
  });

  it('shows the flow left to right as Queued, Running, Review, then Approved', { tags: ['full'] }, () => {
    render(<Board cards={cards} selectedBatchId={null} onOpen={() => undefined} />);
    const titles = screen.getAllByRole('region').map((region) => region.getAttribute('aria-label'));
    expect(titles).toEqual(['Queued', 'Running', 'Review', 'Approved']);
  });

  it('paints a failed batch red and keeps it in Review', { tags: ['full'] }, () => {
    render(<Board cards={cards} selectedBatchId={null} onOpen={() => undefined} />);
    const review = screen.getByRole('region', { name: 'Review' });
    expect(within(review).getByRole('button', { name: /Failed one/ }).className).toContain('bg-bad-soft');
    expect(within(review).getByRole('button', { name: /Ready one/ }).className).toContain('bg-base-200');
  });

  it('keeps approved batches out of the other columns and in the Approved column', { tags: ['full'] }, () => {
    render(<Board cards={cards} selectedBatchId={null} onOpen={() => undefined} />);
    const others = ['Queued', 'Running', 'Review'].map((n) => screen.getByRole('region', { name: n }));
    others.forEach((c) => expect(within(c).queryByText('Done one')).toBeNull());
    expect(within(screen.getByRole('region', { name: 'Approved' })).getByText('Done one')).toBeInTheDocument();
  });

  it('says so in a column with nothing in it', { tags: ['full'] }, () => {
    render(<Board cards={[makeCard({ status: 'queued' })]} selectedBatchId={null} onOpen={() => undefined} />);
    expect(within(screen.getByRole('region', { name: 'Running' })).getByText('Nothing here')).toBeInTheDocument();
  });

  it('marks only the selected batch and opens a clicked one', { tags: ['full'] }, () => {
    const onOpen = vi.fn();
    render(<Board cards={cards} selectedBatchId={cards[0].batchId} onOpen={onOpen} />);
    expect(screen.getByRole('button', { name: /Ready one/ })).toHaveAttribute('aria-current', 'true');
    expect(screen.getByRole('button', { name: /Blocked one/ })).not.toHaveAttribute('aria-current');
    fireEvent.click(screen.getByRole('button', { name: /Failed one/ }));
    expect(onOpen).toHaveBeenCalledWith(cards[2]);
  });

  it('copes with hundreds of batches', { tags: ['full'] }, () => {
    const many = Array.from({ length: 300 }, (_, i) => makeCard({ name: `Batch ${i}`, status: i % 2 ? 'queued' : 'review', queuePosition: i, output }));
    render(<Board cards={many} selectedBatchId={null} onOpen={() => undefined} />);
    expect(screen.getAllByRole('button').length).toBe(300);
  });
});

describe('a card waiting for an SSH worker', () => {
  const mac: WorkerRecord = { id: 'ssh-1', name: 'Mac', kind: 'ssh', addresses: ['lan.example'], sshUser: 'andy', port: 22, ffmpegPath: '/opt/homebrew/bin/ffmpeg', ffprobePath: '/opt/homebrew/bin/ffprobe', concurrency: 2, workFolder: '/tmp/short-editor-process', position: 1, lastAddress: null, lastCheckedAt: '2026-12-14T10:00:00Z', lastCheckResult: 'unreachable' };
  const workersWith = (over: Partial<WorkersState> = {}): WorkersState => ({ workers: [mac], checkNow: vi.fn().mockResolvedValue(undefined), checking: null, ...over });

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-12-14T10:00:20Z'));
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('says which worker it waits for and how long ago that worker was checked', () => {
    render(
      <WorkersContext.Provider value={workersWith()}>
        <BatchCard card={makeCard({ name: 'Class Tuesdays', status: 'queued', waitingWorker: 'ssh-1', queuePosition: 0 })} selected={false} onOpen={() => undefined} />
      </WorkersContext.Provider>,
    );
    expect(screen.getByText('Waiting for Mac · checked 20s ago')).toBeInTheDocument();
    expect(screen.queryByText('Next')).toBeNull();
  });

  it('says the worker has not been checked yet when it has no check time', () => {
    render(
      <WorkersContext.Provider value={workersWith({ workers: [{ ...mac, lastCheckedAt: null }] })}>
        <BatchCard card={makeCard({ status: 'queued', waitingWorker: 'ssh-1' })} selected={false} onOpen={() => undefined} />
      </WorkersContext.Provider>,
    );
    expect(screen.getByText('Waiting for Mac · not checked yet')).toBeInTheDocument();
  });

  it('a card that is not waiting keeps its queue caption', () => {
    render(<BatchCard card={makeCard({ status: 'queued', queuePosition: 0 })} selected={false} onOpen={() => undefined} />);
    expect(screen.getByText('Next')).toBeInTheDocument();
  });

  it('shows the blocked reason for a card pinned to a removed worker', () => {
    render(<BatchCard card={makeCard({ status: 'blocked', blockedReason: 'Needs a new worker: the worker this batch was set to run on has been removed.' })} selected={false} onOpen={() => undefined} />);
    expect(screen.getByText(/^Needs a new worker/)).toBeInTheDocument();
    expect(screen.getByText('Blocked')).toBeInTheDocument();
  });

  it('the waiting bar names each worker the cards wait for and checks it now', () => {
    const checkNow = vi.fn().mockResolvedValue(undefined);
    render(
      <WorkersContext.Provider value={workersWith({ checkNow })}>
        <WaitingBar cards={[makeCard({ status: 'queued', waitingWorker: 'ssh-1' }), makeCard({ status: 'queued', waitingWorker: 'ssh-1' })]} />
      </WorkersContext.Provider>,
    );
    expect(screen.getByText('Waiting for Mac · checked 20s ago')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Check now' }));
    expect(checkNow).toHaveBeenCalledWith('ssh-1');
  });

  it('the waiting bar is empty when no card waits', () => {
    const { container } = render(<WaitingBar cards={[makeCard({ status: 'queued' })]} />);
    expect(container).toBeEmptyDOMElement();
  });
});
