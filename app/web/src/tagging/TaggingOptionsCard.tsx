import { useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { FormField } from '../shared/components/ui/FormField';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import type { TaggingApi, TaggingOptions } from './lib/api';

export interface TaggingOptionsCardProps {
  api: Pick<TaggingApi, 'options' | 'changeOptions'>;
}

function OptionsForm({ saved, api }: { saved: TaggingOptions; api: TaggingOptionsCardProps['api'] }) {
  const change = useAction();
  const [current, setCurrent] = useState(saved);
  const [maxTags, setMaxTags] = useState(String(saved.maxTags));
  const [imageMaxEdge, setImageMaxEdge] = useState(String(saved.imageMaxEdge));
  const [justSaved, setJustSaved] = useState(false);
  const edited = maxTags !== String(current.maxTags) || imageMaxEdge !== String(current.imageMaxEdge);
  const valid = Number.isInteger(Number(maxTags)) && maxTags.trim() !== '' && Number.isInteger(Number(imageMaxEdge)) && imageMaxEdge.trim() !== '';

  const save = async () => {
    setJustSaved(false);
    let result: TaggingOptions | null = null;
    const ok = await change.run(async () => { result = await api.changeOptions({ maxTags: Number(maxTags), imageMaxEdge: Number(imageMaxEdge) }); });
    if (ok && result) {
      const done: TaggingOptions = result;
      setCurrent(done);
      setMaxTags(String(done.maxTags));
      setImageMaxEdge(String(done.imageMaxEdge));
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
      {change.error ? <p role="alert" className="text-small text-bad">{change.error}</p> : null}
      {justSaved ? <p role="status" className="text-small text-text-3">Options saved.</p> : null}
    </div>
  );
}

export function TaggingOptionsCard({ api }: TaggingOptionsCardProps) {
  const options = useLoad(() => api.options(), [api]);
  return (
    <SectionCard title="Tagging options" description="How files are tagged. The model is the one chosen in Settings, and the OpenRouter key is kept there too.">
      {options.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
      {options.state.status === 'error' ? <p role="alert" className="text-small text-bad">Could not read the options</p> : null}
      {options.state.status === 'ready' ? <OptionsForm saved={options.state.data} api={api} /> : null}
    </SectionCard>
  );
}
