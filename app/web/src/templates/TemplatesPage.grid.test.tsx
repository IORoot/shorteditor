import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { TemplatesPage } from './TemplatesPage';
import { TemplatesApi } from './lib/api';

function json(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }));
}

const HELLO = { kind: 'text', text: 'Hello', x: 80, y: 80, width: 400, height: 120, color: '#ffffff', fontSize: 64, rotate: 0 };
const WORLD = { kind: 'text', text: 'World', x: 200, y: 400, width: 300, height: 80, color: '#ff00ff', fontSize: 48, rotate: 0 };

function stubOpenTemplate(template: { id: number; name: string; shape: string; layers: unknown[]; grid?: unknown }) {
  const store = { template: { ...template, layers: template.layers.map((layer) => ({ ...(layer as object) })) } };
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
    if (url === '/api/production/batches') return json([]);
    return json({ detail: 'not found' }, 404);
  }));
  return store;
}

async function openEditor() {
  render(<TemplatesPage api={new TemplatesApi()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Title' }));
  expect(await screen.findByRole('heading', { name: 'Edit template' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '100%' }));
}

function mockFrame(width = 1080, height = 1920) {
  const node = screen.getByTestId('canvas-frame');
  node.getBoundingClientRect = () => ({
    x: 0, y: 0, left: 0, top: 0, right: width, bottom: height, width, height, toJSON: () => ({}),
  }) as DOMRect;
  return node;
}

function layerNamed(text: string) {
  return screen.getByRole('button', { name: `Layer ${text}` });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('Template editor grid', () => {
  it('shows and hides a grid over the canvas', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    expect(screen.queryByTestId('canvas-grid')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show grid' }));
    expect(screen.getByTestId('canvas-grid')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show grid' }));
    expect(screen.queryByTestId('canvas-grid')).not.toBeInTheDocument();
  });

  it('sets columns and rows by count or size, with margin, offset, colour and opacity', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show grid' }));
    fireEvent.change(screen.getByLabelText('Columns by'), { target: { value: 'count' } });
    fireEvent.change(screen.getByLabelText('Columns'), { target: { value: '4' } });
    fireEvent.change(screen.getByLabelText('Rows by'), { target: { value: 'count' } });
    fireEvent.change(screen.getByLabelText('Rows'), { target: { value: '4' } });
    fireEvent.change(screen.getByLabelText('Margin'), { target: { value: '40' } });
    fireEvent.change(screen.getByLabelText('Offset X'), { target: { value: '10' } });
    fireEvent.change(screen.getByLabelText('Offset Y'), { target: { value: '20' } });
    fireEvent.change(screen.getByLabelText('Grid colour'), { target: { value: '#ff0000' } });
    fireEvent.change(screen.getByLabelText('Grid opacity'), { target: { value: '0.5' } });
    const grid = screen.getByTestId('canvas-grid');
    const vertical = [...grid.querySelectorAll('line')].filter((line) => line.getAttribute('x1') === line.getAttribute('x2'));
    expect(vertical.map((line) => Number(line.getAttribute('x1')))).toEqual([40, 50, 300, 550, 800, 1040]);
    expect(grid.querySelector('line')?.getAttribute('stroke')).toBe('#ff0000');
    expect(grid.querySelector('line')?.getAttribute('stroke-opacity')).toBe('0.5');
    fireEvent.change(screen.getByLabelText('Columns by'), { target: { value: 'size' } });
    fireEvent.change(screen.getByLabelText('Columns'), { target: { value: '200' } });
    fireEvent.change(screen.getByLabelText('Offset X'), { target: { value: '0' } });
    const sized = [...screen.getByTestId('canvas-grid').querySelectorAll('line')]
      .filter((line) => line.getAttribute('x1') === line.getAttribute('x2'))
      .map((line) => Number(line.getAttribute('x1')));
    expect(sized).toEqual([40, 240, 440, 640, 840, 1040]);
  });

  it('keeps showing the grid and snapping to it as separate switches', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    mockFrame();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show grid' }));
    expect(screen.getByRole('checkbox', { name: 'Snap to grid' })).not.toBeChecked();
    fireEvent.pointerDown(layerNamed('Hello'), { clientX: 100, clientY: 100, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 108, clientY: 100, pointerId: 1 });
    fireEvent.pointerUp(window, { clientX: 108, clientY: 100, pointerId: 1 });
    expect(screen.getByLabelText('X')).toHaveValue(88);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show grid' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Snap to grid' }));
    expect(screen.queryByTestId('canvas-grid')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Columns by'), { target: { value: 'count' } });
    fireEvent.change(screen.getByLabelText('Columns'), { target: { value: '12' } });
    fireEvent.pointerDown(layerNamed('Hello'), { clientX: 100, clientY: 100, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 108, clientY: 100, pointerId: 1 });
    fireEvent.pointerUp(window, { clientX: 108, clientY: 100, pointerId: 1 });
    expect(screen.getByLabelText('X')).toHaveValue(90);
  });

  it('snaps a moving layer to the frame edges and centre, and shows a guide', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    mockFrame();
    fireEvent.pointerDown(layerNamed('Hello'), { clientX: 100, clientY: 100, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 25, clientY: 100, pointerId: 1 });
    expect(screen.getByLabelText('X')).toHaveValue(0);
    expect(screen.getByTestId('snap-guide')).toBeInTheDocument();
    fireEvent.pointerUp(window, { clientX: 25, clientY: 100, pointerId: 1 });
    expect(screen.queryByTestId('snap-guide')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    fireEvent.pointerDown(layerNamed('Hello'), { clientX: 100, clientY: 100, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 358, clientY: 100, pointerId: 1 });
    fireEvent.pointerUp(window, { clientX: 358, clientY: 100, pointerId: 1 });
    expect(screen.getByLabelText('X')).toHaveValue(340);
  });

  it('snaps a moving layer to another layer', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO, WORLD] });
    await openEditor();
    mockFrame();
    fireEvent.click(layerNamed('Hello'));
    // World left is 200. Hello width 400, so Hello left at 196 puts its right at 596; drag Hello so its left is near 200.
    fireEvent.pointerDown(layerNamed('Hello'), { clientX: 100, clientY: 100, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 216, clientY: 100, pointerId: 1 });
    fireEvent.pointerUp(window, { clientX: 216, clientY: 100, pointerId: 1 });
    expect(screen.getByLabelText('X')).toHaveValue(200);
    expect(screen.getByRole('list', { name: 'History' })).toHaveTextContent('Move layer');
  });

  it('turns snapping off while Cmd or Ctrl is held', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    mockFrame();
    fireEvent.pointerDown(layerNamed('Hello'), { clientX: 100, clientY: 100, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 25, clientY: 100, pointerId: 1, metaKey: true });
    fireEvent.pointerUp(window, { clientX: 25, clientY: 100, pointerId: 1, metaKey: true });
    expect(screen.getByLabelText('X')).toHaveValue(5);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    fireEvent.pointerDown(layerNamed('Hello'), { clientX: 100, clientY: 100, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 25, clientY: 100, pointerId: 1, ctrlKey: true });
    fireEvent.pointerUp(window, { clientX: 25, clientY: 100, pointerId: 1, ctrlKey: true });
    expect(screen.getByLabelText('X')).toHaveValue(5);
  });

  it('snaps a move to the frame at the current zoom', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }));
    mockFrame(1350, 2400);
    fireEvent.pointerDown(layerNamed('Hello'), { clientX: 125, clientY: 125, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 31.25, clientY: 125, pointerId: 1 });
    fireEvent.pointerUp(window, { clientX: 31.25, clientY: 125, pointerId: 1 });
    expect(screen.getByLabelText('X')).toHaveValue(0);
  });

  it('snaps a resize to the frame at the current zoom', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [{ ...HELLO, x: 600, width: 400 }] });
    await openEditor();
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }));
    mockFrame(1350, 2400);
    fireEvent.click(layerNamed('Hello'));
    // 125% zoom: design 1074 is client 1342.5. Right edge of the layer is 1000; drag east handle near the frame edge 1080.
    fireEvent.pointerDown(screen.getByRole('button', { name: 'Resize east' }), { clientX: 1250, clientY: 175, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 1342.5, clientY: 175, pointerId: 1 });
    fireEvent.pointerUp(window, { clientX: 1342.5, clientY: 175, pointerId: 1 });
    expect(screen.getByLabelText('Width')).toHaveValue(480);
    expect(screen.getByLabelText('X')).toHaveValue(600);
  });

  it('records grid setting changes in history', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show grid' }));
    fireEvent.change(screen.getByLabelText('Columns'), { target: { value: '6' } });
    expect(screen.getByRole('list', { name: 'History' })).toHaveTextContent('Show grid');
    expect(screen.getByRole('list', { name: 'History' })).toHaveTextContent('Change grid');
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(screen.getByLabelText('Columns')).toHaveValue(12);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(screen.getByRole('checkbox', { name: 'Show grid' })).not.toBeChecked();
    expect(screen.queryByTestId('canvas-grid')).not.toBeInTheDocument();
  });

  it('saves the grid with the template and never draws it in the canvas frame', async () => {
    const store = stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show grid' }));
    fireEvent.change(screen.getByLabelText('Columns'), { target: { value: '8' } });
    fireEvent.change(screen.getByLabelText('Grid colour'), { target: { value: '#abcdef' } });
    expect(screen.getByTestId('canvas-frame').querySelector('[data-testid="canvas-grid"]')).toBeNull();
    expect(screen.getByTestId('canvas-frame').innerHTML).not.toContain('canvas-grid');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(store.template).toHaveProperty('grid'));
    expect(store.template.grid).toEqual(expect.objectContaining({ visible: true, columns: 8, colour: '#abcdef' }));
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Title' }));
    expect(await screen.findByRole('checkbox', { name: 'Show grid' })).toBeChecked();
    expect(screen.getByLabelText('Columns')).toHaveValue(8);
    expect(screen.getByTestId('canvas-grid')).toBeInTheDocument();
  });
});
