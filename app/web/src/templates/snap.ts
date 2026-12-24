import { SHAPE_SIZE, type Shape, type TextLayer } from '../shared/drawing/draw';
import type { Handle } from './canvasMath';
import { gridLines, type GridSettings } from './grid';

/** Snap distance in screen pixels, so it feels the same at every zoom. */
export const SNAP_SCREEN_PX = 8;

export interface SnapGuides {
  vertical: number[];
  horizontal: number[];
}

export interface SnapResult {
  layers: TextLayer[];
  guides: SnapGuides;
}

function thresholdOf(zoom: number): number {
  return SNAP_SCREEN_PX / Math.max(zoom, 0.01);
}

function unique(values: number[]): number[] {
  return [...new Set(values.map((value) => Math.round(value * 1000) / 1000))];
}

function targetsOf(layers: TextLayer[], selected: number[], shape: Shape, grid: GridSettings): { xs: number[]; ys: number[] } {
  const design = SHAPE_SIZE[shape];
  const xs = [0, design.width / 2, design.width];
  const ys = [0, design.height / 2, design.height];
  layers.forEach((layer, index) => {
    if (selected.includes(index)) return;
    xs.push(layer.x, layer.x + layer.width / 2, layer.x + layer.width);
    ys.push(layer.y, layer.y + layer.height / 2, layer.y + layer.height);
  });
  if (grid.snap) {
    const lines = gridLines(shape, grid);
    xs.push(...lines.vertical);
    ys.push(...lines.horizontal);
  }
  return { xs: unique(xs), ys: unique(ys) };
}

function bestSnap(moving: number[], targets: number[], threshold: number): { delta: number; at: number } | null {
  let best: { delta: number; at: number } | null = null;
  for (const edge of moving) {
    for (const target of targets) {
      const delta = target - edge;
      if (Math.abs(delta) > threshold) continue;
      if (best === null || Math.abs(delta) < Math.abs(best.delta)) best = { delta, at: target };
    }
  }
  return best;
}

function boxOf(layers: TextLayer[], selected: number[]): { left: number; top: number; right: number; bottom: number } | null {
  const items = selected.map((index) => layers[index]).filter(Boolean);
  if (items.length === 0) return null;
  return {
    left: Math.min(...items.map((layer) => layer.x)),
    top: Math.min(...items.map((layer) => layer.y)),
    right: Math.max(...items.map((layer) => layer.x + layer.width)),
    bottom: Math.max(...items.map((layer) => layer.y + layer.height)),
  };
}

export function snapMove(
  layers: TextLayer[],
  selected: number[],
  shape: Shape,
  grid: GridSettings,
  zoom: number,
  options: { snapOff: boolean },
): SnapResult {
  if (options.snapOff) return { layers, guides: { vertical: [], horizontal: [] } };
  const box = boxOf(layers, selected);
  if (!box) return { layers, guides: { vertical: [], horizontal: [] } };
  const targets = targetsOf(layers, selected, shape, grid);
  const threshold = thresholdOf(zoom);
  const snapX = bestSnap([box.left, (box.left + box.right) / 2, box.right], targets.xs, threshold);
  const snapY = bestSnap([box.top, (box.top + box.bottom) / 2, box.bottom], targets.ys, threshold);
  const dx = snapX?.delta ?? 0;
  const dy = snapY?.delta ?? 0;
  return {
    layers: layers.map((layer, index) => (selected.includes(index) ? { ...layer, x: layer.x + dx, y: layer.y + dy } : layer)),
    guides: {
      vertical: snapX ? [snapX.at] : [],
      horizontal: snapY ? [snapY.at] : [],
    },
  };
}

export function snapResize(
  layers: TextLayer[],
  index: number,
  handle: Handle,
  shape: Shape,
  grid: GridSettings,
  zoom: number,
  options: { snapOff: boolean },
): SnapResult {
  const layer = layers[index];
  if (!layer || options.snapOff) return { layers, guides: { vertical: [], horizontal: [] } };
  const targets = targetsOf(layers, [index], shape, grid);
  const threshold = thresholdOf(zoom);
  let { x, y, width, height } = layer;
  const vertical: number[] = [];
  const horizontal: number[] = [];
  if (handle.includes('e')) {
    const snap = bestSnap([x + width], targets.xs, threshold);
    if (snap) {
      width += snap.delta;
      vertical.push(snap.at);
    }
  }
  if (handle.includes('w')) {
    const snap = bestSnap([x], targets.xs, threshold);
    if (snap) {
      x += snap.delta;
      width -= snap.delta;
      vertical.push(snap.at);
    }
  }
  if (handle.includes('s')) {
    const snap = bestSnap([y + height], targets.ys, threshold);
    if (snap) {
      height += snap.delta;
      horizontal.push(snap.at);
    }
  }
  if (handle.includes('n')) {
    const snap = bestSnap([y], targets.ys, threshold);
    if (snap) {
      y += snap.delta;
      height -= snap.delta;
      horizontal.push(snap.at);
    }
  }
  if (width < 8) {
    if (handle.includes('w')) x -= 8 - width;
    width = 8;
  }
  if (height < 8) {
    if (handle.includes('n')) y -= 8 - height;
    height = 8;
  }
  return {
    layers: layers.map((item, itemIndex) => (itemIndex === index ? { ...item, x, y, width, height } : item)),
    guides: { vertical, horizontal },
  };
}
