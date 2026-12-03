import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ExportRecord } from '../../lib/types';
import { ExportMeta } from './ExportMeta';

const record = (over: Partial<ExportRecord> = {}): ExportRecord => ({
  id: 1, cardId: 1, batchId: 1, sourceFolder: '/in/a', sha256: 'abc', status: 'queued', mediaId: 'm-123', queueId: null,
  pipelineId: null, folder: null, postType: null, caption: '', message: '', createdAt: '', updatedAt: '', batchName: 'Batch',
  cardNumber: 1, kind: 'post', postIds: [], replacesId: null, replacedMediaId: null, postStates: [], ...over,
});

describe('ExportMeta', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('copies the new Postiz media ID of a repost with its copy button', () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    render(<ExportMeta record={record({ kind: 'replace', replacedMediaId: 'm-old', mediaId: 'm-new' })} downloadUrl="/api/production/passes/1/output" />);
    fireEvent.click(screen.getByRole('button', { name: 'Copy media ID' }));
    expect(writeText).toHaveBeenCalledWith('m-new');
  });

  it('links to the new cut to download', () => {
    render(<ExportMeta record={record()} downloadUrl="/api/production/passes/1/output" />);
    const link = screen.getByRole('link', { name: 'Download output video' });
    expect(link).toHaveAttribute('href', '/api/production/passes/1/output');
    expect(link).toHaveAttribute('download');
  });

  it('shows no download link when no cut is given', () => {
    render(<ExportMeta record={record()} />);
    expect(screen.queryByRole('link', { name: 'Download output video' })).toBeNull();
  });
});
