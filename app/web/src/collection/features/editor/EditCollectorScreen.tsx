import { useEffect, useState, type ReactNode } from 'react';
import { Check, Trash2, X } from 'lucide-react';
import { api } from '../../lib/api';
import { browseLabel } from '../../lib/browseLabel';
import { FALLBACK_ID, workersApi } from '../../../shared/lib/workersApi';
import type { Collector, CollectorConfig, PlanResult, ScheduleDraft } from '../../lib/types';
import { draftFrom } from '../../lib/scheduleDraft';
import { useLoad } from '../../../shared/hooks/useLoad';
import { ScheduleSettings } from '../schedule/ScheduleSettings';
import { useFilterPreview } from '../../hooks/useFilterPreview';
import { useFolderPreview } from '../../hooks/useFolderPreview';
import { Breadcrumbs } from '../../../shared/components/ui/Breadcrumbs';
import { Button } from '../../../shared/components/ui/Button';
import { FormField } from '../../../shared/components/ui/FormField';
import { SectionCard } from '../../../shared/components/ui/SectionCard';
import { FilterPreviewCard } from './filterPreview/FilterPreviewCard';
import { FiltersSection } from './filters/FiltersSection';
import { FolderPicker } from '../../../shared/components/FolderPicker';
import { OutputSection } from './OutputSection';
import { PreviewPanel, SAMPLE_DATE } from './PreviewPanel';
import { SourceSection } from './SourceSection';

type PickerTarget = 'input' | 'output' | null;

export interface EditCollectorScreenProps {
  collector: Collector;
  onCancel: () => void;
  onSaved: () => void;
  onDelete: () => void;
  /** Run and copy buttons for this collector, in the header before Delete. */
  headerActions?: ReactNode;
  /** The run history, at the bottom of the form. */
  history?: ReactNode;
}

export function EditCollectorScreen({ collector, onCancel, onSaved, onDelete, headerActions, history }: EditCollectorScreenProps) {
  const [config, setConfig] = useState<CollectorConfig>(collector.config);
  const [picker, setPicker] = useState<PickerTarget>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [schedule, setSchedule] = useState<ScheduleDraft>(() => draftFrom(collector));
  // under Auto-collect, how many matching clips the source already holds: the first run will take them
  const waiting = useLoad<PlanResult>(schedule.mode === 'auto' ? () => api.dryRun(collector.id) : null, [collector.id, schedule.mode]);
  const preview = useFolderPreview(config, SAMPLE_DATE);
  const filterPreview = useFilterPreview(config);

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      await api.saveConfig(collector.id, config);
      await api.saveSchedule(collector.id, schedule);
      onSaved();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save the collector');
    } finally {
      setSaving(false);
    }
  };

  const isWorker = config.sourceType === 'worker';
  // A worker source's folders, input and output, are paths on the worker, so both pickers browse it.
  const browse = (path?: string) => (isWorker && config.workerId !== FALLBACK_ID ? api.browseWorker(config.workerId, path) : api.browse(path));
  const [workerName, setWorkerName] = useState<string | null>(null);
  useEffect(() => {
    if (!isWorker) return;
    workersApi.list().then((all) => setWorkerName(all.find((worker) => worker.id === config.workerId)?.name ?? null), () => setWorkerName(null));
  }, [isWorker, config.workerId]);
  // Until the name arrives, the worker's id still says it is a remote machine.
  const location = browseLabel(isWorker && config.workerId !== FALLBACK_ID ? (workerName ?? config.workerId) : null);
  const choose = (path: string) => {
    setConfig(picker === 'input' ? { ...config, inputFolder: path } : { ...config, outputFolder: path });
    setPicker(null);
  };

  return (
    <div className="flex flex-1 flex-col gap-5 px-2">
      <div className="flex flex-wrap items-center justify-between gap-4">
          <Breadcrumbs crumbs={[{ label: 'Collectors', onOpen: onCancel }, { label: collector.name }]} />
          <div className="flex flex-wrap items-center justify-end gap-2.5">
            {headerActions}
            <Button variant="danger" icon={<Trash2 size={15} aria-hidden="true" />} onClick={onDelete}>Delete</Button>
            <Button icon={<X size={15} aria-hidden="true" />} onClick={onCancel}>Cancel</Button>
            <Button variant="primary" icon={<Check size={15} aria-hidden="true" />} onClick={save} disabled={saving}>
              {saving ? 'Saving…' : 'Save collector'}
            </Button>
          </div>
      </div>
      <div className="grid flex-1 grid-cols-[minmax(0,1fr)_380px] gap-6 max-[1100px]:grid-cols-1">
        <div className="flex min-w-0 flex-col gap-5">
          {error ? <p role="alert" className="rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{error}</p> : null}
          <SectionCard title="General" description="Name shown in the sidebar and on every Batch this Collector creates.">
            <FormField label="Name" value={config.name} onChange={(event) => setConfig({ ...config, name: event.target.value })} />
          </SectionCard>
          <SourceSection config={config} onChange={setConfig} onBrowseInput={() => setPicker('input')} />
          <FiltersSection config={config} onChange={setConfig} />
          <OutputSection config={config} onChange={setConfig} onBrowseOutput={() => setPicker('output')} browseDisabled={isWorker && !config.workerId} />
          <SectionCard title="Schedule" description="Run on a timetable, or Auto-collect to take clips as they appear.">
            <ScheduleSettings
              draft={schedule}
              summary={collector.schedule.summary}
              nextRun={collector.schedule.nextRun}
              waiting={waiting.state.status === 'ready' ? waiting.state.data.totalFiles + (waiting.state.data.heldBack ?? 0) : null}
              onChange={setSchedule}
            />
          </SectionCard>
          {history}
        </div>
        <div className="flex min-w-0 flex-col gap-5">
          <FilterPreviewCard preview={filterPreview} />
          <PreviewPanel state={preview} outputFolder={config.outputFolder} />
        </div>
        {picker ? (
          <FolderPicker
            startPath={picker === 'input' ? config.inputFolder : config.outputFolder}
            browse={browse}
            location={location}
            onChoose={choose}
            onClose={() => setPicker(null)}
          />
        ) : null}
      </div>
    </div>
  );
}
