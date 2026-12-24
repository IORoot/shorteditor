import { SHAPE_SIZE, rotateOf, type Shape, type TextLayer } from '../shared/drawing/draw';

export type Handle = 'nw' | 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w';

export interface Point {
  x: number;
  y: number;
}

export function cloneLayers(layers: TextLayer[]): TextLayer[] {
  return layers.map((layer) => ({ ...layer, rotate: rotateOf(layer) }));
}

export function withRotate(layer: TextLayer): TextLayer {
  return { ...layer, rotate: rotateOf(layer) };
}

function centre(layer: TextLayer): Point {
  return { x: layer.x + layer.width / 2, y: layer.y + layer.height / 2 };
}

function toLocal(layer: TextLayer, point: Point): Point {
  const mid = centre(layer);
  const rad = (-rotateOf(layer) * Math.PI) / 180;
  const dx = point.x - mid.x;
  const dy = point.y - mid.y;
  return {
    x: dx * Math.cos(rad) - dy * Math.sin(rad) + layer.width / 2,
    y: dx * Math.sin(rad) + dy * Math.cos(rad) + layer.height / 2,
  };
}

export function hitsLayer(layer: TextLayer, point: Point): boolean {
  const local = toLocal(layer, point);
  return local.x >= 0 && local.y >= 0 && local.x <= layer.width && local.y <= layer.height;
}

export function topLayerAt(layers: TextLayer[], point: Point): number | null {
  for (let index = layers.length - 1; index >= 0; index -= 1) {
    if (hitsLayer(layers[index], point)) return index;
  }
  return null;
}

export function moveSelected(layers: TextLayer[], selected: number[], dx: number, dy: number): TextLayer[] {
  return layers.map((layer, index) => (selected.includes(index) ? { ...layer, x: layer.x + dx, y: layer.y + dy } : layer));
}

export function resizeLayer(layer: TextLayer, handle: Handle, dx: number, dy: number): TextLayer {
  let { x, y, width, height } = layer;
  if (handle.includes('e')) width += dx;
  if (handle.includes('s')) height += dy;
  if (handle.includes('w')) {
    x += dx;
    width -= dx;
  }
  if (handle.includes('n')) {
    y += dy;
    height -= dy;
  }
  if (width < 8) {
    if (handle.includes('w')) x -= 8 - width;
    width = 8;
  }
  if (height < 8) {
    if (handle.includes('n')) y -= 8 - height;
    height = 8;
  }
  return { ...layer, x, y, width, height };
}

export function angleAt(layer: TextLayer, point: Point): number {
  const mid = centre(layer);
  return (Math.atan2(point.y - mid.y, point.x - mid.x) * 180) / Math.PI;
}

export function nudgeSelected(layers: TextLayer[], selected: number[], dx: number, dy: number): TextLayer[] {
  return moveSelected(layers, selected, dx, dy);
}

function selectedLayers(layers: TextLayer[], selected: number[]): { index: number; layer: TextLayer }[] {
  return selected.map((index) => ({ index, layer: layers[index] })).filter((item) => item.layer);
}

export function alignSelected(layers: TextLayer[], selected: number[], edge: 'left' | 'center' | 'right' | 'top' | 'middle' | 'bottom', shape: Shape, toFrame: boolean): TextLayer[] {
  const items = selectedLayers(layers, selected);
  if (items.length === 0) return layers;
  const design = SHAPE_SIZE[shape];
  const box = toFrame || items.length === 1
    ? { left: 0, top: 0, right: design.width, bottom: design.height }
    : {
        left: Math.min(...items.map((item) => item.layer.x)),
        top: Math.min(...items.map((item) => item.layer.y)),
        right: Math.max(...items.map((item) => item.layer.x + item.layer.width)),
        bottom: Math.max(...items.map((item) => item.layer.y + item.layer.height)),
      };
  return layers.map((layer, index) => {
    if (!selected.includes(index)) return layer;
    if (edge === 'left') return { ...layer, x: box.left };
    if (edge === 'right') return { ...layer, x: box.right - layer.width };
    if (edge === 'center') return { ...layer, x: (box.left + box.right) / 2 - layer.width / 2 };
    if (edge === 'top') return { ...layer, y: box.top };
    if (edge === 'bottom') return { ...layer, y: box.bottom - layer.height };
    return { ...layer, y: (box.top + box.bottom) / 2 - layer.height / 2 };
  });
}

export function distributeSelected(layers: TextLayer[], selected: number[], axis: 'horizontal' | 'vertical'): TextLayer[] {
  const items = selectedLayers(layers, selected);
  if (items.length < 3) return layers;
  const sorted = items.slice().sort((a, b) => (axis === 'horizontal' ? a.layer.x - b.layer.x : a.layer.y - b.layer.y));
  const first = sorted[0].layer;
  const last = sorted[sorted.length - 1].layer;
  const start = axis === 'horizontal' ? first.x : first.y;
  const end = axis === 'horizontal' ? last.x + last.width : last.y + last.height;
  const total = sorted.reduce((sum, item) => sum + (axis === 'horizontal' ? item.layer.width : item.layer.height), 0);
  const gap = (end - start - total) / (sorted.length - 1);
  let cursor = start;
  const placed = new Map<number, number>();
  for (const item of sorted) {
    placed.set(item.index, cursor);
    cursor += (axis === 'horizontal' ? item.layer.width : item.layer.height) + gap;
  }
  return layers.map((layer, index) => {
    const next = placed.get(index);
    if (next === undefined) return layer;
    return axis === 'horizontal' ? { ...layer, x: next } : { ...layer, y: next };
  });
}

export function pasteLayers(existing: TextLayer[], copied: TextLayer[], offset = 20): TextLayer[] {
  return [...existing, ...copied.map((layer) => ({ ...layer, x: layer.x + offset, y: layer.y + offset }))];
}

export function designPoint(frame: DOMRect, shape: Shape, clientX: number, clientY: number): Point {
  const design = SHAPE_SIZE[shape];
  const width = frame.width || 1;
  const height = frame.height || 1;
  return {
    x: ((clientX - frame.left) / width) * design.width,
    y: ((clientY - frame.top) / height) * design.height,
  };
}
