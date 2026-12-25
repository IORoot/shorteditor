import { useEffect, useRef, useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { Checkbox } from '../shared/components/ui/Checkbox';
import { FormField } from '../shared/components/ui/FormField';
import { SelectField } from '../shared/components/ui/SelectField';
import { SHAPE_SIZE, rotateOf, type Shape, type TextLayer } from '../shared/drawing/draw';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import { TemplateCanvas, type CanvasBackground } from './TemplateCanvas';
import { alignSelected, cloneLayers, distributeSelected, moveSelected, nudgeSelected, pasteLayers, resizeLayer, withRotate, type Handle } from './canvasMath';
import { beginGroup, canRedo, canUndo, endBurst, endGroup, jumpHistory, openHistory, recordChange, redoHistory, undoHistory, updateGroup, type EditorHistory } from './history';
import { gridOf, type GridMeasure, type GridSettings } from './grid';
import { snapMove, snapResize, type SnapGuides } from './snap';
import type { FinishedVideo, TemplateDetail, TemplatesApi } from './lib/api';

interface EditorSnapshot {
  name: string;
  shape: Shape;
  layers: TextLayer[];
  grid: GridSettings;
}

const GRID_MEASURES: { value: GridMeasure; label: string }[] = [
  { value: 'count', label: 'Count' },
  { value: 'size', label: 'Size' },
];

const SHAPES: { value: Shape; label: string }[] = [
  { value: '9:16', label: '9:16' },
  { value: '4:5', label: '4:5' },
  { value: '1:1', label: '1:1' },
  { value: '16:9', label: '16:9' },
];

const BLANK_LAYER: TextLayer = { kind: 'text', text: 'Text', x: 80, y: 80, width: 400, height: 120, color: '#ffffff', fontSize: 64, rotate: 0 };

export function TemplatesPage({ api }: { api: TemplatesApi }) {
  const [openId, setOpenId] = useState<number | null>(null);
  if (openId !== null) return <TemplateEditor api={api} id={openId} onClose={() => setOpenId(null)} />;
  return <TemplateList api={api} onOpen={setOpenId} />;
}

function TemplateList({ api, onOpen }: { api: TemplatesApi; onOpen: (id: number) => void }) {
  const { state, reload } = useLoad(() => api.list(), []);
  const action = useAction();
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState('Untitled template');
  const [shape, setShape] = useState<Shape>('9:16');

  const create = async () => {
    if (await action.run(() => api.create({ name, shape }))) {
      setCreating(false);
      reload();
    }
  };

  return (
    <section className="flex flex-col gap-4">
      <header className="flex items-center justify-between">
        <h1 className="text-h2 font-semibold">Templates</h1>
        <Button variant="primary" onClick={() => setCreating(true)}>New template</Button>
      </header>
      {creating ? (
        <div className="flex flex-col gap-3 rounded-[14px] bg-surface p-5">
          <FormField label="Name" value={name} onChange={(event) => setName(event.target.value)} />
          <label className="flex flex-col gap-1.5">
            <span className="font-sans text-caption font-semibold text-text-2">Shape</span>
            <SelectField label="Shape" value={shape} options={SHAPES} onChange={setShape} />
          </label>
          <div className="flex gap-2">
            <Button variant="primary" onClick={() => void create()}>Create</Button>
            <Button onClick={() => setCreating(false)}>Cancel</Button>
          </div>
          {action.error ? <p role="alert">{action.error}</p> : null}
        </div>
      ) : null}
      {state.status === 'loading' ? <p>Loading templates…</p> : null}
      {state.status === 'error' ? <p role="alert">{state.message}</p> : null}
      {state.status === 'ready' && state.data.length === 0 ? <p>No templates yet.</p> : null}
      {state.status === 'ready' ? (
        <ul className="flex flex-col gap-2">
          {state.data.map((item) => (
            <li key={item.id}>
              <button type="button" className="w-full rounded-[14px] bg-surface px-4 py-3 text-left font-medium" onClick={() => onOpen(item.id)}>
                {item.name}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

function TemplateEditor({ api, id, onClose }: { api: TemplatesApi; id: number; onClose: () => void }) {
  const { state } = useLoad(() => api.get(id), [id]);
  if (state.status === 'loading') return <p>Loading template…</p>;
  if (state.status === 'error') return <p role="alert">{state.message}</p>;
  return <EditorForm api={api} initial={state.data} onClose={onClose} />;
}

function snapshotOf(detail: TemplateDetail): EditorSnapshot {
  return { name: detail.name, shape: detail.shape, layers: detail.layers.map(withRotate), grid: gridOf(detail.grid) };
}

function typingInField(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable);
}

function EditorForm({ api, initial, onClose }: { api: TemplatesApi; initial: TemplateDetail; onClose: () => void }) {
  const [history, setHistory] = useState<EditorHistory<EditorSnapshot>>(() => openHistory(snapshotOf(initial)));
  const { name, shape, layers, grid } = history.present;
  const action = useAction();
  const [selected, setSelected] = useState<number[]>(() => (initial.layers.length ? [0] : []));
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [background, setBackground] = useState<CanvasBackground>({ kind: 'checkerboard' });
  const [backgroundColour, setBackgroundColour] = useState('#112233');
  const [videos, setVideos] = useState<FinishedVideo[]>([]);
  const [editing, setEditing] = useState<number | null>(null);
  const [guides, setGuides] = useState<SnapGuides>({ vertical: [], horizontal: [] });
  const clipboard = useRef<TextLayer[]>([]);
  const dragOrigin = useRef<TextLayer[] | null>(null);
  const historyRef = useRef(history);
  historyRef.current = history;
  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const layer = selected.length === 1 ? layers[selected[0]] : undefined;

  useEffect(() => {
    void api.finishedVideos().then(setVideos).catch(() => setVideos([]));
  }, [api]);

  useEffect(() => {
    setSelected((current) => current.filter((index) => index < history.present.layers.length));
  }, [history.present.layers.length]);

  const restoreHistory = (next: EditorHistory<EditorSnapshot> | ((current: EditorHistory<EditorSnapshot>) => EditorHistory<EditorSnapshot>)) => {
    setHistory((current) => {
      const restored = typeof next === 'function' ? next(current) : next;
      setSelected(restored.present.layers.length ? [0] : []);
      return restored;
    });
  };

  const apply = (change: string, next: EditorSnapshot, burst: string | null = null) => {
    setHistory((current) => recordChange(current, change, next, burst));
  };

  const endTyping = () => setHistory(endBurst);

  const replaceLayers = (change: string, nextLayers: TextLayer[], burst: string | null = null) => {
    apply(change, { name, shape, layers: nextLayers, grid }, burst);
  };

  const replaceGrid = (change: string, next: GridSettings, burst: string | null = null) => {
    apply(change, { name, shape, layers, grid: next }, burst);
  };

  const startGroup = (change: string) => {
    dragOrigin.current = cloneLayers(historyRef.current.present.layers);
    setHistory((current) => beginGroup(current, change, current.present));
  };

  const patchGroup = (nextLayers: TextLayer[]) => {
    setHistory((current) => updateGroup(current, { ...current.present, layers: nextLayers }));
  };

  const finishGroup = () => {
    dragOrigin.current = null;
    setGuides({ vertical: [], horizontal: [] });
    setHistory(endGroup);
  };

  const select = (index: number | null, additive: boolean) => {
    setEditing(null);
    if (index === null) {
      setSelected([]);
      return;
    }
    setSelected((current) => {
      if (!additive) return [index];
      return current.includes(index) ? current.filter((item) => item !== index) : [...current, index];
    });
  };

  const copy = () => {
    clipboard.current = selected.map((index) => layers[index]).filter(Boolean).map((item) => ({ ...item }));
  };

  const paste = () => {
    if (clipboard.current.length === 0) return;
    const next = pasteLayers(layers, clipboard.current);
    apply(clipboard.current.length > 1 ? 'Paste layers' : 'Paste layer', { name, shape, layers: next, grid });
    setSelected(clipboard.current.map((_, offset) => layers.length + offset));
  };

  const duplicate = () => {
    if (selected.length === 0) return;
    const copied = selected.map((index) => layers[index]).filter(Boolean);
    const next = pasteLayers(layers, copied);
    apply(copied.length > 1 ? 'Duplicate layers' : 'Duplicate layer', { name, shape, layers: next, grid });
    setSelected(copied.map((_, offset) => layers.length + offset));
  };

  const remove = () => {
    if (selected.length === 0) return;
    const next = layers.filter((_, index) => !selected.includes(index));
    apply(selected.length > 1 ? 'Delete layers' : 'Delete layer', { name, shape, layers: next, grid });
    setSelected([]);
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'z') {
        event.preventDefault();
        restoreHistory((current) => (event.shiftKey ? redoHistory(current) : undoHistory(current)));
        return;
      }
      if (typingInField(event.target)) return;
      const selectedNow = selectedRef.current;
      const present = historyRef.current.present;
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'c') {
        event.preventDefault();
        clipboard.current = selectedNow.map((index) => present.layers[index]).filter(Boolean).map((item) => ({ ...item }));
        return;
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'v') {
        event.preventDefault();
        if (clipboard.current.length === 0) return;
        const next = pasteLayers(present.layers, clipboard.current);
        setHistory((current) => recordChange(current, clipboard.current.length > 1 ? 'Paste layers' : 'Paste layer', { ...current.present, layers: next }));
        setSelected(clipboard.current.map((_, offset) => present.layers.length + offset));
        return;
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'd') {
        event.preventDefault();
        if (selectedNow.length === 0) return;
        const copied = selectedNow.map((index) => present.layers[index]).filter(Boolean);
        const next = pasteLayers(present.layers, copied);
        setHistory((current) => recordChange(current, copied.length > 1 ? 'Duplicate layers' : 'Duplicate layer', { ...current.present, layers: next }));
        setSelected(copied.map((_, offset) => present.layers.length + offset));
        return;
      }
      if (event.key === 'Backspace' || event.key === 'Delete') {
        if (selectedNow.length === 0) return;
        event.preventDefault();
        const next = present.layers.filter((_, index) => !selectedNow.includes(index));
        setHistory((current) => recordChange(current, selectedNow.length > 1 ? 'Delete layers' : 'Delete layer', { ...current.present, layers: next }));
        setSelected([]);
        return;
      }
      const step = event.shiftKey ? 10 : 1;
      const delta = event.key === 'ArrowLeft' ? { x: -step, y: 0 }
        : event.key === 'ArrowRight' ? { x: step, y: 0 }
        : event.key === 'ArrowUp' ? { x: 0, y: -step }
        : event.key === 'ArrowDown' ? { x: 0, y: step }
        : null;
      if (!delta || selectedNow.length === 0) return;
      event.preventDefault();
      setHistory((current) => recordChange(current, selectedNow.length > 1 ? 'Nudge layers' : 'Nudge layer', {
        ...current.present,
        layers: nudgeSelected(current.present.layers, selectedNow, delta.x, delta.y),
      }));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const update = (change: string, burst: string, patch: Partial<TextLayer>) => {
    if (selected.length !== 1) return;
    const index = selected[0];
    replaceLayers(change, layers.map((item, itemIndex) => (itemIndex === index ? { ...item, ...patch } : item)), burst);
  };

  const save = async () => {
    await action.run(() => api.save(initial.id, { name, shape, layers, grid }));
  };

  const fit = () => {
    const design = SHAPE_SIZE[shape];
    setZoom(Math.min(360 / design.width, 460 / design.height));
    setPan({ x: 0, y: 0 });
  };

  return (
    <section className="flex flex-col gap-4">
      <header className="flex items-center justify-between">
        <h1 className="text-h2 font-semibold">Edit template</h1>
        <div className="flex gap-2">
          <Button onClick={() => restoreHistory(undoHistory)} disabled={!canUndo(history)}>Undo</Button>
          <Button onClick={() => restoreHistory(redoHistory)} disabled={!canRedo(history)}>Redo</Button>
          <Button onClick={onClose}>Back</Button>
          <Button variant="primary" onClick={() => void save()}>Save</Button>
        </div>
      </header>
      {action.error ? <p role="alert">{action.error}</p> : null}
      <div className="flex flex-wrap gap-3">
        <FormField
          label="Name"
          value={name}
          onChange={(event) => apply('Change name', { name: event.target.value, shape, layers, grid }, 'name')}
          onBlur={endTyping}
        />
        <label className="flex flex-col gap-1.5">
          <span className="font-sans text-caption font-semibold text-text-2">Shape</span>
          <SelectField label="Shape" value={shape} options={SHAPES} onChange={(next) => apply('Change shape', { name, shape: next, layers, grid })} />
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => {
          const next = [...layers, { ...BLANK_LAYER, x: 80 + layers.length * 20, y: 80 + layers.length * 20 }];
          apply('Add text', { name, shape, layers: next, grid });
          setSelected([next.length - 1]);
        }}>Add text</Button>
        <Button onClick={copy}>Copy</Button>
        <Button onClick={paste}>Paste</Button>
        <Button onClick={duplicate}>Duplicate</Button>
        <Button onClick={remove}>Delete</Button>
        <Button onClick={() => setZoom((value) => Math.round(value * 1.25 * 100) / 100)}>Zoom in</Button>
        <Button onClick={() => setZoom((value) => Math.round((value / 1.25) * 100) / 100)}>Zoom out</Button>
        <Button onClick={fit}>Fit</Button>
        <Button onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }); }}>100%</Button>
        <span aria-label="Zoom">{Math.round(zoom * 100)}%</span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => replaceLayers('Align layer', alignSelected(layers, selected, 'left', shape, true))}>Align left to frame</Button>
        <Button onClick={() => replaceLayers('Align layer', alignSelected(layers, selected, 'right', shape, true))}>Align right to frame</Button>
        <Button onClick={() => replaceLayers('Align layer', alignSelected(layers, selected, 'top', shape, true))}>Align top to frame</Button>
        <Button onClick={() => replaceLayers('Align layer', alignSelected(layers, selected, 'bottom', shape, true))}>Align bottom to frame</Button>
        <Button onClick={() => replaceLayers(selected.length > 1 ? 'Align layers' : 'Align layer', alignSelected(layers, selected, 'left', shape, false))}>Align left</Button>
        <Button onClick={() => replaceLayers(selected.length > 1 ? 'Align layers' : 'Align layer', alignSelected(layers, selected, 'right', shape, false))}>Align right</Button>
        <Button onClick={() => replaceLayers(selected.length > 1 ? 'Align layers' : 'Align layer', alignSelected(layers, selected, 'top', shape, false))}>Align top</Button>
        <Button onClick={() => replaceLayers(selected.length > 1 ? 'Align layers' : 'Align layer', alignSelected(layers, selected, 'bottom', shape, false))}>Align bottom</Button>
        <Button onClick={() => replaceLayers('Distribute layers', distributeSelected(layers, selected, 'horizontal'))}>Distribute horizontally</Button>
        <Button onClick={() => replaceLayers('Distribute layers', distributeSelected(layers, selected, 'vertical'))}>Distribute vertically</Button>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <Checkbox label="Show grid" checked={grid.visible} onChange={(visible) => replaceGrid(visible ? 'Show grid' : 'Hide grid', { ...grid, visible })} />
        <Checkbox label="Snap to grid" checked={grid.snap} onChange={(snap) => replaceGrid(snap ? 'Snap to grid' : 'Stop snapping to grid', { ...grid, snap })} />
        <label className="flex flex-col gap-1.5">
          <span className="font-sans text-caption font-semibold text-text-2">Columns by</span>
          <SelectField label="Columns by" value={grid.columnsBy} options={GRID_MEASURES} onChange={(columnsBy) => replaceGrid('Change grid', { ...grid, columnsBy })} />
        </label>
        <FormField label="Columns" type="number" value={String(grid.columns)} onChange={(event) => replaceGrid('Change grid', { ...grid, columns: Number(event.target.value) }, 'grid-columns')} onBlur={endTyping} />
        <label className="flex flex-col gap-1.5">
          <span className="font-sans text-caption font-semibold text-text-2">Rows by</span>
          <SelectField label="Rows by" value={grid.rowsBy} options={GRID_MEASURES} onChange={(rowsBy) => replaceGrid('Change grid', { ...grid, rowsBy })} />
        </label>
        <FormField label="Rows" type="number" value={String(grid.rows)} onChange={(event) => replaceGrid('Change grid', { ...grid, rows: Number(event.target.value) }, 'grid-rows')} onBlur={endTyping} />
        <FormField label="Margin" type="number" value={String(grid.margin)} onChange={(event) => replaceGrid('Change grid', { ...grid, margin: Number(event.target.value) }, 'grid-margin')} onBlur={endTyping} />
        <FormField label="Offset X" type="number" value={String(grid.offsetX)} onChange={(event) => replaceGrid('Change grid', { ...grid, offsetX: Number(event.target.value) }, 'grid-offset-x')} onBlur={endTyping} />
        <FormField label="Offset Y" type="number" value={String(grid.offsetY)} onChange={(event) => replaceGrid('Change grid', { ...grid, offsetY: Number(event.target.value) }, 'grid-offset-y')} onBlur={endTyping} />
        <FormField label="Grid colour" value={grid.colour} onChange={(event) => replaceGrid('Change grid', { ...grid, colour: event.target.value }, 'grid-colour')} onBlur={endTyping} />
        <FormField label="Grid opacity" type="number" value={String(grid.opacity)} onChange={(event) => replaceGrid('Change grid', { ...grid, opacity: Number(event.target.value) }, 'grid-opacity')} onBlur={endTyping} />
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <div role="radiogroup" aria-label="Background" className="flex rounded-xl bg-fill-2 p-[3px]">
          {(['checkerboard', 'colour', 'video'] as const).map((kind) => (
            <button
              key={kind}
              type="button"
              role="radio"
              aria-checked={background.kind === kind}
              className={`rounded-[9px] px-3 py-1.5 text-small ${background.kind === kind ? 'bg-surface font-semibold' : 'text-text-2'}`}
              onClick={() => {
                if (kind === 'checkerboard') setBackground({ kind: 'checkerboard' });
                if (kind === 'colour') setBackground({ kind: 'colour', colour: backgroundColour });
                if (kind === 'video') setBackground({ kind: 'video', src: videos[0]?.src ?? '' });
              }}
            >
              {kind === 'checkerboard' ? 'Checkerboard' : kind === 'colour' ? 'Colour' : 'Video'}
            </button>
          ))}
        </div>
        {background.kind === 'colour' ? (
          <FormField label="Background colour" value={backgroundColour} onChange={(event) => {
            setBackgroundColour(event.target.value);
            setBackground({ kind: 'colour', colour: event.target.value });
          }} />
        ) : null}
        {background.kind === 'video' ? (
          <div className="flex flex-wrap gap-2">
            {videos.map((video) => (
              <Button key={video.id} onClick={() => setBackground({ kind: 'video', src: video.src })}>{video.name}</Button>
            ))}
          </div>
        ) : null}
      </div>
      <div className="flex gap-6">
        <TemplateCanvas
          shape={shape}
          layers={layers}
          selected={selected}
          zoom={zoom}
          pan={pan}
          background={background}
          editing={editing}
          grid={grid}
          guides={guides}
          onSelect={select}
          onMoveStart={() => startGroup(selectedRef.current.length > 1 ? 'Move layers' : 'Move layer')}
          onMove={(dx, dy, options) => {
            const origin = dragOrigin.current ?? historyRef.current.present.layers;
            const moved = moveSelected(origin, selectedRef.current, dx, dy);
            const snapped = snapMove(moved, selectedRef.current, historyRef.current.present.shape, historyRef.current.present.grid, zoom, options);
            setGuides(snapped.guides);
            patchGroup(snapped.layers);
          }}
          onMoveEnd={finishGroup}
          onResizeStart={() => startGroup('Resize layer')}
          onResize={(handle: Handle, dx, dy, options) => {
            const origin = dragOrigin.current ?? historyRef.current.present.layers;
            const index = selectedRef.current[0];
            if (index === undefined) return;
            const resized = origin.map((item, itemIndex) => (itemIndex === index ? resizeLayer(item, handle, dx, dy) : item));
            const snapped = snapResize(resized, index, handle, historyRef.current.present.shape, historyRef.current.present.grid, zoom, options);
            setGuides(snapped.guides);
            patchGroup(snapped.layers);
          }}
          onResizeEnd={finishGroup}
          onRotateStart={() => startGroup('Rotate layer')}
          onRotate={(degrees) => {
            const origin = dragOrigin.current ?? historyRef.current.present.layers;
            const index = selectedRef.current[0];
            if (index === undefined) return;
            patchGroup(origin.map((item, itemIndex) => (itemIndex === index ? { ...item, rotate: degrees } : item)));
          }}
          onRotateEnd={finishGroup}
          onPan={(dx, dy) => setPan((current) => ({ x: current.x + dx, y: current.y + dy }))}
          onBeginEdit={(index) => {
            setSelected([index]);
            setEditing(index);
          }}
          onEditText={(text) => {
            if (editing === null) return;
            replaceLayers('Change text', layers.map((item, index) => (index === editing ? { ...item, text } : item)), 'inline-text');
          }}
          onEndEdit={() => {
            setEditing(null);
            endTyping();
          }}
        />
        <section className="flex min-w-40 flex-col gap-2">
          <h2 className="text-caption font-semibold text-text-2">History</h2>
          <ol aria-label="History" className="flex flex-col gap-1">
            {history.entries.map((entry, index) => (
              <li key={`${entry.name}-${index}`}>
                <button
                  type="button"
                  className={`w-full rounded-[10px] px-3 py-1.5 text-left text-small ${index === history.index ? 'bg-fill-2 font-semibold' : 'text-text-2'}`}
                  onClick={() => restoreHistory((current) => jumpHistory(current, index))}
                >
                  {entry.name}
                </button>
              </li>
            ))}
          </ol>
        </section>
        <div className="flex min-w-64 flex-col gap-3">
          {layer ? (
            <>
              <FormField label="Text" value={layer.text} onChange={(event) => update('Change text', 'text', { text: event.target.value })} onBlur={endTyping} />
              <FormField label="X" type="number" value={String(layer.x)} onChange={(event) => update('Change X', 'x', { x: Number(event.target.value) })} onBlur={endTyping} />
              <FormField label="Y" type="number" value={String(layer.y)} onChange={(event) => update('Change Y', 'y', { y: Number(event.target.value) })} onBlur={endTyping} />
              <FormField label="Width" type="number" value={String(layer.width)} onChange={(event) => update('Change width', 'width', { width: Number(event.target.value) })} onBlur={endTyping} />
              <FormField label="Height" type="number" value={String(layer.height)} onChange={(event) => update('Change height', 'height', { height: Number(event.target.value) })} onBlur={endTyping} />
              <FormField label="Rotate" type="number" value={String(rotateOf(layer))} onChange={(event) => update('Change rotate', 'rotate', { rotate: Number(event.target.value) })} onBlur={endTyping} />
              <FormField label="Colour" value={layer.color} onChange={(event) => update('Change colour', 'colour', { color: event.target.value })} onBlur={endTyping} />
            </>
          ) : selected.length > 1 ? <p>{selected.length} layers selected</p> : <p>Select a layer</p>}
        </div>
      </div>
    </section>
  );
}
