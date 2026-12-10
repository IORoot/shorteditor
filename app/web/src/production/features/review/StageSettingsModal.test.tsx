import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../../shared/lib/http';
import type { ProductionApi } from '../../lib/api';
import type { BatchCard, Pass } from '../../lib/types';
import { joinSettings, joinStage } from '../../../shared/test/joinFixtures';
import { makeCard } from '../../test/fixtures';
import { ReviewRoute } from './ReviewRoute';

const output = { path: '/out/a/pass-11/output.mp4', duration: 58, sizeBytes: 5_000_000 };

const schema = {
  type: 'object',
  properties: {
    maxSeconds: { type: 'number', title: 'Max length (seconds)', description: 'The video is cut to this length.', default: 900, minimum: 1 },
    trimFrom: { enum: ['end', 'start'], type: 'string', title: 'Keep first trims from', default: 'end' },
    secretNote: { type: 'string', title: 'Secret note', hidden: true, default: 'x' },
  },
};

const scanSchema = {
  type: 'object',
  properties: {
    extensions: { type: 'array', items: { type: 'string' }, title: 'File types', default: ['mp4', 'mov'] },
  },
};

/** What the server answers for one stage of a card: the pipeline's value, the card's and the merged one. */
const settingsView = (over: Record<string, unknown> = {}) => ({
  stage: 'limit_length',
  title: 'Limit length',
  settingsSchema: schema,
  fields: {
    maxSeconds: { pipeline: 900, card: 300, merged: 300 },
    trimFrom: { pipeline: 'end', card: null, merged: 'end' },
  },
  pipelineChanged: false,
  ...over,
});

const stage = (key: string, title: string) => ({ key, title, status: 'done', startedAt: null, finishedAt: null });

const passWith = (stages: ReturnType<typeof stage>[], over: Partial<Pass> = {}) => ({
  id: 11, batchId: 1, number: 1, status: 'review', stageIndex: 0, stageKey: 'limit_length', blockedReason: null, blockedChoices: [], blockedItems: [],
  error: null, output, overrides: {}, createdAt: '2026-11-26T10:00:00Z', startedAt: null, finishedAt: null, stages, ...over,
}) as unknown as Pass;

function setup({ view = settingsView(), pass = passWith([stage('limit_length', 'Limit length')]), card = makeCard({ status: 'review', output, batchId: 1, passId: 11, name: 'Coach', folder: '/clips/Coach', pipeline: ['Limit length'], pipelineKeys: ['limit_length'], pipelineName: 'Join clips' }) as BatchCard } = {}) {
  const api = {
    cards: vi.fn().mockResolvedValue([card]),
    batchDetail: vi.fn().mockResolvedValue({ batch: { name: 'Coach' }, passes: [pass] }),
    pipelines: vi.fn().mockResolvedValue([]),
    passLog: vi.fn().mockResolvedValue({ lines: [], entries: [] }),
    outputUrl: (id: number) => `/api/production/passes/${id}/output`,
    rerunFrom: vi.fn().mockResolvedValue(pass),
    approve: vi.fn().mockResolvedValue({}),
    stageSettings: vi.fn().mockResolvedValue(view),
    saveStageSettings: vi.fn().mockResolvedValue(pass),
    resetStageSettings: vi.fn().mockResolvedValue(pass),
  };
  render(<ReviewRoute api={api as unknown as ProductionApi} cardId={11} onBack={vi.fn()} />);
  return api;
}

const openStage = async (title: string) => {
  // wait for the batch to load, so the stage's button is the one the page keeps
  await screen.findByText('Done');
  fireEvent.click(await screen.findByRole('button', { name: `Settings for ${title}` }));
  return screen.findByRole('dialog', { name: `${title} settings` });
};

