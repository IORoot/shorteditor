import { FolderOpen, FolderSearch, PanelRightClose, PanelRightOpen, Plus, ScanSearch, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { FolderPicker } from '../shared/components/FolderPicker';
import { Button } from '../shared/components/ui/Button';
import { FormField } from '../shared/components/ui/FormField';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import type { BrowseResult } from '../shared/lib/types';
import { FileDetails } from './FileDetails';
import { FileList } from './FileList';
import { MissingFilesCard, useMissingTotal } from './MissingFilesCard';
import { ProposalsCard } from './ProposalsCard';
import { ProxyCacheCard } from './ProxyCacheCard';
import { ReviewCard } from './ReviewCard';
import { RunCard } from './RunCard';
import { TagListCard } from './TagListCard';
import { TaggingOptionsCard } from './TaggingOptionsCard';
import type { FileEntry, ScanResult, TaggingApi } from './lib/api';

const PANEL_BODY_ID = 'tagging-panel-body';

export interface TaggingPageProps {
  api: Pick<TaggingApi, 'folders' | 'addFolder' | 'removeFolder' | 'scanFolder' | 'tags' | 'addTag' | 'changeTag' | 'addAlias' | 'removeAlias' | 'unusedTags' | 'deleteUnusedTags' | 'files' | 'tagFile' | 'clearMissingFiles' | 'missingFilesCount' | 'options' | 'changeOptions' | 'models' | 'reviewQueue' | 'approveReview' | 'rejectReview' | 'approveAllReview' | 'rejectAllReview' | 'proposals' | 'approveProposal' | 'rejectProposal' | 'proxyCache' | 'clearProxyCache' | 'runPreview' | 'startRun' | 'currentRun' | 'pauseRun' | 'resumeRun' | 'stopRun'>;
  browse: (path?: string) => Promise<BrowseResult>;
}

/** The scan's counts in plain words, leaving out what is zero. */
export function scanMessage(result: ScanResult): string {
  if (!result.folderFound) return 'Folder not found; its files are marked missing.';
  if (result.emptyFolder) return 'That folder is empty, so nothing was marked missing. If the drive is not connected, connect it and scan again.';
  const parts = [`${result.new} new`];
  if (result.moved > 0) parts.push(`${result.moved} moved or renamed`);
  parts.push(`${result.alreadyKnown} already known`);
  if (result.duplicateCopies > 0) parts.push(`${result.duplicateCopies} skipped as ${result.duplicateCopies === 1 ? 'a copy' : 'copies'}`);
  if (result.unreadable > 0) parts.push(`${result.unreadable} could not be read`);
  if (result.missing > 0) parts.push(`${result.missing} marked missing`);
  if (result.foundAgain > 0) parts.push(`${result.foundAgain} found again`);
  const note = result.incomplete ? ' Part of the folder could not be read, so no file was marked missing.' : '';
  return `Scan finished: ${parts.join(', ')}.${note}`;
}

export function TaggingPage({ api, browse }: TaggingPageProps) {
  const list = useLoad(() => api.folders(), [api]);
  const change = useAction();
  const [draft, setDraft] = useState('');
  const [picking, setPicking] = useState(false);
  // Each goes up when the other card should read again: the queue changes when a file is tagged, and the files when the queue does.
  const [taggedRevision, setTaggedRevision] = useState(0);
  const [reviewRevision, setReviewRevision] = useState(0);
  // The tag list changes when a proposed tag is approved, and the choice of tags for proposals changes when the user edits the list.
  const [proposalRevision, setProposalRevision] = useState(0);
  const [vocabularyRevision, setVocabularyRevision] = useState(0);
  // Changed options or tag list can make tagged files out of date, so the folder counts and the file list read again.
  const [settingsRevision, setSettingsRevision] = useState(0);
  const onSettingsChanged = () => { list.reload(); setSettingsRevision((n) => n + 1); };
  const scanning = useAction();
  const [scanned, setScanned] = useState<{ id: number; message: string } | null>(null);
  const [scanningId, setScanningId] = useState<number | null>(null);

  // While a run tags files, the folder counts, the Review and Proposals cards and the file list read again.
  const onRunProgress = () => { list.reload(); setTaggedRevision((n) => n + 1); setReviewRevision((n) => n + 1); };
  // Every missing file, for the Clear missing files control in the missing files card and in a missing file's details.
  const missingTotal = useMissingTotal(api, list.state.status === 'ready' ? list.state.data : [], reviewRevision);

  // The selected file, as last read from the list, and the files tagged since the list was read, which show in its place.
  const [selected, setSelected] = useState<FileEntry | null>(null);
  const [tagged, setTagged] = useState<Record<number, FileEntry>>({});
  const tagging = useAction();
  const [taggingId, setTaggingId] = useState<number | null>(null);
  const [panelOpen, setPanelOpen] = useState(true);
  useEffect(() => setTagged({}), [reviewRevision, settingsRevision]);
  const selectedFile = selected === null ? null : (tagged[selected.id] ?? selected);
  // The selection follows the file as the list reads it again, and is dropped when the list no longer shows it (the list passes every file it has read to find it). The callback is stable, so it does not run for every render.
  const onListed = useCallback((files: FileEntry[]) => {
    setSelected((current) => (current === null ? null : (files.find((file) => file.id === current.id) ?? null)));
  }, []);
  // Clearing removes every missing file, so the lists and the cards read again, and a selected missing file goes.
  const onMissingCleared = () => {
    list.reload();
    setTaggedRevision((n) => n + 1);
    setReviewRevision((n) => n + 1);
    setProposalRevision((n) => n + 1);
    setSelected((current) => (current !== null && current.missing ? null : current));
  };

  const tag = async (file: FileEntry) => {
    setTaggingId(file.id);
    let result: FileEntry | null = null;
    const ok = await tagging.run(async () => { result = await api.tagFile(file.id); });
    setTaggingId(null);
    if (ok && result) {
      const done: FileEntry = result;
      setTagged((current) => ({ ...current, [done.id]: done }));
      // The folders' pending counts and the review queue read again.
      list.reload();
      setTaggedRevision((n) => n + 1);
    }
  };

  const add = async () => {
    const added = await change.run(() => api.addFolder(draft.trim()));
    if (added) {
      setDraft('');
      list.reload();
    }
  };
  const remove = async (id: number) => {
    if (await change.run(() => api.removeFolder(id))) list.reload();
  };

  const scan = async (id: number) => {
    setScanned(null);
    setScanningId(id);
    let result: ScanResult | null = null;
    const ok = await scanning.run(async () => { result = await api.scanFolder(id); });
    setScanningId(null);
    if (ok && result) setScanned({ id, message: scanMessage(result) });
    list.reload();
  };

  return (
    <div className="flex w-full flex-col gap-4">
      <h1 className="text-[30px] font-bold tracking-[-0.6px]">Tagging</h1>
      <div className={`grid grid-cols-1 items-start gap-4 ${panelOpen ? 'min-[1200px]:grid-cols-[280px_minmax(0,1fr)_380px]' : 'min-[1200px]:grid-cols-[280px_minmax(0,1fr)_56px]'}`}>
        <section aria-label="Explorer" className="flex min-w-0 flex-col gap-4 min-[1200px]:max-h-[calc(100vh-8rem)] min-[1200px]:overflow-y-auto">
          <SectionCard title="Folders" description="The folders of videos and images to tag. Scanning a folder registers the videos and images in it and in its subfolders. Folders are only read, never changed.">
            <div className="flex flex-col gap-4">
              <div className="flex flex-wrap items-end gap-3">
                <FormField
                  label="Folder path"
                  value={draft}
                  placeholder="/Volumes/Footage/Classes"
                  icon={<FolderOpen size={14} aria-hidden="true" />}
                  onChange={(event) => { setDraft(event.target.value); change.clear(); }}
                  onKeyDown={(event) => { if (event.key === 'Enter' && draft.trim() !== '' && !change.busy) void add(); }}
                  className="flex-1 font-mono"
                />
                <Button icon={<FolderSearch size={15} aria-hidden="true" />} aria-label="Browse for folder path" onClick={() => setPicking(true)}>Browse…</Button>
                <Button variant="primary" icon={<Plus size={15} aria-hidden="true" />} disabled={change.busy || draft.trim() === ''} onClick={() => void add()}>Add folder</Button>
              </div>
              {scanning.error ? <p role="alert" className="text-small text-bad">{scanning.error}</p> : null}
              {change.error ? <p role="alert" className="text-small text-bad">{change.error}</p> : null}
              {list.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
              {list.state.status === 'error' ? <p role="alert" className="text-small text-bad">Could not read the folder list</p> : null}
              {list.state.status === 'ready' && list.state.data.length === 0 ? <p className="text-small text-text-3">No folders yet. Add one to get started.</p> : null}
              {list.state.status === 'ready' && list.state.data.length > 0 ? (
                <ul aria-label="Tagging folders" className="flex flex-col gap-1">
                  {list.state.data.map((folder) => (
                    <li key={folder.id} className="flex flex-col gap-1 rounded-lg bg-fill-2 px-3 py-2">
                      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
                        <span className="truncate font-mono text-small">{folder.path}</span>
                        <div className="flex shrink-0 items-center gap-2">
                          <span className="text-small text-text-3">{folder.pendingCount} pending</span>
                          {folder.staleCount > 0 ? <span className="text-small text-warn">{folder.staleCount} out of date</span> : null}
                          {folder.missingCount > 0 ? <span className="text-small text-warn">{folder.missingCount} missing</span> : null}
                          <Button icon={<ScanSearch size={14} aria-hidden="true" />} aria-label={`Scan ${folder.path}`} disabled={change.busy || scanning.busy} onClick={() => void scan(folder.id)}>{scanningId === folder.id ? 'Scanning…' : 'Scan'}</Button>
                          <Button variant="ghost" icon={<Trash2 size={14} aria-hidden="true" />} aria-label={`Remove ${folder.path}`} disabled={change.busy || scanning.busy} onClick={() => void remove(folder.id)}>Remove</Button>
                        </div>
                      </div>
                      {scanned?.id === folder.id ? <p role="status" className="text-small text-text-3">{scanned.message}</p> : null}
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          </SectionCard>
        </section>
        <FileList
          api={api}
          folders={list.state.status === 'ready' ? list.state.data : []}
          tagged={tagged}
          selectedId={selected?.id ?? null}
          onSelect={setSelected}
          onListed={onListed}
          taggingId={taggingId}
          tagBusy={tagging.busy}
          tagError={tagging.error}
          onTag={(file) => void tag(file)}
          reviewRevision={reviewRevision}
          settingsRevision={settingsRevision}
          vocabularyRevision={vocabularyRevision}
        />
        <section aria-label="Tagging panel" className="flex min-w-0 flex-col gap-4 min-[1200px]:max-h-[calc(100vh-8rem)] min-[1200px]:overflow-y-auto">
          <div className={`flex ${panelOpen ? 'justify-end' : 'justify-center'}`}>
            <Button
              variant="ghost"
              aria-label={panelOpen ? 'Collapse tagging panel' : 'Expand tagging panel'}
              aria-expanded={panelOpen}
              aria-controls={PANEL_BODY_ID}
              icon={panelOpen ? <PanelRightClose size={16} aria-hidden="true" /> : <PanelRightOpen size={16} aria-hidden="true" />}
              onClick={() => setPanelOpen((open) => !open)}
            />
          </div>
          <div id={PANEL_BODY_ID} hidden={!panelOpen} className="flex flex-col gap-4">
            <FileDetails api={api} file={selectedFile} taggingId={taggingId} tagBusy={tagging.busy} onTag={(file) => void tag(file)} missingTotal={missingTotal} onCleared={onMissingCleared} />
            <RunCard api={api} onProgress={onRunProgress} />
            <TagListCard
              api={api}
              revision={proposalRevision}
              onChanged={() => { setVocabularyRevision((n) => n + 1); onSettingsChanged(); }}
              onDeleted={() => { setProposalRevision((n) => n + 1); setVocabularyRevision((n) => n + 1); setReviewRevision((n) => n + 1); onSettingsChanged(); }}
            />
            <TaggingOptionsCard api={api} onChanged={onSettingsChanged} />
            <ReviewCard api={api} taggedRevision={taggedRevision} onChanged={() => setReviewRevision((n) => n + 1)} />
            <ProposalsCard
              api={api}
              taggedRevision={taggedRevision}
              vocabularyRevision={vocabularyRevision}
              onChanged={() => { setProposalRevision((n) => n + 1); setVocabularyRevision((n) => n + 1); setReviewRevision((n) => n + 1); onSettingsChanged(); }}
            />
            <ProxyCacheCard api={api} revision={taggedRevision + reviewRevision + proposalRevision} />
            <MissingFilesCard api={api} missingTotal={missingTotal} onCleared={onMissingCleared} />
          </div>
        </section>
      </div>
      {picking ? (
        <FolderPicker
          startPath={draft}
          browse={browse}
          onChoose={(path) => { setDraft(path); setPicking(false); change.clear(); }}
          onClose={() => setPicking(false)}
        />
      ) : null}
    </div>
  );
}
