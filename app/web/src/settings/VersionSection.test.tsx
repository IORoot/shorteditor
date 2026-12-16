import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { REPO_URL, VersionSection, versionLine } from './VersionSection';

const COMMIT = '3861e84a9c1f0d2b7e6a5f4c3b2a1908f7e6d5c4';

function renderWith(version: () => Promise<unknown>) {
  const api = { version: vi.fn(version) };
  render(<VersionSection api={api as never} />);
  return api;
}

describe('VersionSection', () => {
  it('shows the build, the short commit, a link to the commit and the repo', { tags: ['full'] }, async () => {
    renderWith(() => Promise.resolve({ commit: COMMIT, build: 42 }));
    expect(await screen.findByText('Short Editor build 42 (commit 3861e84)')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'View commit 3861e84 on GitHub' })).toHaveAttribute('href', `${REPO_URL}/commit/${COMMIT}`);
    expect(screen.getByRole('link', { name: 'Repository on GitHub' })).toHaveAttribute('href', REPO_URL);
  });

  it('copies the one version line', { tags: ['full'] }, async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    renderWith(() => Promise.resolve({ commit: COMMIT, build: 42 }));
    fireEvent.click(await screen.findByRole('button', { name: 'Copy version' }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('Short Editor build 42 (commit 3861e84)'));
    expect(screen.getByRole('button', { name: 'Copied' })).toBeInTheDocument();
  });

  it('says it is a development build when the image has no commit', { tags: ['full'] }, async () => {
    renderWith(() => Promise.resolve({ commit: null, build: null }));
    expect(await screen.findByText('Short Editor development build')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /View commit/ })).toBeNull();
  });

  it('leaves out the build number when the image has none', { tags: ['full'] }, () => {
    expect(versionLine({ commit: COMMIT, build: null })).toBe('Short Editor (commit 3861e84)');
  });

  it('says so when the version cannot be read', { tags: ['full'] }, async () => {
    renderWith(() => Promise.reject(new Error('down')));
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not read the version');
  });
});
