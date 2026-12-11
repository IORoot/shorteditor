import { useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { SelectField } from '../shared/components/ui/SelectField';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import { confidenceText } from './lib/format';
import { proposalCursor } from './lib/api';
import type { ProposalPage, ProposedTag, Tag, TaggingApi } from './lib/api';

export interface ProposalsCardProps {
  api: Pick<TaggingApi, 'proposals' | 'approveProposal' | 'rejectProposal' | 'tags'>;
  /** Goes up each time a file has been tagged, so the proposals are read again. */
  taggedRevision: number;
  /** Goes up each time the tag list changed elsewhere, so the choice of tags is read again. */
  vocabularyRevision: number;
  /** Called after a proposal was approved or rejected, so the tag list and the Files card can be read again. */
  onChanged: () => void;
}

const NEW_TAG = 'new';
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** What approving will do, in plain words. */
export function approvalText(name: string, rewriteTo: string | null): string {
  return rewriteTo === null ? `Add '${name}' as a new tag` : `Add '${name}' as another wording for '${rewriteTo}'`;
}

interface ProposalRowProps {
  item: ProposedTag;
  tags: Tag[];
  busy: boolean;
  /** What the user picked by hand for this proposal, or null while they have not. */
  picked: string | null;
  onPick: (choice: string) => void;
  onApprove: (primaryTagId: number | null) => void;
  onReject: () => void;
}

function ProposalRow({ item, tags, busy, picked, onPick, onApprove, onReject }: ProposalRowProps) {
  // The choice is a tag id as text, or NEW_TAG for none. It follows the server's suggestion until the user picks one by hand (the pick is kept by the card, so reading the list again does not lose it).
  const choice = picked ?? (item.suggestedPrimaryId === null ? NEW_TAG : String(item.suggestedPrimaryId));
  const options = tags.map((tag) => ({ value: String(tag.id), label: tag.name }));
  if (item.suggestedPrimaryId !== null && item.suggestedPrimaryName !== null && !options.some((o) => o.value === String(item.suggestedPrimaryId))) {
    options.push({ value: String(item.suggestedPrimaryId), label: item.suggestedPrimaryName });
  }
  const chosen = options.find((o) => o.value === choice);
  const rewriteTo = chosen?.label ?? null;
  const more = item.fileCount - item.examples.length;

  return (
    <li className="flex flex-col gap-2 rounded-lg bg-fill-2 px-3 py-2">
      <div className="flex items-center justify-between gap-3">
        <span className="truncate font-mono text-small font-semibold">{item.name}</span>
        <span className="shrink-0 text-small text-text-3">{plural(item.fileCount, 'file', 'files')}, up to {confidenceText(item.confidence)}</span>
      </div>
      <p className="truncate text-caption text-text-3" title={item.examples.join(', ')}>
        {item.examples.join(', ')}{more > 0 ? ` and ${more} more` : ''}
      </p>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <span className="text-small text-text-2">Rewrite to</span>
          <SelectField
            label={`Rewrite ${item.name} to`}
            value={choice}
            surface
            options={[{ value: NEW_TAG, label: 'None, add as a new tag' }, ...options]}
            onChange={onPick}
          />
        </div>
        <div className="flex items-center gap-2">
          <Button disabled={busy} aria-label={`Approve ${item.name}`} onClick={() => onApprove(chosen && choice !== NEW_TAG ? Number(choice) : null)}>Approve</Button>
          <Button variant="ghost" disabled={busy} aria-label={`Reject ${item.name}`} onClick={onReject}>Reject</Button>
        </div>
      </div>
      <p className="text-caption text-text-2">{approvalText(item.name, rewriteTo)}</p>
    </li>
  );
}

export function ProposalsCard({ api, taggedRevision, vocabularyRevision, onChanged }: ProposalsCardProps) {
  const first = useLoad(() => api.proposals(), [api, taggedRevision]);
  const tagsLoad = useLoad(() => api.tags(), [api, vocabularyRevision]);
  const firstPage: ProposalPage | null = first.state.status === 'ready' ? first.state.data : null;
  // Pages after the first, and what was decided since, are kept with the first page they follow, so reading it again drops them.
  const [later, setLater] = useState<{ after: ProposalPage; items: ProposedTag[]; hasMore: boolean } | null>(null);
  const [done, setDone] = useState<{ after: ProposalPage; gone: string[]; total: number } | null>(null);
  const [picks, setPicks] = useState<Record<string, string>>({});
  const acting = useAction();
  const loadingMore = useAction();

  const extra = later !== null && later.after === firstPage ? later : null;
  const changes = done !== null && done.after === firstPage ? done : null;
  const loaded = firstPage ? [...firstPage.items, ...(extra?.items ?? [])] : [];
  const items = loaded.filter((item) => !changes?.gone.includes(item.name));
  const total = changes?.total ?? firstPage?.total ?? 0;
  const hasMore = extra ? extra.hasMore : (firstPage?.hasMore ?? false);
  const busy = acting.busy || loadingMore.busy;
  const tags = tagsLoad.state.status === 'ready' ? tagsLoad.state.data.tags : [];

  const decide = async (item: ProposedTag, decision: () => Promise<{ total: number }>) => {
    if (!firstPage) return;
    let result: { total: number } | null = null;
    const ok = await acting.run(async () => { result = await decision(); });
    if (ok && result) {
      const { total: remaining } = result;
      setDone({ after: firstPage, gone: [...(changes?.gone ?? []), item.name], total: remaining });
      onChanged();
    }
  };

  const loadMore = async () => {
    if (!firstPage || loaded.length === 0) return;
    const before = proposalCursor(loaded[loaded.length - 1]);
    await loadingMore.run(async () => {
      const page = await api.proposals({ before });
      setLater({ after: firstPage, items: [...(extra?.items ?? []), ...page.items], hasMore: page.hasMore });
    });
  };

  return (
    <SectionCard title="Proposed tags" description="New tags the model suggested when nothing in the list fitted. Approve one as another wording of an existing tag (the wording is kept as an alias and only the tag is applied), or as a tag of its own. Reject it to stop it being proposed again.">
      <div className="flex flex-col gap-4">
        {first.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
        {first.state.status === 'error' ? <p role="alert" className="text-small text-bad">Could not read the proposed tags</p> : null}
        {tagsLoad.state.status === 'error' ? <p role="alert" className="text-small text-bad">Could not read the tag list</p> : null}
        {firstPage && total === 0 && items.length === 0 ? <p className="text-small text-text-3">No tags are proposed. New tags the model suggests will appear here.</p> : null}
        {firstPage && (total > 0 || items.length > 0) ? (
          <>
            <p role="status" className="text-small font-semibold">{plural(total, 'proposed tag', 'proposed tags')} waiting</p>
            <ul aria-label="Proposed tags" className="flex flex-col gap-1">
              {items.map((item) => (
                <ProposalRow
                  key={item.name}
                  item={item}
                  tags={tags}
                  busy={busy}
                  picked={picks[item.name] ?? null}
                  onPick={(choice) => setPicks((all) => ({ ...all, [item.name]: choice }))}
                  onApprove={(primaryTagId) => void decide(item, () => api.approveProposal(item.name, primaryTagId))}
                  onReject={() => void decide(item, () => api.rejectProposal(item.name))}
                />
              ))}
            </ul>
          </>
        ) : null}
        {acting.error ? <p role="alert" className="text-small text-bad">{acting.error}</p> : null}
        {loadingMore.error ? <p role="alert" className="text-small text-bad">{loadingMore.error}</p> : null}
        {hasMore ? <Button disabled={busy} onClick={() => void loadMore()}>{loadingMore.busy ? 'Loading…' : 'Load more proposed tags'}</Button> : null}
      </div>
    </SectionCard>
  );
}
