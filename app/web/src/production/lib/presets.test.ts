import { describe, expect, it } from 'vitest';
import type { Batch } from './types';
import { PATTERN_PRESETS, outputBeside, runOnFor, batchesNow, createCount, defaultManyForm, manyFormFrom, manyIsValid, toBulkRequest, wholeHint, type ManyForm } from './presets';

const many = (over: Partial<ManyForm> = {}): ManyForm => ({ ...defaultManyForm(), parentFolder: '/Volumes/Edit/Collected', pipelineId: 1, ...over });

describe('the batch name and subfolders', () => {
  it('sends the typed batch name, or the parent folder name when it is blank', { tags: ['full'] }, () => {
    expect(toBulkRequest(many({ batchName: '  Coach Saturdays ' })).name).toBe('Coach Saturdays');
    expect(toBulkRequest(many({ batchName: '  ' })).name).toBe('Collected');
  });

  it('sends the ignore flag only when subfolders are ignored, and needs no pattern then', { tags: ['full'] }, () => {
    expect('ignoreSubfolders' in toBulkRequest(many())).toBe(false);
    expect(toBulkRequest(many({ ignoreSubfolders: true, pattern: '' })).ignoreSubfolders).toBe(true);
    expect(manyIsValid(many({ pattern: '' }))).toBe(false);
    expect(manyIsValid(many({ ignoreSubfolders: true, pattern: '' }))).toBe(true);
  });
});

describe('pattern presets', () => {
  it('offers a date-first pattern, any folder, and a custom one', { tags: ['full'] }, () => {
    expect(PATTERN_PRESETS.map((p) => p.id)).toEqual(['date', 'any', 'custom']);
    const date = new RegExp(PATTERN_PRESETS[0].pattern);
    expect(date.test('2026-11-07_Sat_coach')).toBe(true);
    expect(date.test('notes')).toBe(false);
    expect(new RegExp(PATTERN_PRESETS[1].pattern).test('anything at all')).toBe(true);
    expect(PATTERN_PRESETS[2].pattern).toBe('');
  });
});

describe('defaultManyForm', () => {
  it('starts on the date preset with no pipeline and the usual run settings', { tags: ['full'] }, () => {
    expect(defaultManyForm()).toEqual({
      parentFolder: '', presetId: 'date', pattern: PATTERN_PRESETS[0].pattern, nameTemplate: '{name}', batchName: '', ignoreSubfolders: false,
      outputRoot: '', folderTemplate: '{{date}}-{{name}}-{{id}}', runOn: 'any', pipelineId: null, autoRun: false, processOnWorker: false,
      watching: false, watchExisting: false, intervalMinutes: '5', settleMinutes: '10', maxPerCheck: '20',
    });
  });
});

describe('watch fields', () => {
  it('accepts whole numbers inside the limits and explains the rest', { tags: ['full'] }, () => {
    expect(wholeHint('5', 1, 1440)).toBeNull();
    expect(wholeHint('0', 1, 1440)).toBe('Use a whole number from 1 to 1440');
    expect(wholeHint('2.5', 1, 100)).toBe('Use a whole number from 1 to 100');
    expect(wholeHint(' 7 ', 1, 100)).toBeNull();
  });

  it('needs valid watch numbers only while watching, and a pipeline always', () => {
    expect(manyIsValid(many({ intervalMinutes: '0' }))).toBe(true);
    expect(manyIsValid(many({ watching: true, intervalMinutes: '0' }))).toBe(false);
    expect(manyIsValid(many({ watching: true, maxPerCheck: '101' }))).toBe(false);
    expect(manyIsValid(many({ pipelineId: null }))).toBe(false);
  });

});

describe('batchesNow', () => {
  const preview = { matches: [
    { name: 'new1', path: '/p/new1', clipCount: 2, status: 'will_create' },
    { name: 'new2', path: '/p/new2', clipCount: 2, status: 'will_create' },
    { name: 'old', path: '/p/old', clipCount: 2, status: 'already_batched' },
  ] as never, notMatching: 0, truncated: false };

  it('counts one batch for the parent folder, and a watching batch is made even with nothing there yet', { tags: ['full'] }, () => {
    expect(batchesNow(many(), preview)).toBe(1);
    expect(batchesNow(many({ watching: true }), preview)).toBe(1);
    expect(batchesNow(many({ watching: true, watchExisting: true }), preview)).toBe(1);
  });
});

