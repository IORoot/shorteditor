import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { makeCard } from '../../test/fixtures';
import type { ExportRecord } from '../../lib/types';
import { ReviewPage, type ReviewPageProps } from './ReviewPage';

const output = { path: '/out/Coach-1/pass-1/coach-sat.mp4', duration: 58.4, sizeBytes: 48_450_000 };

function drawer(overrides: Partial<ReviewPageProps> = {}, card = makeCard({ status: 'review', output, name: 'Coach Saturdays', folder: '/clips/Coach Saturdays' })) {
  const props: ReviewPageProps = {
    card, outputUrl: '/api/production/passes/9/output', busy: false, error: null,
    onApprove: vi.fn(), onResolve: vi.fn(), onBack: vi.fn(), ...overrides,
  };
  return { props, ...render(<ReviewPage {...props} />) };
}

function exportRecord(overrides: Partial<ExportRecord> = {}): ExportRecord {
  return {
    id: 3, cardId: 9, batchId: 1, sourceFolder: '/clips', sha256: 'abc', status: 'queued', mediaId: 'new-media', queueId: 'q1', pipelineId: 'p1',
    folder: null, postType: 'schedule', caption: '', message: '', createdAt: '', updatedAt: '', batchName: 'Coach', cardNumber: 1,
    kind: 'post', postIds: [], replacesId: null, replacedMediaId: null, postStates: [], ...overrides,
  };
}

