import { useEffect, useState } from 'react';
import type { CollectorConfig, SourceType } from '../../lib/types';
import { FALLBACK_ID, FALLBACK_LABEL, workersApi, type WorkerRecord, type WorkersApi } from '../../../shared/lib/workersApi';
import { SectionCard } from '../../../shared/components/ui/SectionCard';
import { SegmentedControl } from '../../../shared/components/ui/SegmentedControl';
import { SelectField } from '../../../shared/components/ui/SelectField';
import { FolderField } from './FolderField';

const SOURCE_OPTIONS: { value: SourceType; label: string }[] = [
  { value: 'local', label: 'Local folder' },
  { value: 'worker', label: 'Worker' },
];

const NO_WORKER = '';

export interface SourceSectionProps {
  config: CollectorConfig;
  onChange: (config: CollectorConfig) => void;
  onBrowseInput: () => void;
  /** Where the workers come from. Defaults to the Settings workers. */
  workers?: Pick<WorkersApi, 'list'>;
}

export function SourceSection({ config, onChange, onBrowseInput, workers = workersApi }: SourceSectionProps) {
  const set = (patch: Partial<CollectorConfig>) => onChange({ ...config, ...patch });
  const isWorker = config.sourceType === 'worker';
  const needsWorker = isWorker && config.workerId === NO_WORKER;
  const [list, setList] = useState<WorkerRecord[]>([]);
  useEffect(() => {
    if (!isWorker) return;
    workers.list().then((all) => setList(all.filter((worker) => worker.kind === 'ssh')), () => setList([]));
  }, [isWorker, workers]);
  const options = [{ value: NO_WORKER, label: 'Choose a worker' }, ...list.map((worker) => ({ value: worker.id, label: worker.name })), ...(list.length > 0 || config.workerId === FALLBACK_ID ? [{ value: FALLBACK_ID, label: FALLBACK_LABEL }] : [])];
  return (
    <SectionCard title="Source" description="Where clips are collected from. A local folder on this server, or a folder on a worker from Settings.">
      <div className="flex flex-col gap-1.5">
        <span className="text-caption font-semibold text-text-2">Source type</span>
        <SegmentedControl label="Source type" options={SOURCE_OPTIONS} value={config.sourceType} onChange={(sourceType) => set({ sourceType, workerId: sourceType === 'worker' ? config.workerId : NO_WORKER })} />
      </div>
      {isWorker ? (
        <div className="flex flex-col gap-1.5">
          <span className="text-caption font-semibold text-text-2">Worker</span>
          <SelectField label="Worker" surface value={config.workerId} options={options} onChange={(workerId) => set({ workerId })} />
          {config.workerId === FALLBACK_ID ? <p className="text-caption text-text-3">Each run uses the first worker in the Settings order that passes its check, else this server. The folders must be at the same paths on all of them.</p> : null}
        </div>
      ) : null}
      <FolderField
        label="Input folder"
        value={config.inputFolder}
        onChange={(inputFolder) => set({ inputFolder })}
        onBrowse={onBrowseInput}
        browseDisabled={needsWorker}
        helper={needsWorker ? 'Choose a worker to browse its folders, or type the path on the worker.' : undefined}
      />
      <p className="text-caption text-text-3">Checked before every run. If the folder is unreachable, the run fails and nothing is touched.</p>
    </SectionCard>
  );
}
