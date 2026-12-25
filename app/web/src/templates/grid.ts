import { SHAPE_SIZE, type Shape } from '../shared/drawing/draw';

export type GridMeasure = 'size' | 'count';

/** Editor-only grid. Saved with the template; never drawn in a render. */
export interface GridSettings {
  visible: boolean;
  snap: boolean;
  columnsBy: GridMeasure;
  columns: number;
  rowsBy: GridMeasure;
  rows: number;
  margin: number;
  offsetX: number;
  offsetY: number;
  colour: string;
  opacity: number;
}

export const DEFAULT_GRID: GridSettings = {
  visible: false,
  snap: false,
  columnsBy: 'count',
  columns: 12,
  rowsBy: 'count',
  rows: 12,
  margin: 0,
  offsetX: 0,
  offsetY: 0,
  colour: '#3b82f6',
  opacity: 0.35,
};

export function gridOf(value: Partial<GridSettings> | null | undefined): GridSettings {
  return { ...DEFAULT_GRID, ...(value ?? {}) };
}

function stepOf(span: number, by: GridMeasure, value: number): number {
  if (by === 'count') return span / Math.max(1, value);
  return Math.max(1, value);
}

function linesAlong(start: number, end: number, step: number, offset: number): number[] {
  const lines: number[] = [];
  if (step <= 0) return lines;
  const origin = start + offset;
  let first = origin;
  while (first - step >= start - 0.001) first -= step;
  while (first < start - 0.001) first += step;
  for (let at = first; at <= end + 0.001; at += step) lines.push(at);
  if (lines.length === 0 || Math.abs(lines[0] - start) > 0.001) lines.unshift(start);
  if (Math.abs(lines[lines.length - 1] - end) > 0.001) lines.push(end);
  return lines;
}

/** Vertical and horizontal grid lines in design pixels, including the content edges. */
export function gridLines(shape: Shape, grid: GridSettings): { vertical: number[]; horizontal: number[] } {
  const design = SHAPE_SIZE[shape];
  const left = grid.margin;
  const top = grid.margin;
  const right = design.width - grid.margin;
  const bottom = design.height - grid.margin;
  const width = Math.max(0, right - left);
  const height = Math.max(0, bottom - top);
  return {
    vertical: linesAlong(left, right, stepOf(width, grid.columnsBy, grid.columns), grid.offsetX),
    horizontal: linesAlong(top, bottom, stepOf(height, grid.rowsBy, grid.rows), grid.offsetY),
  };
}
