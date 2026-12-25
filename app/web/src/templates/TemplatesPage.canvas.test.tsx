import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { TemplatesPage } from './TemplatesPage';
import { TemplatesApi } from './lib/api';

function json(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }));
}

const HELLO = { kind: 'text', text: 'Hello', x: 80, y: 80, width: 400, height: 120, color: '#ffffff', fontSize: 64, rotate: 0 };
const WORLD = { kind: 'text', text: 'World', x: 200, y: 400, width: 300, height: 80, color: '#ff00ff', fontSize: 48, rotate: 0 };
const THIRD = { kind: 'text', text: 'Third', x: 500, y: 700, width: 200, height: 60, color: '#00ff00', fontSize: 32, rotate: 0 };

function stubOpenTemplate(template: { id: number; name: string; shape: string; layers: unknown[] }) {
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
    if (url === '/api/production/batches') {
      return json([{ id: 7, batchName: 'Class', cardNumber: 1, output: { path: '/out/clip.mp4' } }]);
    }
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

function frame() {
  return screen.getByTestId('canvas-frame');
}

function mockFrame(width = 1080, height = 1920) {
  const node = frame();
  node.getBoundingClientRect = () => ({
    x: 0, y: 0, left: 0, top: 0, right: width, bottom: height, width, height, toJSON: () => ({}),
  }) as DOMRect;
  return node;
}

function layerNamed(text: string) {
  return screen.getByRole('button', { name: `Layer ${text}` });
}

function drag(target: Element, from: { x: number; y: number }, to: { x: number; y: number }) {
  fireEvent.pointerDown(target, { clientX: from.x, clientY: from.y, button: 0, pointerId: 1 });
  fireEvent.pointerMove(window, { clientX: to.x, clientY: to.y, pointerId: 1 });
  fireEvent.pointerUp(window, { clientX: to.x, clientY: to.y, pointerId: 1 });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('Template editor canvas', () => {
  it('selects a layer on the canvas and shows its typed values', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO, WORLD] });
    await openEditor();
    fireEvent.click(layerNamed('Hello'));
    expect(screen.getByLabelText('Text')).toHaveValue('Hello');
    expect(screen.getByLabelText('X')).toHaveValue(80);
    expect(screen.getByLabelText('Y')).toHaveValue(80);
    fireEvent.click(layerNamed('World'));
    expect(screen.getByLabelText('Text')).toHaveValue('World');
    expect(screen.getByLabelText('X')).toHaveValue(200);
  });

  it('moves a layer by dragging and updates the typed X and Y', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    mockFrame();
    fireEvent.pointerDown(layerNamed('Hello'), { clientX: 100, clientY: 100, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 140, clientY: 130, pointerId: 1 });
    fireEvent.pointerUp(window, { clientX: 140, clientY: 130, pointerId: 1 });
    expect(screen.getByLabelText('X')).toHaveValue(120);
    expect(screen.getByLabelText('Y')).toHaveValue(110);
  });

  it('records one history entry for one drag', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    mockFrame();
    fireEvent.pointerDown(layerNamed('Hello'), { clientX: 100, clientY: 100, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 120, clientY: 100, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 140, clientY: 110, pointerId: 1 });
    fireEvent.pointerUp(window, { clientX: 140, clientY: 110, pointerId: 1 });
    const panel = screen.getByRole('list', { name: 'History' });
    expect(within(panel).getAllByRole('button', { name: 'Move layer' })).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(screen.getByLabelText('X')).toHaveValue(80);
    expect(screen.getByLabelText('Y')).toHaveValue(80);
  });

  it('resizes a layer from a handle and updates width and height', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    mockFrame();
    fireEvent.click(layerNamed('Hello'));
    drag(screen.getByRole('button', { name: 'Resize south-east' }), { x: 480, y: 200 }, { x: 530, y: 240 });
    expect(screen.getByLabelText('Width')).toHaveValue(450);
    expect(screen.getByLabelText('Height')).toHaveValue(160);
  });

  it('rotates a layer from the rotate handle and updates the typed angle', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    mockFrame();
    fireEvent.click(layerNamed('Hello'));
    // Centre of Hello is (280, 140). Dragging the handle to the right of the centre is 90°.
    drag(screen.getByRole('button', { name: 'Rotate layer' }), { x: 280, y: 40 }, { x: 420, y: 140 });
    expect(Number((screen.getByLabelText('Rotate') as HTMLInputElement).value)).toBeCloseTo(90, 0);
  });

  it('follows a typed rotate value on the canvas', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    fireEvent.click(layerNamed('Hello'));
    fireEvent.change(screen.getByLabelText('Rotate'), { target: { value: '45' } });
    expect(layerNamed('Hello').style.transform).toContain('rotate(45deg)');
  });

  it('selects several layers and moves them together', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO, WORLD] });
    await openEditor();
    mockFrame();
    fireEvent.click(layerNamed('Hello'));
    fireEvent.click(layerNamed('World'), { shiftKey: true });
    fireEvent.pointerDown(layerNamed('Hello'), { clientX: 100, clientY: 100, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 110, clientY: 120, pointerId: 1 });
    fireEvent.pointerUp(window, { clientX: 110, clientY: 120, pointerId: 1 });
    fireEvent.click(layerNamed('Hello'));
    expect(screen.getByLabelText('X')).toHaveValue(90);
    expect(screen.getByLabelText('Y')).toHaveValue(100);
    fireEvent.click(layerNamed('World'));
    expect(screen.getByLabelText('X')).toHaveValue(210);
    expect(screen.getByLabelText('Y')).toHaveValue(420);
  });

  it('copies, pastes, duplicates and deletes the selected layers together', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO, WORLD] });
    await openEditor();
    fireEvent.click(layerNamed('Hello'));
    fireEvent.click(layerNamed('World'), { shiftKey: true });
    fireEvent.click(screen.getByRole('button', { name: 'Copy' }));
    fireEvent.click(screen.getByRole('button', { name: 'Paste' }));
    expect(screen.getAllByRole('button', { name: /^Layer / })).toHaveLength(4);
    fireEvent.click(screen.getByRole('button', { name: 'Duplicate' }));
    expect(screen.getAllByRole('button', { name: /^Layer / })).toHaveLength(6);
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    expect(screen.getAllByRole('button', { name: /^Layer / })).toHaveLength(4);
    const panel = screen.getByRole('list', { name: 'History' });
    expect(panel).toHaveTextContent('Paste layers');
    expect(panel).toHaveTextContent('Duplicate layers');
    expect(panel).toHaveTextContent('Delete layers');
  });

  it('nudges with the arrow keys by 1 pixel, or 10 with Shift', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    fireEvent.click(layerNamed('Hello'));
    fireEvent.keyDown(window, { key: 'ArrowRight' });
    expect(screen.getByLabelText('X')).toHaveValue(81);
    fireEvent.keyDown(window, { key: 'ArrowDown', shiftKey: true });
    expect(screen.getByLabelText('Y')).toHaveValue(90);
    fireEvent.keyDown(window, { key: 'ArrowLeft' });
    expect(screen.getByLabelText('X')).toHaveValue(80);
    const panel = screen.getByRole('list', { name: 'History' });
    expect(panel).toHaveTextContent('Nudge layer');
  });

  it('aligns and distributes layers to each other and to the frame', async () => {
    const left = { ...HELLO, text: 'Left', x: 0, width: 100 };
    const mid = { ...WORLD, text: 'Mid', x: 200, width: 100 };
    const right = { ...THIRD, text: 'Right', x: 500, width: 100 };
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [left, mid, right] });
    await openEditor();
    fireEvent.click(layerNamed('Left'));
    fireEvent.click(screen.getByRole('button', { name: 'Align left to frame' }));
    expect(screen.getByLabelText('X')).toHaveValue(0);
    fireEvent.click(layerNamed('Left'));
    fireEvent.click(layerNamed('Mid'), { shiftKey: true });
    fireEvent.click(layerNamed('Right'), { shiftKey: true });
    fireEvent.click(screen.getByRole('button', { name: 'Align left' }));
    fireEvent.click(layerNamed('Mid'));
    expect(screen.getByLabelText('X')).toHaveValue(0);
    fireEvent.click(layerNamed('Right'));
    expect(screen.getByLabelText('X')).toHaveValue(0);
    expect(screen.getByRole('list', { name: 'History' })).toHaveTextContent('Align layers');
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    fireEvent.click(layerNamed('Left'));
    fireEvent.click(layerNamed('Mid'), { shiftKey: true });
    fireEvent.click(layerNamed('Right'), { shiftKey: true });
    fireEvent.click(screen.getByRole('button', { name: 'Distribute horizontally' }));
    fireEvent.click(layerNamed('Mid'));
    expect(screen.getByLabelText('X')).toHaveValue(250);
    expect(screen.getByRole('list', { name: 'History' })).toHaveTextContent('Distribute layers');
  });

  it('aligns a layer to the frame edges', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    fireEvent.click(layerNamed('Hello'));
    fireEvent.click(screen.getByRole('button', { name: 'Align right to frame' }));
    expect(screen.getByLabelText('X')).toHaveValue(680);
    fireEvent.click(screen.getByRole('button', { name: 'Align bottom to frame' }));
    expect(screen.getByLabelText('Y')).toHaveValue(1800);
  });

  it('edits text in place after a double-click', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    fireEvent.doubleClick(layerNamed('Hello'));
    const editor = screen.getByLabelText('Edit text');
    fireEvent.change(editor, { target: { value: 'Hi there' } });
    fireEvent.blur(editor);
    expect(screen.getByLabelText('Text')).toHaveValue('Hi there');
    expect(layerNamed('Hi there')).toBeInTheDocument();
    expect(screen.getByRole('list', { name: 'History' })).toHaveTextContent('Change text');
  });

  it('zooms, fits, goes to 100% and pans, and lets a layer sit outside the frame', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [{ ...HELLO, x: -40, y: -20 }] });
    await openEditor();
    expect(screen.getByLabelText('X')).toHaveValue(-40);
    expect(layerNamed('Hello')).toBeInTheDocument();
    expect(frame().style.overflow).toBe('visible');
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }));
    expect(screen.getByLabelText('Zoom')).toHaveTextContent('125%');
    fireEvent.click(screen.getByRole('button', { name: 'Zoom out' }));
    expect(screen.getByLabelText('Zoom')).toHaveTextContent('100%');
    fireEvent.click(screen.getByRole('button', { name: 'Fit' }));
    fireEvent.click(screen.getByRole('button', { name: '100%' }));
    expect(screen.getByLabelText('Zoom')).toHaveTextContent('100%');
    const viewport = screen.getByTestId('canvas-viewport');
    mockFrame();
    fireEvent.pointerDown(viewport, { clientX: 10, clientY: 10, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 40, clientY: 25, pointerId: 1 });
    fireEvent.pointerUp(window, { clientX: 40, clientY: 25, pointerId: 1 });
    expect(screen.getByTestId('canvas-stage').style.transform).toContain('translate(30px, 15px)');
  });

  it('uses a finished video, a colour or a checkerboard behind the layers, and never saves the background', async () => {
    const store = stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    expect(screen.getByTestId('canvas-background').dataset.background).toBe('checkerboard');
    fireEvent.click(screen.getByRole('radio', { name: 'Colour' }));
    fireEvent.change(screen.getByLabelText('Background colour'), { target: { value: '#112233' } });
    expect(screen.getByTestId('canvas-background').dataset.background).toBe('colour');
    fireEvent.click(screen.getByRole('radio', { name: 'Video' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Class 1' }));
    const video = screen.getByTestId('canvas-background').querySelector('video');
    expect(video).toHaveAttribute('src', '/api/production/passes/7/output');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(store.template.name).toBe('Title'));
    expect(store.template).not.toHaveProperty('background');
    expect(JSON.stringify(store.template)).not.toContain('checkerboard');
    expect(JSON.stringify(store.template)).not.toContain('/api/production/passes/7/output');
  });

  it('changes the template shape from the editor', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    fireEvent.change(screen.getByLabelText('Shape'), { target: { value: '1:1' } });
    expect(screen.getByLabelText('Shape')).toHaveValue('1:1');
    expect(screen.getByRole('list', { name: 'History' })).toHaveTextContent('Change shape');
  });

  it('adds another text layer', async () => {
    stubOpenTemplate({ id: 1, name: 'Title', shape: '9:16', layers: [HELLO] });
    await openEditor();
    fireEvent.click(screen.getByRole('button', { name: 'Add text' }));
    expect(screen.getAllByRole('button', { name: /^Layer / })).toHaveLength(2);
    expect(screen.getByRole('list', { name: 'History' })).toHaveTextContent('Add text');
  });
});
