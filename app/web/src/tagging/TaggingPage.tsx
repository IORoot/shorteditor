import { FolderOpen, FolderSearch, Plus, ScanSearch, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { FolderPicker } from '../shared/components/FolderPicker';
import { Button } from '../shared/components/ui/Button';
import { FormField } from '../shared/components/ui/FormField';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import type { BrowseResult } from '../shared/lib/types';
import { FilesCard } from './FilesCard';
import { ProposalsCard } from './ProposalsCard';
import { ProxyCacheCard } from './ProxyCacheCard';
import { ReviewCard } from './ReviewCard';
import { RunCard } from './RunCard';
import { TagListCard } from './TagListCard';
import { TaggingOptionsCard } from './TaggingOptionsCard';
import type { ScanResult, TaggingApi } from './lib/api';

export interface TaggingPageProps {
  api: Pick<TaggingApi, 'folders' | 'addFolder' | 'removeFolder' | 'scanFolder' | 'tags' | 'addTag' | 'changeTag' | 'addAlias' | 'removeAlias' | 'unusedTags' | 'deleteUnusedTags' | 'files' | 'tagFile' | 'clearMissingFiles' | 'missingFilesCount' | 'options' | 'changeOptions' | 'models' | 'engines' | 'reviewQueue' | 'approveReview' | 'rejectReview' | 'approveAllReview' | 'rejectAllReview' | 'proposals' | 'approveProposal' | 'rejectProposal' | 'proxyCache' | 'clearProxyCache' | 'runPreview' | 'startRun' | 'currentRun' | 'pauseRun' | 'resumeRun' | 'stopRun'>;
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
  // Changed options or tag list can make tagged files out of date, so the folder counts and the Files card read again.
  const [settingsRevision, setSettingsRevision] = useState(0);
  const onSettingsChanged = () => { list.reload(); setSettingsRevision((n) => n + 1); };
  const scanning = useAction();
  const [scanned, setScanned] = useState<{ id: number; message: string } | null>(null);
  const [scanningId, setScanningId] = useState<number | null>(null);

  // While a run tags files, the folder counts, the Review and Proposals cards and the Files card read again.
  const onRunProgress = () => { list.reload(); setTaggedRevision((n) => n + 1); setReviewRevision((n) => n + 1); };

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
    <main className="mx-auto flex w-full max-w-[720px] flex-col gap-4">
      <h1 className="text-[30px] font-bold tracking-[-0.6px]">Tagging</h1>
      <RunCard api={api} onProgress={onRunProgress} />
      <SectionCard title="Folders" description="The folders of videos and images to tag. Scanning a folder registers the videos and images in it and in its subfolders. Folders are only read, never changed.">
        <div className="flex flex-col gap-4">
          <div className="flex items-end gap-3">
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
                  <div className="flex items-center justify-between gap-3">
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
      <TagListCard
        api={api}
        revision={proposalRevision}
        onChanged={() => { setVocabularyRevision((n) => n + 1); onSettingsChanged(); }}
        onDeleted={() => { setProposalRevision((n) => n + 1); setVocabularyRevision((n) => n + 1); setReviewRevision((n) => n + 1); onSettingsChanged(); }}
      />
      <TaggingOptionsCard api={api} onChanged={onSettingsChanged} />
      <ProxyCacheCard api={api} revision={taggedRevision + reviewRevision + proposalRevision} />
      <ReviewCard api={api} taggedRevision={taggedRevision} onChanged={() => setReviewRevision((n) => n + 1)} />
      <ProposalsCard
        api={api}
        taggedRevision={taggedRevision}
        vocabularyRevision={vocabularyRevision}
        onChanged={() => { setProposalRevision((n) => n + 1); setVocabularyRevision((n) => n + 1); setReviewRevision((n) => n + 1); onSettingsChanged(); }}
      />
      <FilesCard
        api={api}
        folders={list.state.status === 'ready' ? list.state.data : []}
        onTagged={() => { list.reload(); setTaggedRevision((n) => n + 1); }}
        onCleared={() => { list.reload(); setTaggedRevision((n) => n + 1); setReviewRevision((n) => n + 1); setProposalRevision((n) => n + 1); }}
        reviewRevision={reviewRevision}
        settingsRevision={settingsRevision}
      />
      {picking ? (
        <FolderPicker
          startPath={draft}
          browse={browse}
          onChoose={(path) => { setDraft(path); setPicking(false); change.clear(); }}
          onClose={() => setPicking(false)}
        />
      ) : null}
    </main>
  );
}
