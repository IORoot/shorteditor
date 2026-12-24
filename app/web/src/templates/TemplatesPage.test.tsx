import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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

function stubOpenTemplate(template: { id: number; name: string; shape: string; layers: unknown[] }) {
  const store = { template: { ...template, layers: [...template.layers] } };
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url === '/api/templates' && (!init || !init.method || init.method === 'GET')) {
      return json([{ id: store.template.id, name: store.template.name, shape: store.template.shape }]);
    }
    if (url === `/api/templates/${store.template.id}` && (!init || !init.method || init.method === 'GET')) {
      return json(store.template);
    }
    if (url === `/api/templates/${store.template.id}` && init?.method === 'PUT') {
      store.template = { id: store.template.id, ...JSON.parse(String(init.body)) };
      return json(store.template);
    }
    return json({ detail: 'not found' }, 404);
  }));
  return store;
}

async function openTitleEditor() {
  render(<TemplatesPage api={new TemplatesApi()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Title' }));
  expect(await screen.findByRole('heading', { name: 'Edit template' })).toBeInTheDocument();
}

describe('Template editor history', () => {
  it('undoes a rename from the Undo button', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [] });
    await openTitleEditor();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Opener' } });
    expect(screen.getByLabelText('Name')).toHaveValue('Opener');
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(screen.getByLabelText('Name')).toHaveValue('Title');
  });

  it('redoes an undone rename from the Redo button', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [] });
    await openTitleEditor();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Opener' } });
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    fireEvent.click(screen.getByRole('button', { name: 'Redo' }));
    expect(screen.getByLabelText('Name')).toHaveValue('Opener');
  });

  it('undoes and redoes with Cmd+Z and Shift+Cmd+Z', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [] });
    await openTitleEditor();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Opener' } });
    fireEvent.keyDown(window, { key: 'z', metaKey: true });
    expect(screen.getByLabelText('Name')).toHaveValue('Title');
    fireEvent.keyDown(window, { key: 'z', metaKey: true, shiftKey: true });
    expect(screen.getByLabelText('Name')).toHaveValue('Opener');
  });

  it('undoes and redoes with Ctrl+Z and Shift+Ctrl+Z', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [] });
    await openTitleEditor();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Opener' } });
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true });
    expect(screen.getByLabelText('Name')).toHaveValue('Title');
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true, shiftKey: true });
    expect(screen.getByLabelText('Name')).toHaveValue('Opener');
  });

  it('names each change in the history panel', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [] });
    await openTitleEditor();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Opener' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add text' }));
    const panel = screen.getByRole('list', { name: 'History' });
    expect(panel).toHaveTextContent('Change name');
    expect(panel).toHaveTextContent('Add text');
  });

  it('jumps back and forward when a history entry is clicked', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [] });
    await openTitleEditor();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Opener' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add text' }));
    expect(screen.getByLabelText('Text')).toBeInTheDocument();
    const panel = screen.getByRole('list', { name: 'History' });
    fireEvent.click(within(panel).getByRole('button', { name: 'Change name' }));
    expect(screen.getByLabelText('Name')).toHaveValue('Opener');
    expect(screen.queryByLabelText('Text')).not.toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('button', { name: 'Add text' }));
    expect(screen.getByLabelText('Text')).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('button', { name: 'Open' }));
    expect(screen.getByLabelText('Name')).toHaveValue('Title');
  });

  it('treats one burst of typing in a field as one history entry', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [] });
    await openTitleEditor();
    const name = screen.getByLabelText('Name');
    fireEvent.change(name, { target: { value: 'O' } });
    fireEvent.change(name, { target: { value: 'Op' } });
    fireEvent.change(name, { target: { value: 'Opener' } });
    const panel = screen.getByRole('list', { name: 'History' });
    expect(within(panel).getAllByRole('button', { name: 'Change name' })).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(screen.getByLabelText('Name')).toHaveValue('Title');
  });

  it('starts a new typing entry after the field is left', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [] });
    await openTitleEditor();
    const name = screen.getByLabelText('Name');
    fireEvent.change(name, { target: { value: 'Opener' } });
    fireEvent.blur(name);
    fireEvent.change(name, { target: { value: 'Other' } });
    const panel = screen.getByRole('list', { name: 'History' });
    expect(within(panel).getAllByRole('button', { name: 'Change name' })).toHaveLength(2);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(screen.getByLabelText('Name')).toHaveValue('Opener');
  });

  it('drops later history entries after a new change', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [] });
    await openTitleEditor();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Opener' } });
    fireEvent.blur(screen.getByLabelText('Name'));
    fireEvent.click(screen.getByRole('button', { name: 'Add text' }));
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Other' } });
    const panel = screen.getByRole('list', { name: 'History' });
    expect(within(panel).queryByRole('button', { name: 'Add text' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Redo' })).toBeDisabled();
    expect(screen.getByLabelText('Name')).toHaveValue('Other');
  });

  it('clears history when the editor is left', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [] });
    await openTitleEditor();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Opener' } });
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Title' }));
    expect(await screen.findByRole('heading', { name: 'Edit template' })).toBeInTheDocument();
    expect(screen.getByLabelText('Name')).toHaveValue('Title');
    const panel = screen.getByRole('list', { name: 'History' });
    expect(within(panel).queryByRole('button', { name: 'Change name' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Undo' })).toBeDisabled();
  });
});