describe('ReviewPage', () => {
  it('lets the user play and approve a finished card, with no batch-wide run again', { tags: ['full'] }, () => {
    const { props, container } = drawer();
    expect(screen.getByRole('main', { name: 'Review' })).toBeInTheDocument();
    expect(screen.getByText('Coach Saturdays')).toBeInTheDocument();
    expect(screen.getByText(/Pass 1/)).toBeInTheDocument();
    expect(container.querySelector('video')).toHaveAttribute('src', '/api/production/passes/9/output');
    expect(screen.getByText('coach-sat.mp4')).toBeInTheDocument();
    expect(screen.getByText('00:58')).toBeInTheDocument();
    expect(screen.getByText('48.5 MB')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Run again' })).toBeNull();
    expect(screen.queryByLabelText('Pipeline for the next pass')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
    expect(props.onApprove).toHaveBeenCalledTimes(1);
  });

  it('never shows a broken player when there is no video, and offers no batch-wide run again', { tags: ['full'] }, () => {
    const { container } = drawer({}, makeCard({ status: 'review', output: null }));
    expect(container.querySelector('video')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Run again' })).toBeNull();
  });

  it('says so when a blocked batch offers no choices', { tags: ['full'] }, () => {
    drawer({}, makeCard({ status: 'blocked', blockedReason: 'Over', blockedChoices: [] }));
    expect(screen.getByText('No choices were offered for this block.')).toBeInTheDocument();
  });

  it('offers the choices of a blocked batch and nothing else', { tags: ['full'] }, () => {
    const card = makeCard({ status: 'blocked', blockedReason: 'The video is 75 s, 15 s over the 60 s limit', blockedChoices: ['drop_shortest', 'keep_first', 'something_new'] });
    const { props, container } = drawer({}, card);
    expect(screen.getByText('The video is 75 s, 15 s over the 60 s limit')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Drop the shortest parts' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Keep the first parts and trim the last' }));
    expect(props.onResolve).toHaveBeenCalledWith('keep_first');
    fireEvent.click(screen.getByRole('button', { name: 'something_new' }));
    expect(props.onResolve).toHaveBeenCalledWith('something_new');
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Run again' })).toBeNull();
    expect(container.querySelector('video')).toBeNull();
  });

  it('shows what went wrong with a failed card and no batch-wide run again', { tags: ['full'] }, () => {
    drawer({}, makeCard({ status: 'failed', error: 'No clips found in /clips/x' }));
    expect(screen.getByText('No clips found in /clips/x')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Run again' })).toBeNull();
  });

  it('only describes a running or queued batch', { tags: ['full'] }, () => {
    const { rerender, props } = drawer({}, makeCard({ status: 'running', stageTitle: 'Join in order', stagePosition: 4 }));
    expect(screen.getByText('Join in order · stage 4 of 5')).toBeInTheDocument();
    rerender(<ReviewPage {...props} card={makeCard({ status: 'queued', queuePosition: 2 })} />);
    expect(screen.getByText('Starts after 2 batches')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Run again' })).toBeNull();
  });

  it('shows an approved batch with its video and no Approve button', { tags: ['full'] }, () => {
    const { container } = drawer({}, makeCard({ status: 'approved', output }));
    expect(screen.getByText('Approved')).toBeInTheDocument();
    expect(container.querySelector('video')).not.toBeNull();
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
  });

  it('shows an action error inside the drawer', { tags: ['full'] }, () => {
    drawer({ error: 'A newer pass exists for this batch.' });
    expect(screen.getByRole('alert')).toHaveTextContent('A newer pass exists for this batch.');
  });

  it('disables the actions while one is running', { tags: ['full'] }, () => {
    drawer({ busy: true });
    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled();
  });

  it('says so when the video is not on the server any more', { tags: ['full'] }, () => {
    const { container } = drawer();
    fireEvent.error(container.querySelector('video')!);
    expect(screen.getByRole('alert')).toHaveTextContent('The video is not available on the server any more');
  });

  it('goes back with the back button', { tags: ['full'] }, () => {
    const { props } = drawer();
    fireEvent.click(screen.getByRole('button', { name: 'Back to Production' }));
    expect(props.onBack).toHaveBeenCalledTimes(1);
  });

  it('keeps the full name readable through a tooltip', { tags: ['full'] }, () => {
    const folder = `/clips/${'N'.repeat(300)}`;
    drawer({}, makeCard({ status: 'failed', folder, error: 'E' }));
    expect(screen.getByTitle(folder)).toBeInTheDocument();
  });

  it('shows the caption of a blocked Post-iz card and sends it with Post it', () => {
    const card = makeCard({ status: 'blocked', blockedReason: 'Ready to post', blockedChoices: ['Post it'], blockedItems: ['Hello Saturday class'] });
    const { props } = drawer({}, card);
    const caption = screen.getByLabelText('Caption');
    expect(caption).toHaveValue('Hello Saturday class');
    fireEvent.click(screen.getByRole('button', { name: 'Post it' }));
    expect(props.onResolve).toHaveBeenLastCalledWith('Post it', undefined, 'Hello Saturday class');
    fireEvent.change(caption, { target: { value: 'My own words' } });
    fireEvent.click(screen.getByRole('button', { name: 'Post it' }));
    expect(props.onResolve).toHaveBeenLastCalledWith('Post it', undefined, 'My own words');
  });

  it('shows no caption box for a blocked card of any other stage, or for the try again choice', () => {
    const { rerender, props } = drawer({}, makeCard({ status: 'blocked', blockedReason: 'Over', blockedChoices: ['keep_first'], blockedItems: [] }));
    expect(screen.queryByLabelText('Caption')).toBeNull();
    rerender(<ReviewPage {...props} card={makeCard({ status: 'blocked', blockedReason: 'Postiz may already have this video', blockedChoices: ['I checked Postiz: try again'], blockedItems: [] })} />);
    expect(screen.queryByLabelText('Caption')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'I checked Postiz: try again' }));
    expect(props.onResolve).toHaveBeenLastCalledWith('I checked Postiz: try again');
  });

  it('shows the kind of the card\'s Postiz record, and a replace with its old and new media IDs', { tags: ['full'] }, () => {
    drawer({ exportRecord: exportRecord({ kind: 'replace', mediaId: 'new-media', replacedMediaId: 'old-media', replacesId: 2 }) });
    expect(screen.getByText('Replaced')).toBeInTheDocument();
    expect(screen.getByText('old-media')).toBeInTheDocument();
    expect(screen.getByText('new-media')).toBeInTheDocument();
  });

  it('shows an upload as Uploaded with its one media ID, and a post as Posted', { tags: ['full'] }, () => {
    const { unmount } = drawer({ exportRecord: exportRecord({ kind: 'upload', mediaId: 'm7', queueId: null }) });
    expect(screen.getByText('Uploaded')).toBeInTheDocument();
    expect(screen.getByText('m7')).toBeInTheDocument();
    expect(screen.queryByText('OLD MEDIA')).toBeNull();
    unmount();
    drawer({ exportRecord: exportRecord({ kind: 'post', mediaId: 'm8' }) });
    expect(screen.getByText('Posted')).toBeInTheDocument();
  });
});

describe('ReviewPage run this card again', () => {
  const pipelines = [{ id: 1, name: 'Join clips', stageCount: 5 }, { id: 2, name: 'Quick cut', stageCount: 3 }];

  it('runs this card again on the pipeline picked, and on its own pipeline when the picker is left as it is', { tags: ['full'] }, () => {
    const onRunCard = vi.fn();
    drawer({ pipelines, onRunCard, onCardAction: vi.fn() }, makeCard({ status: 'review', output, name: 'Coach', folder: '/clips/Coach', pipelineId: 1 }));
    const picker = screen.getByRole('combobox', { name: "Pipeline for this card's run" });
    expect(picker).toHaveValue('1');
    fireEvent.click(screen.getByRole('button', { name: 'Run this card again' }));
    expect(onRunCard).toHaveBeenLastCalledWith(1);
    fireEvent.change(picker, { target: { value: '2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Run this card again' }));
    expect(onRunCard).toHaveBeenLastCalledWith(2);
  });

  it('keeps the card on its own pipeline when it has none of its own yet to pick from', { tags: ['full'] }, () => {
    const onRunCard = vi.fn();
    drawer({ pipelines: [], onRunCard, onCardAction: vi.fn() }, makeCard({ status: 'failed', error: 'x', name: 'Coach', folder: '/clips/Coach', pipelineId: null }));
    fireEvent.click(screen.getByRole('button', { name: 'Run this card again' }));
    expect(onRunCard).toHaveBeenLastCalledWith(undefined);
  });
});

describe('ReviewPage layout', () => {
  const timeline = <div role="region" aria-label="Render timeline">timeline</div>;
  const clips = <div role="region" aria-label="Clip list">clips</div>;
  const FOLLOWS = Node.DOCUMENT_POSITION_FOLLOWING;

  it('shows the finished output large in the top panel, then the timeline, then the clip list, with the right column last', () => {
    const { container } = drawer({ timeline, clips });
    const top = screen.getByRole('region', { name: 'Top panel' });
    const video = top.querySelector('video');
    expect(video).toHaveAttribute('src', '/api/production/passes/9/output');
    expect(video).toHaveClass('h-[min(70vh,640px)]');
    const line = screen.getByRole('region', { name: 'Render timeline' });
    const list = screen.getByRole('region', { name: 'Clip list' });
    const aside = screen.getByRole('complementary', { name: 'Output' });
    expect(top.compareDocumentPosition(line) & FOLLOWS).toBeTruthy();
    expect(line.compareDocumentPosition(list) & FOLLOWS).toBeTruthy();
    expect(list.compareDocumentPosition(aside) & FOLLOWS).toBeTruthy();
    // the clip list is full width, not beside the right column; the output is not in the right column
    expect(aside).not.toContainElement(list);
    expect(aside).not.toContainElement(video as HTMLElement);
    expect(container.querySelectorAll('video')).toHaveLength(1);
  });

  it('shows the open clip in the top panel, hides the output, and puts the clip settings in the right column', () => {
    const { container } = drawer({
      timeline,
      clips,
      editor: <div role="region" aria-label="Clip player"><video src="/clip?clip=a.mp4" /></div>,
      editorSettings: <div role="region" aria-label="Clip settings">settings</div>,
    });
    const top = screen.getByRole('region', { name: 'Top panel' });
    expect(top).toContainElement(screen.getByRole('region', { name: 'Clip player' }));
    expect(container.querySelectorAll('video')).toHaveLength(1);
    expect(container.querySelector('video')).toHaveAttribute('src', '/clip?clip=a.mp4');
    expect(screen.getByRole('complementary', { name: 'Output' })).toContainElement(screen.getByRole('region', { name: 'Clip settings' }));
  });

  it('keeps the top panel at the same height with the progress in it while the output is not ready', () => {
    drawer({ timeline }, makeCard({ status: 'running', stageTitle: 'Join in order', stagePosition: 4, stageCount: 5, output: null }));
    const top = screen.getByRole('region', { name: 'Top panel' });
    expect(top).toHaveTextContent('Join in order · stage 4 of 5');
    expect(top.querySelector('video')).toBeNull();
    expect(top.firstElementChild).toHaveClass('h-[min(70vh,640px)]');
  });

  it('shows the blocked reason in the top panel, where the output would be', () => {
    drawer({ timeline }, makeCard({ status: 'blocked', blockedReason: 'Too long to post', blockedChoices: ['keep_first'] }));
    expect(screen.getByRole('region', { name: 'Top panel' })).toHaveTextContent('Too long to post');
    expect(screen.getByRole('region', { name: 'Top panel' }).firstElementChild).toHaveClass('h-[min(70vh,640px)]');
  });

  it('shows the failed reason in the top panel, where the output would be', () => {
    drawer({ timeline }, makeCard({ status: 'failed', error: 'No clips found in /clips/x' }));
    expect(screen.getByRole('region', { name: 'Top panel' })).toHaveTextContent('No clips found in /clips/x');
  });
});
