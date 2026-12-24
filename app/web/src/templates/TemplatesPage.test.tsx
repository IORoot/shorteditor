import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { TemplatesPage } from './TemplatesPage';
import { TemplatesApi } from './lib/api';

function json(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }));
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('Templates tab', () => {
  it('lists templates, creates one, opens it, and saves a renamed text layer', async () => {
    const store: { templates: { id: number; name: string; shape: string; layers: unknown[] }[] } = { templates: [] };
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      if (url === '/api/templates' && (!init || init.method === 'GET' || !init.method)) return json(store.templates.map(({ id, name, shape }) => ({ id, name, shape })));
      if (url === '/api/templates' && init?.method === 'POST') {
        const body = JSON.parse(String(init.body));
        const made = { id: 1, name: body.name, shape: body.shape, layers: [] };
        store.templates = [made];
        return json(made, 201);
      }
      if (url === '/api/templates/1' && (!init || !init.method || init.method === 'GET')) return json(store.templates[0]);
      if (url === '/api/templates/1' && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body));
        store.templates[0] = { id: 1, ...body };
        return json(store.templates[0]);
      }
      return json({ detail: 'not found' }, 404);
    }));

    render(<TemplatesPage api={new TemplatesApi()} />);
    expect(await screen.findByRole('heading', { name: 'Templates' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'New template' }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Title' } });
    fireEvent.change(screen.getByLabelText('Shape'), { target: { value: '9:16' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create' }));

    expect(await screen.findByRole('button', { name: 'Title' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Title' }));

    expect(await screen.findByLabelText('Name')).toHaveValue('Title');
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Opener' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add text' }));
    fireEvent.change(screen.getByLabelText('Text'), { target: { value: 'Hello' } });
    fireEvent.change(screen.getByLabelText('X'), { target: { value: '40' } });
    fireEvent.change(screen.getByLabelText('Y'), { target: { value: '80' } });
    fireEvent.change(screen.getByLabelText('Width'), { target: { value: '200' } });
    fireEvent.change(screen.getByLabelText('Height'), { target: { value: '60' } });
    fireEvent.change(screen.getByLabelText('Colour'), { target: { value: '#ff00ff' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(store.templates[0].name).toBe('Opener'));
    expect(store.templates[0].layers).toEqual([
      expect.objectContaining({ kind: 'text', text: 'Hello', x: 40, y: 80, width: 200, height: 60, color: '#ff00ff' }),
    ]);
  });
});
