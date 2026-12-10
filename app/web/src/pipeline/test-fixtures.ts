import type { PipelineDetail, PipelineSummary, StageInfo, StageStep } from './lib/types';

export const summary = (over: Partial<PipelineSummary> = {}): PipelineSummary => ({
  id: 1, name: 'Join clips', description: 'Join a folder', enabled: true, stageCount: 5, maxSeconds: 900, maxSizeMb: 150, usedBy: 0, updatedAt: '2026-11-17T10:00:00+00:00', steps: steps(), ...over,
});

export const library: StageInfo[] = [
  { key: 'scan_folder', title: 'Scan folder', description: 'Test stage.', transitions: { none: 'pieces' }, position: 'first', settingsSchema: { properties: { maxFiles: { default: 5000, minimum: 1, title: 'Most files to look at', type: 'integer' } } } },
  { key: 'limit_length', title: 'Limit length', description: 'Test stage.', transitions: { pieces: 'pieces' }, position: 'any', settingsSchema: { properties: {
    maxSeconds: { default: 900, minimum: 1, title: 'Max length (seconds)', type: 'number' },
    choice: { title: 'When it is over the limit', anyOf: [{ enum: ['drop_shortest', 'keep_first'], type: 'string' }, { type: 'null' }], default: null },
  } } },
  { key: 'render_output', title: 'Render', description: 'Test stage.', transitions: { video: 'video' }, position: 'last', settingsSchema: { properties: { maxSizeMb: { anyOf: [{ type: 'number' }, { type: 'null' }], default: 150, title: 'Max file size (MB)' } } } },
];

export const steps = (): StageStep[] => [
  { key: 'scan_folder', settings: { maxFiles: 5000 }, enabled: true },
  { key: 'limit_length', settings: { maxSeconds: 900 }, enabled: true },
  { key: 'render_output', settings: { maxSizeMb: 150 }, enabled: true },
];

export const detail = (over: Partial<PipelineDetail> = {}): PipelineDetail => ({
  id: 1, name: 'Join clips', description: 'Join a folder', enabled: true, steps: steps(), createdAt: 't', updatedAt: 't', usedBy: [], recentBatches: [], ...over,
});

const sizePresets = [
  { label: 'Portrait', width: 1080, height: 1920 },
  { label: 'Landscape', width: 1920, height: 1080 },
  { label: 'Square', width: 1080, height: 1080 },
  { label: 'Portrait 4:5', width: 1080, height: 1350 },
];

/** Join in order as the server describes it: size presets, labelled fit options, and a colour shown only for Fit. */
export const joinStage: StageInfo = {
  key: 'join_pieces', title: 'Join in order', description: 'Test stage.', transitions: { pieces: 'video' }, position: 'any',
  settingsSchema: { properties: {
    width: { default: 1080, minimum: 16, maximum: 7680, title: 'Width (pixels)', type: 'integer', presets: sizePresets },
    height: { default: 1920, minimum: 16, maximum: 7680, title: 'Height (pixels)', type: 'integer', presets: sizePresets },
    fps: { default: 30, minimum: 1, maximum: 120, title: 'Frame rate', type: 'integer' },
    fit: { default: 'crop', enum: ['crop', 'blur', 'contain', 'stretch'], title: 'Fit', type: 'string', options: [
      { value: 'crop', label: 'Fill', caption: 'Covers the whole frame and cuts off whatever overflows.' },
      { value: 'blur', label: 'Blur', caption: 'Keeps the whole clip over a blurred copy.' },
      { value: 'contain', label: 'Fit', caption: 'Keeps the whole clip, with solid bars.' },
      { value: 'stretch', label: 'Stretch', caption: 'Squashes the clip to the frame size. Shapes will look distorted.' },
    ] },
    barColor: { default: '#000000', title: 'Bar colour', type: 'string', widget: 'color', showWhen: { field: 'fit', equals: 'contain' } },
    loudness: { default: true, title: 'Level the loudness', type: 'boolean' },
  } },
};

export const joinSettings = { width: 1080, height: 1920, fps: 30, fit: 'crop', barColor: '#000000', loudness: true };
