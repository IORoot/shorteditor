import { useEffect, useRef, useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { FormField } from '../shared/components/ui/FormField';
import { SelectField } from '../shared/components/ui/SelectField';
import { drawTemplate, SHAPE_SIZE, type Shape, type TextLayer } from '../shared/drawing/draw';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import type { TemplateDetail, TemplatesApi } from './lib/api';

const SHAPES: { value: Shape; label: string }[] = [
  { value: '9:16', label: '9:16' },
  { value: '4:5', label: '4:5' },
  { value: '1:1', label: '1:1' },
  { value: '16:9', label: '16:9' },
];

const BLANK_LAYER: TextLayer = { kind: 'text', text: 'Text', x: 80, y: 80, width: 400, height: 120, color: '#ffffff', fontSize: 64 };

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

function EditorForm({ api, initial, onClose }: { api: TemplatesApi; initial: TemplateDetail; onClose: () => void }) {
  const [name, setName] = useState(initial.name);
  const [shape] = useState(initial.shape);
  const [layers, setLayers] = useState<TextLayer[]>(initial.layers);
  const action = useAction();
  const preview = useRef<HTMLDivElement>(null);
  const layer = layers[0];
  const design = SHAPE_SIZE[shape];

  useEffect(() => {
    if (preview.current) drawTemplate(preview.current, { shape, layers }, { width: design.width / 6, height: design.height / 6 });
  }, [shape, layers, design.height, design.width]);

  const update = (patch: Partial<TextLayer>) => {
    if (!layer) return;
    setLayers([{ ...layer, ...patch }]);
  };

  const save = async () => {
    await action.run(() => api.save(initial.id, { name, shape, layers }));
  };

  return (
    <section className="flex flex-col gap-4">
      <header className="flex items-center justify-between">
        <h1 className="text-h2 font-semibold">Edit template</h1>
        <div className="flex gap-2">
          <Button onClick={onClose}>Back</Button>
          <Button variant="primary" onClick={() => void save()}>Save</Button>
        </div>
      </header>
      {action.error ? <p role="alert">{action.error}</p> : null}
      <FormField label="Name" value={name} onChange={(event) => setName(event.target.value)} />
      <div className="flex gap-6">
        <div ref={preview} className="shrink-0 bg-[repeating-conic-gradient(#ddd_0_25%,#fff_0_50%)] bg-[length:16px_16px]" />
        <div className="flex min-w-64 flex-col gap-3">
          {layer ? null : <Button onClick={() => setLayers([BLANK_LAYER])}>Add text</Button>}
          {layer ? (
            <>
              <FormField label="Text" value={layer.text} onChange={(event) => update({ text: event.target.value })} />
              <FormField label="X" type="number" value={String(layer.x)} onChange={(event) => update({ x: Number(event.target.value) })} />
              <FormField label="Y" type="number" value={String(layer.y)} onChange={(event) => update({ y: Number(event.target.value) })} />
              <FormField label="Width" type="number" value={String(layer.width)} onChange={(event) => update({ width: Number(event.target.value) })} />
              <FormField label="Height" type="number" value={String(layer.height)} onChange={(event) => update({ height: Number(event.target.value) })} />
              <FormField label="Colour" value={layer.color} onChange={(event) => update({ color: event.target.value })} />
            </>
          ) : null}
        </div>
      </div>
    </section>
  );
}
