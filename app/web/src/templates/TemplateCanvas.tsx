import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { SHAPE_SIZE, drawTemplate, rotateOf, type Shape, type TextLayer } from '../shared/drawing/draw';
import { angleAt, designPoint, topLayerAt, type Handle, type Point } from './canvasMath';
import { gridLines, type GridSettings } from './grid';
import type { SnapGuides } from './snap';

export type CanvasBackground =
  | { kind: 'checkerboard' }
  | { kind: 'colour'; colour: string }
  | { kind: 'video'; src: string };

const HANDLES: { id: Handle; label: string; x: number; y: number }[] = [
  { id: 'nw', label: 'Resize north-west', x: 0, y: 0 },
  { id: 'n', label: 'Resize north', x: 0.5, y: 0 },
  { id: 'ne', label: 'Resize north-east', x: 1, y: 0 },
  { id: 'e', label: 'Resize east', x: 1, y: 0.5 },
  { id: 'se', label: 'Resize south-east', x: 1, y: 1 },
  { id: 's', label: 'Resize south', x: 0.5, y: 1 },
  { id: 'sw', label: 'Resize south-west', x: 0, y: 1 },
  { id: 'w', label: 'Resize west', x: 0, y: 0.5 },
];

export function TemplateCanvas({
  shape,
  layers,
  selected,
  zoom,
  pan,
  background,
  editing,
  grid,
  guides,
  onSelect,
  onMoveStart,
  onMove,
  onMoveEnd,
  onResizeStart,
  onResize,
  onResizeEnd,
  onRotateStart,
  onRotate,
  onRotateEnd,
  onPan,
  onBeginEdit,
  onEditText,
  onEndEdit,
}: {
  shape: Shape;
  layers: TextLayer[];
  selected: number[];
  zoom: number;
  pan: Point;
  background: CanvasBackground;
  editing: number | null;
  grid: GridSettings;
  guides: SnapGuides;
  onSelect: (index: number | null, additive: boolean) => void;
  onMoveStart: () => void;
  onMove: (dx: number, dy: number, options: { snapOff: boolean }) => void;
  onMoveEnd: () => void;
  onResizeStart: () => void;
  onResize: (handle: Handle, dx: number, dy: number, options: { snapOff: boolean }) => void;
  onResizeEnd: () => void;
  onRotateStart: () => void;
  onRotate: (degrees: number) => void;
  onRotateEnd: () => void;
  onPan: (dx: number, dy: number) => void;
  onBeginEdit: (index: number) => void;
  onEditText: (text: string) => void;
  onEndEdit: () => void;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const design = SHAPE_SIZE[shape];
  const gesture = useRef<null | {
    kind: 'move' | 'resize' | 'rotate' | 'pan' | 'maybe-pan';
    start: Point;
    client: Point;
    handle?: Handle;
    startAngle?: number;
    startRotate?: number;
    moved: boolean;
  }>(null);
  const [, setTick] = useState(0);

  useEffect(() => {
    if (!frame.current) return;
    drawTemplate(frame.current, { shape, layers }, { width: design.width, height: design.height }, { clip: false, labels: true });
    for (const index of selected) {
      const node = frame.current.querySelector(`[data-layer-index="${index}"]`) as HTMLElement | null;
      if (node) node.style.outline = '2px solid #3b82f6';
    }
    setTick((value) => value + 1);
  }, [shape, layers, selected, design.width, design.height]);

  const pointOf = (clientX: number, clientY: number): Point => {
    const box = frame.current?.getBoundingClientRect();
    if (!box) return { x: 0, y: 0 };
    return designPoint(box, shape, clientX, clientY);
  };

  useEffect(() => {
    const move = (event: PointerEvent) => {
      const current = gesture.current;
      if (!current) return;
      if (current.kind === 'pan' || current.kind === 'maybe-pan') {
        const dx = event.clientX - current.client.x;
        const dy = event.clientY - current.client.y;
        if (current.kind === 'maybe-pan' && Math.hypot(dx, dy) < 3) return;
        current.kind = 'pan';
        current.moved = true;
        onPan(dx, dy);
        current.client = { x: event.clientX, y: event.clientY };
        return;
      }
      const point = pointOf(event.clientX, event.clientY);
      const dx = point.x - current.start.x;
      const dy = point.y - current.start.y;
      if (!current.moved && Math.hypot(dx, dy) < 0.5) return;
      if (!current.moved) {
        current.moved = true;
        if (current.kind === 'move') onMoveStart();
        if (current.kind === 'resize') onResizeStart();
        if (current.kind === 'rotate') onRotateStart();
      }
      const snapOff = event.metaKey || event.ctrlKey;
      if (current.kind === 'move') onMove(dx, dy, { snapOff });
      if (current.kind === 'resize' && current.handle) onResize(current.handle, dx, dy, { snapOff });
      if (current.kind === 'rotate' && current.startAngle !== undefined && current.startRotate !== undefined) {
        const layer = layers[selected[0]];
        if (!layer) return;
        onRotate(current.startRotate + (angleAt(layer, point) - current.startAngle));
      }
    };
    const up = () => {
      const current = gesture.current;
      if (!current) return;
      if (current.moved && current.kind === 'move') onMoveEnd();
      if (current.moved && current.kind === 'resize') onResizeEnd();
      if (current.moved && current.kind === 'rotate') onRotateEnd();
      gesture.current = null;
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    return () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
    };
  }, [layers, selected, onMove, onMoveStart, onMoveEnd, onResize, onResizeStart, onResizeEnd, onRotate, onRotateStart, onRotateEnd, onPan, shape]);

  const onFramePointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    const point = pointOf(event.clientX, event.clientY);
    const index = topLayerAt(layers, point);
    if (index === null) {
      onSelect(null, false);
      gesture.current = { kind: 'maybe-pan', start: point, client: { x: event.clientX, y: event.clientY }, moved: false };
      return;
    }
    if (event.shiftKey) onSelect(index, true);
    else if (!selected.includes(index)) onSelect(index, false);
    gesture.current = { kind: 'move', start: point, client: { x: event.clientX, y: event.clientY }, moved: false };
  };

  const onViewportPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    if (event.target !== event.currentTarget) return;
    gesture.current = { kind: 'maybe-pan', start: { x: 0, y: 0 }, client: { x: event.clientX, y: event.clientY }, moved: false };
  };

  const primary = selected.length === 1 ? layers[selected[0]] : null;

  return (
    <div
      data-testid="canvas-viewport"
      className="relative h-[520px] w-[420px] overflow-hidden rounded-[14px] bg-fill-2"
      onPointerDown={onViewportPointerDown}
    >
      <div
        data-testid="canvas-stage"
        className="absolute left-8 top-8"
        style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`, transformOrigin: 'top left' }}
      >
        <div
          data-testid="canvas-background"
          data-background={background.kind}
          className="absolute inset-0"
          style={backgroundStyle(background)}
        >
          {background.kind === 'video' ? (
            <video src={background.src} muted loop playsInline autoPlay className="h-full w-full object-cover" />
          ) : null}
        </div>
        <div
          ref={frame}
          data-testid="canvas-frame"
          className="relative"
          style={{ width: design.width, height: design.height, overflow: 'visible' }}
          onPointerDown={onFramePointerDown}
          onClick={(event) => {
            const target = event.target as HTMLElement;
            const index = target.dataset.layerIndex;
            if (index === undefined) {
              if (event.target === event.currentTarget) onSelect(null, false);
              return;
            }
            onSelect(Number(index), event.shiftKey);
          }}
          onDoubleClick={(event) => {
            const target = event.target as HTMLElement;
            const labelled = target.dataset.layerIndex;
            if (labelled !== undefined) {
              onBeginEdit(Number(labelled));
              return;
            }
            const point = pointOf(event.clientX, event.clientY);
            const index = topLayerAt(layers, point);
            if (index !== null) onBeginEdit(index);
          }}
        />
        {primary ? (
          <div
            className="pointer-events-none absolute"
            style={{
              left: primary.x,
              top: primary.y,
              width: primary.width,
              height: primary.height,
              transform: `rotate(${rotateOf(primary)}deg)`,
              transformOrigin: 'center center',
            }}
          >
            {HANDLES.map((handle) => (
              <button
                key={handle.id}
                type="button"
                aria-label={handle.label}
                className="pointer-events-auto absolute h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-sm border border-white bg-primary"
                style={{ left: `${handle.x * 100}%`, top: `${handle.y * 100}%` }}
                onPointerDown={(event) => {
                  event.stopPropagation();
                  const point = pointOf(event.clientX, event.clientY);
                  gesture.current = { kind: 'resize', start: point, client: { x: event.clientX, y: event.clientY }, handle: handle.id, moved: false };
                }}
              />
            ))}
            <button
              type="button"
                aria-label="Rotate layer"
              className="pointer-events-auto absolute left-1/2 top-0 h-3 w-3 -translate-x-1/2 -translate-y-6 rounded-full border border-white bg-primary"
              onPointerDown={(event) => {
                event.stopPropagation();
                const point = pointOf(event.clientX, event.clientY);
                gesture.current = {
                  kind: 'rotate',
                  start: point,
                  client: { x: event.clientX, y: event.clientY },
                  startAngle: angleAt(primary, point),
                  startRotate: rotateOf(primary),
                  moved: false,
                };
              }}
            />
          </div>
        ) : null}
        {grid.visible ? <CanvasGrid shape={shape} grid={grid} /> : null}
        {guides.vertical.length || guides.horizontal.length ? <SnapGuideLines shape={shape} guides={guides} /> : null}
        {editing !== null && layers[editing] ? (
          <textarea
            aria-label="Edit text"
            className="absolute z-10 resize-none bg-transparent p-0 outline outline-2 outline-primary"
            style={{
              left: layers[editing].x,
              top: layers[editing].y,
              width: layers[editing].width,
              height: layers[editing].height,
              color: layers[editing].color,
              font: `700 ${layers[editing].fontSize}px sans-serif`,
              transform: `rotate(${rotateOf(layers[editing])}deg)`,
            }}
            value={layers[editing].text}
            autoFocus
            onChange={(event) => onEditText(event.target.value)}
            onBlur={onEndEdit}
          />
        ) : null}
      </div>
    </div>
  );
}

function SnapGuideLines({ shape, guides }: { shape: Shape; guides: SnapGuides }) {
  const design = SHAPE_SIZE[shape];
  return (
    <svg
      data-testid="snap-guide"
      className="pointer-events-none absolute left-0 top-0"
      width={design.width}
      height={design.height}
      aria-hidden="true"
    >
      {guides.vertical.map((x) => (
        <line key={`gv-${x}`} x1={x} y1={0} x2={x} y2={design.height} stroke="#f43f5e" strokeWidth={1} />
      ))}
      {guides.horizontal.map((y) => (
        <line key={`gh-${y}`} x1={0} y1={y} x2={design.width} y2={y} stroke="#f43f5e" strokeWidth={1} />
      ))}
    </svg>
  );
}

function CanvasGrid({ shape, grid }: { shape: Shape; grid: GridSettings }) {
  const design = SHAPE_SIZE[shape];
  const lines = gridLines(shape, grid);
  return (
    <svg
      data-testid="canvas-grid"
      className="pointer-events-none absolute left-0 top-0"
      width={design.width}
      height={design.height}
      aria-hidden="true"
    >
      {lines.vertical.map((x) => (
        <line key={`v-${x}`} x1={x} y1={0} x2={x} y2={design.height} stroke={grid.colour} strokeOpacity={grid.opacity} strokeWidth={1} />
      ))}
      {lines.horizontal.map((y) => (
        <line key={`h-${y}`} x1={0} y1={y} x2={design.width} y2={y} stroke={grid.colour} strokeOpacity={grid.opacity} strokeWidth={1} />
      ))}
    </svg>
  );
}

function backgroundStyle(background: CanvasBackground): { background?: string; backgroundColor?: string } {
  if (background.kind === 'colour') return { backgroundColor: background.colour };
  if (background.kind === 'checkerboard') {
    return { background: 'repeating-conic-gradient(#ddd 0 25%, #fff 0 50%) 0 0 / 16px 16px' };
  }
  return { backgroundColor: '#000' };
}
