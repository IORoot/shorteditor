import type { StageInfo } from '../lib/types';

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
