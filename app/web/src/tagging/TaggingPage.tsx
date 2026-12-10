import { FolderOpen, FolderSearch, Plus, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { FolderPicker } from '../shared/components/FolderPicker';
import { Button } from '../shared/components/ui/Button';
import { FormField } from '../shared/components/ui/FormField';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import type { BrowseResult } from '../shared/lib/types';
import type { TaggingApi } from './lib/api';

export interface TaggingPageProps {
  api: Pick<TaggingApi, 'folders' | 'addFolder' | 'removeFolder'>;
  browse: (path?: string) => Promise<BrowseResult>;
}

export function TaggingPage({ api, browse }: TaggingPageProps) {
  const list = useLoad(() => api.folders(), [api]);
  const change = useAction();
  const [draft, setDraft] = useState('');
  const [picking, setPicking] = useState(false);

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

  return (
    <main className="mx-auto flex w-full max-w-[720px] flex-col gap-4">
      <h1 className="text-[30px] font-bold tracking-[-0.6px]">Tagging</h1>
      <SectionCard title="Folders" description="The folders of videos and images to tag. Folders are only read, never changed.">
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
          {change.error ? <p role="alert" className="text-small text-bad">{change.error}</p> : null}
          {list.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
          {list.state.status === 'error' ? <p role="alert" className="text-small text-bad">Could not read the folder list</p> : null}
          {list.state.status === 'ready' && list.state.data.length === 0 ? <p className="text-small text-text-3">No folders yet. Add one to get started.</p> : null}
          {list.state.status === 'ready' && list.state.data.length > 0 ? (
            <ul aria-label="Tagging folders" className="flex flex-col gap-1">
              {list.state.data.map((folder) => (
                <li key={folder.id} className="flex items-center justify-between gap-3 rounded-lg bg-fill-2 px-3 py-2">
                  <span className="truncate font-mono text-small">{folder.path}</span>
                  <Button variant="ghost" icon={<Trash2 size={14} aria-hidden="true" />} aria-label={`Remove ${folder.path}`} disabled={change.busy} onClick={() => void remove(folder.id)}>Remove</Button>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </SectionCard>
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