describe('toBulkRequest', () => {
  it('sends the parent folder, pattern, name, pipeline and run setting for one batch', { tags: ['full'] }, () => {
    expect(toBulkRequest(many({ nameTemplate: '{name} coach', runOn: 'studio' }))).toEqual({
      parentFolder: '/Volumes/Edit/Collected', pattern: PATTERN_PRESETS[0].pattern, name: 'Collected', nameTemplate: '{name} coach', runOn: 'studio', pipelineId: 1, autoRun: false,
    });
    expect(toBulkRequest(many({ outputRoot: ' /out ' })).outputRoot).toBe('/out');
  });

  it('a watching batch also sends its watch settings', () => {
    expect(toBulkRequest(many({ watching: true, watchExisting: true, intervalMinutes: '15', settleMinutes: '3', maxPerCheck: '7' }))).toMatchObject({
      watching: true, watchExisting: true, watchIntervalMinutes: 15, watchSettleMinutes: 3, watchMaxPerCheck: 7,
    });
    expect(toBulkRequest(many()).watching).toBeUndefined();
  });
});

describe('createCount', () => {
  const preview = (statuses: string[]) => ({ matches: statuses.map((status, i) => ({ name: `f${i}`, path: `/p/f${i}`, clipCount: 1, status })) as never, notMatching: 0, truncated: false });
  it('is one batch when any folder will be created, and none when every folder is already batched or empty', { tags: ['full'] }, () => {
    expect(createCount(preview(['will_create', 'will_create', 'already_batched', 'no_videos', 'unreadable']))).toBe(1);
    expect(createCount(preview(['already_batched', 'no_videos']))).toBe(0);
  });
});

describe('the default output folder', () => {
  it('is an "output" folder beside the input folder, and nothing when there is no beside', () => {
    expect(outputBeside('/Volumes/Edit/Collected')).toBe('/Volumes/Edit/output');
    expect(outputBeside('/Volumes/Edit/Collected/')).toBe('/Volumes/Edit/output');
    expect(outputBeside('/Collected')).toBe('');
    expect(outputBeside('')).toBe('');
    expect(outputBeside('relative/x')).toBe('');
  });
});

describe('the worker a new batch starts on', () => {
  const workers = [{ id: 'local', label: 'This computer' }, { id: 'studio', label: 'Studio Mac' }];

  it('is the first worker, not "any", once a worker is listed', () => {
    expect(defaultManyForm(workers).runOn).toBe('local');
    expect(defaultManyForm().runOn).toBe('any');
  });

  it('moves a copied old batch off "any" or an unknown worker, and keeps a listed one', () => {
    expect(runOnFor('any', workers)).toBe('local');
    expect(runOnFor('gone', workers)).toBe('local');
    expect(runOnFor('studio', workers)).toBe('studio');
    expect(runOnFor('any', [])).toBe('any');
  });
});

describe('process on worker', () => {
  it('sends the mode only when the option is on', () => {
    expect(toBulkRequest(many({ runOn: 'mac' })).mode).toBeUndefined();
    expect(toBulkRequest(many({ runOn: 'mac', processOnWorker: true })).mode).toBe('process_on_worker');
  });

  it('needs a worker, not any or this computer, when it is on', () => {
    expect(manyIsValid(many({ runOn: 'any', processOnWorker: true }))).toBe(false);
    expect(manyIsValid(many({ runOn: 'local', processOnWorker: true }))).toBe(false);
    expect(manyIsValid(many({ runOn: 'mac', processOnWorker: true }))).toBe(true);
    expect(manyIsValid(many({ runOn: 'any', processOnWorker: false }))).toBe(true);
  });

  it('a duplicated batch keeps its mode', () => {
    const batch = { id: 1, name: 'Coach', inputFolder: '/in', pipelineId: 1, steps: [], runOn: 'mac', mode: 'process_on_worker', outputRoot: '/out', folderTemplate: '{{name}}-{{id}}', createdAt: '', autoRun: false } as Batch;
    expect(manyFormFrom(batch, [{ id: 1, name: 'Join', stageCount: 1 }]).processOnWorker).toBe(true);
  });
});
