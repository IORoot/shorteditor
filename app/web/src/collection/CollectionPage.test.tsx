import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CollectionPage } from './CollectionPage';
import { makeCollector } from './test/fixtures';

function json(body: unknown, status = 200) {
  return new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

/** A small stateful backend: the collector list changes as collectors are copied, deleted and restored. */
function mockCollectors(initial: ReturnType<typeof makeCollector>[], trash: ReturnType<typeof makeCollector>[] = []) {
  let list = [...initial];
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    if (url === '/api/collectors' && method === 'GET') return json(list);
    if (/\/runs$/.test(url)) return json([]);
    const duplicate = url.match(/^\/api\/collectors\/(\d+)\/duplicate$/);
    if (duplicate && method === 'POST') {
      const source = list.find((c) => c.id === Number(duplicate[1]))!;
      const copy = makeCollector({ ...source, id: 99, name: `${source.name} copy` });
      list = [...list, copy];
      return json(copy, 201);
    }
    const restore = url.match(/^\/api\/collectors\/(\d+)\/restore$/);
    if (restore && method === 'POST') {
      const back = trash.find((c) => c.id === Number(restore[1]))!;
      list = [...list, back];
      return json(back);
    }
    const one = url.match(/^\/api\/collectors\/(\d+)$/);
    if (one && method === 'DELETE') {
      const gone = list.find((c) => c.id === Number(one[1]))!;
      trash.push(gone);
      list = list.filter((c) => c.id !== gone.id);
      return new Response(null, { status: 204 });
    }
    return json({ detail: 'not found' }, 404);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('CollectionPage list', () => {
  it('opens a collector edit page when its row is clicked', async () => {
    mockCollectors([makeCollector({ id: 1, name: 'Coach Saturdays' }), makeCollector({ id: 2, name: 'Class Tuesdays' })]);
    render(<CollectionPage />);
    fireEvent.click(await screen.findByRole('button', { name: /Class Tuesdays/ }));
    expect(await screen.findByRole('navigation', { name: 'Breadcrumb' })).toHaveTextContent('Class Tuesdays');
    expect(screen.queryByRole('button', { name: /Coach Saturdays/ })).not.toBeInTheDocument();
  });
});

describe('CollectionPage duplicate', () => {
  it('opens the new copy, not the collector it came from', async () => {
    mockCollectors([makeCollector({ id: 1, name: 'Coach Saturdays' }), makeCollector({ id: 2, name: 'Class Tuesdays' })]);
    render(<CollectionPage />);
    fireEvent.click(await screen.findByRole('button', { name: /Coach Saturdays/ }));
    fireEvent.click(await screen.findByRole('button', { name: 'Duplicate' }));
    await waitFor(() => expect(screen.getByRole('navigation', { name: 'Breadcrumb' })).toHaveTextContent('Coach Saturdays copy'));
  });
});

describe('CollectionPage delete and undo', () => {
  it('deletes a collector from its edit page, then Undo brings it back to the list', async () => {
    const trash: ReturnType<typeof makeCollector>[] = [];
    const fetchMock = mockCollectors([makeCollector({ id: 1, name: 'Coach Saturdays' }), makeCollector({ id: 2, name: 'Class Tuesdays' })], trash);
    render(<CollectionPage />);
    fireEvent.click(await screen.findByRole('button', { name: /Coach Saturdays/ }));

    fireEvent.click(await screen.findByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog', { name: 'Delete collector' })).getByRole('button', { name: 'Delete collector' }));

    const notice = await screen.findByRole('status');
    expect(notice).toHaveTextContent('Deleted Coach Saturdays.');
    expect(await screen.findByRole('button', { name: /Class Tuesdays/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Coach Saturdays/ })).not.toBeInTheDocument();

    fireEvent.click(within(notice).getByRole('button', { name: 'Undo' }));
    expect(await screen.findByRole('button', { name: /Coach Saturdays/ })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith('/api/collectors/1/restore', expect.objectContaining({ method: 'POST' }));
    expect(screen.queryByText('Deleted Coach Saturdays.')).not.toBeInTheDocument();
  });
});

describe('CollectionPage new collector', () => {
  it('opens the New collector dialog when there are no collectors yet', async () => {
    mockCollectors([]);
    render(<CollectionPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'New collector' }));
    expect(await screen.findByRole('dialog', { name: 'New collector' })).toBeInTheDocument();
  });
});