describe('Stage settings modal on the Pass flow', () => {
  it('opens from a stage and shows its visible settings with the card values merged in', async () => {
    const api = setup();
    const dialog = await openStage('Limit length');
    expect(api.stageSettings).toHaveBeenCalledWith(11, 'limit_length');
    expect(within(dialog).getByLabelText('Max length (seconds)')).toHaveValue('300');
    expect(within(dialog).getByText('Keep first trims from')).toBeInTheDocument();
    expect(within(dialog).queryByText('Secret note')).not.toBeInTheDocument();
  });

  it('marks only the changed field and resets it alone, and "Reset all to pipeline" clears every change of the stage', async () => {
    const api = setup();
    const dialog = await openStage('Limit length');
    expect(within(dialog).getAllByText('Changed for this card')).toHaveLength(1);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Reset Max length (seconds) to pipeline' }));
    await waitFor(() => expect(api.resetStageSettings).toHaveBeenCalledWith(11, 'limit_length', 'maxSeconds'));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Reset all to pipeline' }));
    await waitFor(() => expect(api.resetStageSettings).toHaveBeenLastCalledWith(11, 'limit_length'));
  });

  it('Save sends only the changed values, closes, and starts no run', async () => {
    const api = setup();
    const dialog = await openStage('Limit length');
    fireEvent.change(within(dialog).getByLabelText('Max length (seconds)'), { target: { value: '120' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.saveStageSettings).toHaveBeenCalledWith(11, 'limit_length', { maxSeconds: 120 }));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Limit length settings' })).not.toBeInTheDocument());
    expect(api.rerunFrom).not.toHaveBeenCalled();
  });

  it('shows a server field error beside its field and keeps the modal open', async () => {
    const api = setup();
    api.saveStageSettings.mockRejectedValueOnce(new ApiError(422, 'Limit length setting maxSeconds: Input should be greater than 0'));
    const dialog = await openStage('Limit length');
    fireEvent.change(within(dialog).getByLabelText('Max length (seconds)'), { target: { value: '5' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    expect(await within(dialog).findByText('Input should be greater than 0')).toBeInTheDocument();
    expect(dialog).toBeInTheDocument();
  });

  it('says the pipeline changed since the card ran only when it did', async () => {
    setup({ view: settingsView({ pipelineChanged: true }) });
    const dialog = await openStage('Limit length');
    expect(within(dialog).getByText('Pipeline changed since this card ran')).toBeInTheDocument();
  });

  it('does not say the pipeline changed when it did not', async () => {
    setup();
    const dialog = await openStage('Limit length');
    expect(within(dialog).queryByText('Pipeline changed since this card ran')).not.toBeInTheDocument();
  });

  it('opens every stage, Scan folder included, with its list setting', async () => {
    const scan = settingsView({ stage: 'scan_folder', title: 'Scan folder', settingsSchema: scanSchema, fields: { extensions: { pipeline: ['mp4', 'mov'], card: null, merged: ['mp4', 'mov'] } } });
    const pass = passWith([stage('scan_folder', 'Scan folder')], { stageKey: 'scan_folder' });
    const card = makeCard({ status: 'review', output, batchId: 1, passId: 11, pipeline: ['Scan folder'], pipelineKeys: ['scan_folder'], pipelineName: 'Join clips' }) as BatchCard;
    const api = setup({ view: scan, pass, card });
    const dialog = await openStage('Scan folder');
    expect(api.stageSettings).toHaveBeenCalledWith(11, 'scan_folder');
    expect(within(dialog).getByLabelText('File types')).toHaveValue('mp4, mov');
  });
});

describe('Join in order settings on a card', () => {
  const joinView = () => settingsView({
    stage: 'join_pieces', title: 'Join in order', settingsSchema: joinStage.settingsSchema,
    fields: Object.fromEntries(Object.entries(joinSettings).map(([name, value]) => [name, { pipeline: value, card: null, merged: value }])),
  });

  it('draws the size presets, fit buttons and bar colour, and saves what a click changed', async () => {
    const api = setup({
      view: joinView(),
      pass: passWith([stage('join_pieces', 'Join in order')], { stageKey: 'join_pieces' }),
      card: makeCard({ status: 'review', output, batchId: 1, passId: 11, pipeline: ['Join in order'], pipelineKeys: ['join_pieces'], pipelineName: 'Join clips' }) as BatchCard,
    });
    const dialog = await openStage('Join in order');
    expect(within(dialog).getByRole('radio', { name: 'Portrait 1080×1920' })).toHaveAttribute('aria-checked', 'true');
    expect(within(dialog).queryByLabelText('Bar colour')).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('radio', { name: 'Square 1080×1080' }));
    fireEvent.click(within(dialog).getByRole('radio', { name: 'Fit' }));
    expect(within(dialog).getByLabelText('Bar colour')).toHaveValue('#000000');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.saveStageSettings).toHaveBeenCalledWith(11, 'join_pieces', { width: 1080, height: 1080, fit: 'contain' }));
  });

  it('ignores an invalid bar colour once another fit hides the field, and saves the last good colour', async () => {
    const api = setup({
      view: joinView(),
      pass: passWith([stage('join_pieces', 'Join in order')], { stageKey: 'join_pieces' }),
      card: makeCard({ status: 'review', output, batchId: 1, passId: 11, pipeline: ['Join in order'], pipelineKeys: ['join_pieces'], pipelineName: 'Join clips' }) as BatchCard,
    });
    const dialog = await openStage('Join in order');
    fireEvent.click(within(dialog).getByRole('radio', { name: 'Fit' }));
    fireEvent.change(within(dialog).getByLabelText('Bar colour'), { target: { value: '#112233' } });
    fireEvent.change(within(dialog).getByLabelText('Bar colour'), { target: { value: '#12' } });
    fireEvent.click(within(dialog).getByRole('radio', { name: 'Blur' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.saveStageSettings).toHaveBeenCalledWith(11, 'join_pieces', { fit: 'blur', barColor: '#112233' }));
  });
});

describe('Run from here and the replace confirm', () => {
  const postCard = (over: Partial<BatchCard> = {}) => makeCard({ status: 'review', output, batchId: 1, passId: 11, pipeline: ['Post-iz'], pipelineKeys: ['postiz_export'], pipelineName: 'Join clips', canResumeFrom: [true], ...over }) as BatchCard;
  const postPass = () => passWith([stage('postiz_export', 'Post-iz')], { stageKey: 'postiz_export' });
  const postView = () => settingsView({ stage: 'postiz_export', title: 'Post-iz', settingsSchema: { type: 'object', properties: {} }, fields: {} });
  const replaceRefusal = () => new ApiError(409, 'This run replaces the video on 2 channels queued in Postiz. Only the video changes');

  it('says on Post-iz that a replace sends only the video', async () => {
    setup({ view: postView(), pass: postPass(), card: postCard() });
    const dialog = await openStage('Post-iz');
    expect(within(dialog).getByText('A replace sends only the video.')).toBeInTheDocument();
  });

  it('runs the card from this stage with Run from here', async () => {
    const card = makeCard({ status: 'review', output, batchId: 1, passId: 11, name: 'Coach', folder: '/clips/Coach', pipeline: ['Limit length'], pipelineKeys: ['limit_length'], pipelineName: 'Join clips', canResumeFrom: [true] }) as BatchCard;
    const api = setup({ card });
    const dialog = await openStage('Limit length');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Run from here' }));
    await waitFor(() => expect(api.rerunFrom).toHaveBeenCalledWith(11, 0));
  });

  it('greys Run from here out with the reason when this stage cannot start a run', async () => {
    setup({ card: postCard({ canResumeFrom: [false], startReasons: ['Apply my trims changed since the last run'] } as Partial<BatchCard>), view: postView(), pass: postPass() });
    const dialog = await openStage('Post-iz');
    expect(within(dialog).getByRole('button', { name: 'Run from here' })).toBeDisabled();
    expect(within(dialog).getByText('Apply my trims changed since the last run')).toBeInTheDocument();
  });

  it('asks before a run that would replace, names the channels, and runs it only when confirmed', async () => {
    const api = setup({ view: postView(), pass: postPass(), card: postCard() });
    api.rerunFrom.mockRejectedValueOnce(replaceRefusal());
    const dialog = await openStage('Post-iz');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Run from here' }));
    const ask = await screen.findByRole('dialog', { name: 'Replace the video in Postiz?' });
    expect(within(ask).getByText(/replaces the video on 2 channels/)).toBeInTheDocument();
    expect(api.rerunFrom).toHaveBeenLastCalledWith(11, 0);
    fireEvent.click(within(ask).getByRole('button', { name: 'Replace in Postiz' }));
    await waitFor(() => expect(api.rerunFrom).toHaveBeenLastCalledWith(11, 0, true));
  });

  it('asks before approving a card that would replace, and approves with confirm when agreed', async () => {
    const api = setup({ view: postView(), pass: postPass(), card: postCard() });
    api.approve.mockRejectedValueOnce(replaceRefusal());
    fireEvent.click(await screen.findByRole('button', { name: 'Approve' }));
    const ask = await screen.findByRole('dialog', { name: 'Replace the video in Postiz?' });
    fireEvent.click(within(ask).getByRole('button', { name: 'Replace in Postiz' }));
    await waitFor(() => expect(api.approve).toHaveBeenLastCalledWith(11, true));
  });
});

