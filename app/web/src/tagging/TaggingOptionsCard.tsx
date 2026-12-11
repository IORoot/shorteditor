import { useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { FormField } from '../shared/components/ui/FormField';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import { Checkbox } from '../shared/components/ui/Checkbox';
import { SelectField } from '../shared/components/ui/SelectField';
import type { ProxyQuality, TaggingApi, TaggingOptions, TaggingOptionsChange, VideoFrameMode, VideoInput } from './lib/api';

const MODEL_LIST_ID = 'tagging-model-suggestions';
const MAX_MODEL_LENGTH = 200;

/** A threshold from 0 to 1 as the percentage typed in the field, without floating point noise. */
const percentText = (threshold: number) => String(Number((threshold * 100).toFixed(2)));
// Whitespace, control, format (zero-width and the like) and separator characters: none belongs in a model id.
const INVISIBLE_OR_SPACE = /[\s\p{Cc}\p{Cf}\p{Zs}\p{Zl}\p{Zp}]/u;

const FRAME_MODE_OPTIONS: { value: VideoFrameMode; label: string }[] = [
  { value: 'spread', label: 'Spread frames across the video' },
  { value: 'single', label: 'One frame' },
];
const VIDEO_INPUT_OPTIONS: { value: VideoInput; label: string }[] = [
  { value: 'frames', label: 'Sampled frames' },
  { value: 'proxy', label: 'Low-resolution proxy of the whole video' },
];
const PROXY_QUALITY_OPTIONS: { value: ProxyQuality; label: string }[] = [
  { value: 'low', label: 'Low (240 px tall, 4 frames a second)' },
  { value: 'medium', label: 'Medium (360 px tall, 6 frames a second)' },
  { value: 'high', label: 'High (480 px tall, 8 frames a second)' },
];
const FRAME_COUNT_RANGE = { min: 2, max: 16 };
const CONCURRENCY_RANGE = { min: 1, max: 8 };

const isWholeNumberIn = (text: string, min: number, max: number) => text.trim() !== '' && Number.isInteger(Number(text)) && Number(text) >= min && Number(text) <= max;

export interface TaggingOptionsCardProps {
  api: Pick<TaggingApi, 'options' | 'changeOptions' | 'models'>;
  /** Called after options were saved, which can make tagged files out of date. */
  onChanged?: () => void;
}

function OptionsForm({ saved, api, onChanged }: { saved: TaggingOptions; api: TaggingOptionsCardProps['api']; onChanged?: () => void }) {
  const change = useAction();
  const [current, setCurrent] = useState(saved);
  const [maxTags, setMaxTags] = useState(String(saved.maxTags));
  const [imageMaxEdge, setImageMaxEdge] = useState(String(saved.imageMaxEdge));
  const [threshold, setThreshold] = useState(percentText(saved.threshold));
  const [model, setModel] = useState(saved.model ?? '');
  const [frameMode, setFrameMode] = useState<VideoFrameMode>(saved.videoFrameMode);
  const [frameCount, setFrameCount] = useState(String(saved.videoFrameCount));
  const [framePosition, setFramePosition] = useState(String(saved.videoFramePosition));
  const [videoInput, setVideoInput] = useState<VideoInput>(saved.videoInput);
  const [proxyQuality, setProxyQuality] = useState<ProxyQuality>(saved.proxyQuality);
  const [concurrency, setConcurrency] = useState(String(saved.concurrency));
  const [autoResume, setAutoResume] = useState(saved.autoResume);
  const suggestions = useLoad(() => api.models(), [api]);
  const [justSaved, setJustSaved] = useState(false);
  const chosenModel = model.trim() === '' ? null : model.trim();
  const modelError = INVISIBLE_OR_SPACE.test(chosenModel ?? '') ? 'A model id has no spaces' : (chosenModel?.length ?? 0) > MAX_MODEL_LENGTH ? `A model id has at most ${MAX_MODEL_LENGTH} characters` : undefined;
  const modelSaved = chosenModel === current.model;
  const modelHelper = chosenModel === null
    ? `${modelSaved ? 'Using' : 'Will use'} the pipeline's model${modelSaved ? '' : ' once saved'}: ${current.defaultModel}`
    : modelSaved ? `Using ${chosenModel} for tagging. Type any OpenRouter model id, or pick a suggestion.` : `Will use ${chosenModel} once saved. Type any OpenRouter model id, or pick a suggestion.`;
  const edited = maxTags !== String(current.maxTags) || imageMaxEdge !== String(current.imageMaxEdge) || threshold !== percentText(current.threshold) || chosenModel !== current.model
    || videoInput !== current.videoInput || proxyQuality !== current.proxyQuality || frameMode !== current.videoFrameMode || frameCount !== String(current.videoFrameCount) || framePosition !== String(current.videoFramePosition)
    || concurrency !== String(current.concurrency) || autoResume !== current.autoResume;
  const concurrencyValid = isWholeNumberIn(concurrency, CONCURRENCY_RANGE.min, CONCURRENCY_RANGE.max);
  const thresholdValid = threshold.trim() !== '' && Number.isFinite(Number(threshold)) && Number(threshold) >= 0 && Number(threshold) <= 100;
  const frameCountValid = isWholeNumberIn(frameCount, FRAME_COUNT_RANGE.min, FRAME_COUNT_RANGE.max);
  const framePositionValid = framePosition.trim() !== '' && Number.isFinite(Number(framePosition)) && Number(framePosition) >= 0 && Number(framePosition) <= 100;
  // Only the field for the chosen mode is shown, so only that one is checked and sent.
  const videoValid = videoInput === 'proxy' || (frameMode === 'spread' ? frameCountValid : framePositionValid);
  // The model in use for tagging is the chosen one, else the pipeline's. It is only said not to take video when the list says so.
  const modelInUse = suggestions.state.status === 'ready' ? suggestions.state.data.models.find((m) => m.id === (chosenModel ?? current.defaultModel)) : undefined;
  const noVideoModel = videoInput === 'proxy' && modelInUse !== undefined && !modelInUse.video;
  const valid = videoValid && thresholdValid && concurrencyValid && modelError === undefined && Number.isInteger(Number(maxTags)) && maxTags.trim() !== '' && Number.isInteger(Number(imageMaxEdge)) && imageMaxEdge.trim() !== '';

  // Only the settings for the chosen input are sent, and for frames only the field for the chosen mode.
  const videoChange = (): TaggingOptionsChange => {
    if (videoInput === 'proxy') return { videoInput, proxyQuality };
    return { videoInput, videoFrameMode: frameMode, ...(frameMode === 'spread' ? { videoFrameCount: Number(frameCount) } : { videoFramePosition: Number(framePosition) }) };
  };

  // The run settings are sent only when changed, so saving other options never changes a run that is going.
  const runChange = (): TaggingOptionsChange => ({
    ...(concurrency !== String(current.concurrency) ? { concurrency: Number(concurrency) } : {}),
    ...(autoResume !== current.autoResume ? { autoResume } : {}),
  });

  const save = async () => {
    setJustSaved(false);
    let result: TaggingOptions | null = null;
    const ok = await change.run(async () => { result = await api.changeOptions({ maxTags: Number(maxTags), imageMaxEdge: Number(imageMaxEdge), threshold: Number(threshold) / 100, model: chosenModel, ...videoChange(), ...runChange() }); });
    if (ok && result) {
      const done: TaggingOptions = result;
      setCurrent(done);
      setMaxTags(String(done.maxTags));
      setImageMaxEdge(String(done.imageMaxEdge));
      setThreshold(percentText(done.threshold));
      setModel(done.model ?? '');
      setVideoInput(done.videoInput);
      setProxyQuality(done.proxyQuality);
      setFrameMode(done.videoFrameMode);
      setFrameCount(String(done.videoFrameCount));
      setFramePosition(String(done.videoFramePosition));
      setConcurrency(String(done.concurrency));
      setAutoResume(done.autoResume);
      setJustSaved(true);
      onChanged?.();
    }
  };
  // Switching mode drops the draft of the field that was shown: the field now shown starts from its saved value.
  const switchMode = (mode: VideoFrameMode) => {
    setFrameMode(mode);
    setFrameCount(String(current.videoFrameCount));
    setFramePosition(String(current.videoFramePosition));
    setJustSaved(false);
    change.clear();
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
          label="Review threshold (%)"
          type="number"
          min={0}
          max={100}
          value={threshold}
          onChange={edit(setThreshold)}
          error={thresholdValid ? undefined : 'Enter a number from 0 to 100'}
          helper="Tags at or above this confidence are applied. Lower ones wait in the Review card. Changing it does not move tags already stored."
          className="flex-1"
        />
      </div>
      <fieldset className="flex flex-col gap-2">
        <legend className="text-small font-semibold">Video</legend>
        <SelectField label="Video input" value={videoInput} options={VIDEO_INPUT_OPTIONS} onChange={(value) => { setVideoInput(value); setJustSaved(false); change.clear(); }} className="self-start" />
        {videoInput === 'proxy' ? (
          <div className="flex flex-col gap-2">
            <SelectField label="Proxy quality" value={proxyQuality} options={PROXY_QUALITY_OPTIONS} onChange={(value) => { setProxyQuality(value); setJustSaved(false); change.clear(); }} className="self-start" />
            <p className="text-small text-text-3">The whole video is made smaller, without its sound, and sent in one request. A lower quality is a smaller file and a quicker request. A proxy is kept only while its file has tags or proposed tags waiting for review.</p>
            <p className="text-small text-text-3">A tag’s confidence is the model’s own score. Scores from a whole-video proxy are less reliable than the share of frames.</p>
            {noVideoModel ? <p role="status" className="text-small text-bad">This model may not accept video. Use frames instead, or pick another model.</p> : null}
          </div>
        ) : (
          <div className="flex items-start gap-3">
            <SelectField label="Video frames" value={frameMode} options={FRAME_MODE_OPTIONS} onChange={switchMode} className="mt-6" />
            {frameMode === 'spread' ? (
              <FormField
                label="Frames per video"
                type="number"
                min={FRAME_COUNT_RANGE.min}
                max={FRAME_COUNT_RANGE.max}
                value={frameCount}
                onChange={edit(setFrameCount)}
                error={frameCountValid ? undefined : `Enter a whole number from ${FRAME_COUNT_RANGE.min} to ${FRAME_COUNT_RANGE.max}`}
                helper={`Each video sends ${frameCountValid ? frameCount : 'this many'} images to the model per tag request, taken evenly across it. A tag's confidence is the share of frames that show it.`}
                className="flex-1"
              />
            ) : (
              <FormField
                label="Frame position (%)"
                type="number"
                min={0}
                max={100}
                value={framePosition}
                onChange={edit(setFramePosition)}
                error={framePositionValid ? undefined : 'Enter a number from 0 to 100'}
                helper="Each video sends 1 image to the model per tag request, taken this far through the video. 0 is the start, 100 the end."
                className="flex-1"
              />
            )}
          </div>
        )}
      </fieldset>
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
      <fieldset className="flex flex-col gap-2">
        <legend className="text-small font-semibold">Runs</legend>
        <FormField
          label="Files tagged at the same time"
          type="number"
          min={CONCURRENCY_RANGE.min}
          max={CONCURRENCY_RANGE.max}
          value={concurrency}
          onChange={edit(setConcurrency)}
          error={concurrencyValid ? undefined : `Enter a whole number from ${CONCURRENCY_RANGE.min} to ${CONCURRENCY_RANGE.max}`}
          helper="How many files a run sends to the model at once. A change applies to a run that is going."
          className="max-w-[320px]"
        />
        <Checkbox label="Resume interrupted runs automatically" checked={autoResume} onChange={(on) => { setAutoResume(on); setJustSaved(false); change.clear(); }} />
        <p className="text-small text-text-3">When the app starts again, a run that was going carries on by itself. Turn this off to have it wait, paused, until you resume it.</p>
      </fieldset>
      {suggestions.state.status === 'ready' && suggestions.state.data.note ? <p className="text-small text-text-3">{suggestions.state.data.note}</p> : null}
      {change.error ? <p role="alert" className="text-small text-bad">{change.error}</p> : null}
      {justSaved ? <p role="status" className="text-small text-text-3">Options saved.</p> : null}
    </div>
  );
}

export function TaggingOptionsCard({ api, onChanged }: TaggingOptionsCardProps) {
  const options = useLoad(() => api.options(), [api]);
  return (
    <SectionCard title="Tagging options" description="How files are tagged. Choose the model here, or use the pipeline's model chosen in Settings. The OpenRouter key is kept in Settings.">
      {options.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
      {options.state.status === 'error' ? <p role="alert" className="text-small text-bad">Could not read the options</p> : null}
      {options.state.status === 'ready' ? <OptionsForm saved={options.state.data} api={api} onChanged={onChanged} /> : null}
    </SectionCard>
  );
}
