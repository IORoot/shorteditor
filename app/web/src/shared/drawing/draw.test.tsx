import { describe, expect, it } from 'vitest';
import { SHAPE_SIZE, drawTemplate, scaleOf } from './draw';

describe('drawing a template', () => {
  it('knows the four design sizes', () => {
    expect(SHAPE_SIZE['9:16']).toEqual({ width: 1080, height: 1920 });
    expect(SHAPE_SIZE['4:5']).toEqual({ width: 1080, height: 1350 });
    expect(SHAPE_SIZE['1:1']).toEqual({ width: 1080, height: 1080 });
    expect(SHAPE_SIZE['16:9']).toEqual({ width: 1920, height: 1080 });
  });

  it('scales a template to a video of the same shape', () => {
    expect(scaleOf('9:16', 180, 320)).toBeCloseTo(180 / 1080);
  });

  it('places a text layer at the scaled position', () => {
    const root = document.createElement('div');
    drawTemplate(root, {
      shape: '9:16',
      layers: [{ kind: 'text', text: 'Hello', x: 120, y: 180, width: 240, height: 80, color: '#ff00ff', fontSize: 48 }],
    }, { width: 180, height: 320 });
    const layer = root.querySelector('[data-layer]') as HTMLElement;
    expect(layer.style.left).toBe(`${120 * 180 / 1080}px`);
    expect(layer.style.top).toBe(`${180 * 320 / 1920}px`);
    expect(layer.style.color).toBe('rgb(255, 0, 255)');
    expect(layer.textContent).toBe('Hello');
  });

  it('rotates a text layer around its centre', () => {
    const root = document.createElement('div');
    drawTemplate(root, {
      shape: '1:1',
      layers: [{ kind: 'text', text: 'Hello', x: 10, y: 10, width: 100, height: 40, color: '#ffffff', fontSize: 24, rotate: 30 }],
    }, { width: 1080, height: 1080 });
    const layer = root.querySelector('[data-layer]') as HTMLElement;
    expect(layer.style.transform).toBe('rotate(30deg)');
  });

  it('lets layers sit outside the frame when clipping is off', () => {
    const root = document.createElement('div');
    drawTemplate(root, {
      shape: '1:1',
      layers: [{ kind: 'text', text: 'Hello', x: -20, y: -10, width: 100, height: 40, color: '#ffffff', fontSize: 24 }],
    }, { width: 1080, height: 1080 }, { clip: false });
    expect(root.style.overflow).toBe('visible');
  });

  it('never draws a grid, even when the template carries grid settings', () => {
    const root = document.createElement('div');
    drawTemplate(root, {
      shape: '1:1',
      layers: [{ kind: 'text', text: 'Hello', x: 10, y: 10, width: 100, height: 40, color: '#ffffff', fontSize: 24 }],
      grid: { visible: true, columns: 4, colour: '#ff0000' },
    } as never, { width: 1080, height: 1080 });
    expect(root.querySelector('[data-testid="canvas-grid"]')).toBeNull();
    expect(root.innerHTML).not.toContain('grid');
    expect(root.querySelectorAll('line')).toHaveLength(0);
  });
});
