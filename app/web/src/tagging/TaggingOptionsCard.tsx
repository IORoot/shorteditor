import { useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { FormField } from '../shared/components/ui/FormField';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import type { TaggingApi, TaggingOptions } from './lib/api';

const MODEL_LIST_ID = 'tagging-model-suggestions';
const MAX_MODEL_LENGTH = 200;
// Whitespace, control, format (zero-width and the like) and separator characters: none belongs in a model id.
const INVISIBLE_OR_SPACE = /[\s\p{Cc}\p{Cf}\p{Zs}\p{Zl}\p{Zp}]/u;

export interface TaggingOptionsCardProps {
  api: Pick<TaggingApi, 'options' | 'changeOptions' | 'models'>;
}

function OptionsForm({ saved, api }: { saved: TaggingOptions; api: TaggingOptionsCardProps['api'] }) {
  const change = useAction();
  const [current, setCurrent] = useState(saved);
  const [maxTags, setMaxTags] = useState(String(saved.maxTags));
  const [imageMaxEdge, setImageMaxEdge] = useState(String(saved.imageMaxEdge));
  const [model, setModel] = useState(saved.model ?? '');
  const suggestions = useLoad(() => api.models(), [api]);
  const [justSaved, setJustSaved] = useState(false);
  const chosenModel = model.trim() === '' ? null : model.trim();
  const modelError = INVISIBLE_OR_SPACE.test(chosenModel ?? '') ? 'A model id has no spaces' : (chosenModel?.length ?? 0) > MAX_MODEL_LENGTH ? `A model id has at most ${MAX_MODEL_LENGTH} characters` : undefined;
  const modelSaved = chosenModel === current.model;
  const modelHelper = chosenModel === null
    ? `${modelSaved ? 'Using' : 'Will use'} the pipeline's model${modelSaved ? '' : ' once saved'}: ${current.defaultModel}`
    : modelSaved ? `Using ${chosenModel} for tagging. Type any OpenRouter model id, or pick a suggestion.` : `Will use ${chosenModel} once saved. Type any OpenRouter model id, or pick a suggestion.`;
  const edited = maxTags !== String(current.maxTags) || imageMaxEdge !== String(current.imageMaxEdge) || chosenModel !== current.model;
  const valid = modelError === undefined && Number.isInteger(Number(maxTags)) && maxTags.trim() !== '' && Number.isInteger(Number(imageMaxEdge)) && imageMaxEdge.trim() !== '';

  const save = async () => {
    setJustSaved(false);
    let result: TaggingOptions | null = null;
    const ok = await change.run(async () => { result = await api.changeOptions({ maxTags: Number(maxTags), imageMaxEdge: Number(imageMaxEdge), model: chosenModel }); });
    if (ok && result) {
      const done: TaggingOptions = result;
      setCurrent(done);
      setMaxTags(String(done.maxTags));
      setImageMaxEdge(String(done.imageMaxEdge));
      setModel(done.model ?? '');
      setJustSaved(true);
    }
  };
  const edit = (set: (value: string) => void) => (event: { target: { value: string } }) => { set(event.target.value); setJustSaved(false); change.clear(); };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-end gap-3">
        <FormField label="Tags per file" type="number" min={1} value={maxTags} onChange={edit(setMaxTags)} helper="The most tags kept on one file." className="flex-1" />
        <FormField label="Image longest edge (px)" type="number" min={256} value={imageMaxEdge} onChange={edit(setImageMaxEdge)} helper="Larger images are made smaller before they are sent." className="flex-1" />
        <Button variant="primary" disabled={change.busy || !edited || !valid} onClick={() => void save()}>Save options</Button>
      </div>
      <div className="flex items-end gap-3">
        <FormField
          label="Model"
          list={MODEL_LIST_ID}
          value={model}
          placeholder={current.defaultModel}
          onChange={edit(setModel)}
          error={modelError}
          helper={modelHelper}
          className="flex-1 font-mono"
        />
        <Button disabled={model === ''} onClick={() => { setModel(''); setJustSaved(false); change.clear(); }}>Use the pipeline's model</Button>
        <datalist id={MODEL_LIST_ID}>
          {suggestions.state.status === 'ready' ? suggestions.state.data.models.map((m) => <option key={m.id} value={m.id} label={m.name} />) : null}
        </datalist>
      </div>
      {suggestions.state.status === 'ready' && suggestions.state.data.note ? <p className="text-small text-text-3">{suggestions.state.data.note}</p> : null}
      {change.error ? <p role="alert" className="text-small text-bad">{change.error}</p> : null}
      {justSaved ? <p role="status" className="text-small text-text-3">Options saved.</p> : null}
    </div>
  );
}

export function TaggingOptionsCard({ api }: TaggingOptionsCardProps) {
  const options = useLoad(() => api.options(), [api]);
  return (
    <SectionCard title="Tagging options" description="How files are tagged. Choose the model here, or use the pipeline's model chosen in Settings. The OpenRouter key is kept in Settings.">
      {options.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
      {options.state.status === 'error' ? <p role="alert" className="text-small text-bad">Could not read the options</p> : null}
      {options.state.status === 'ready' ? <OptionsForm saved={options.state.data} api={api} /> : null}
    </SectionCard>
  );
}
