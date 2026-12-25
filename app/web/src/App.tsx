import { useState } from 'react';
import { AppHeader } from './shared/components/shell/AppHeader';
import { CollectionPage } from './collection/CollectionPage';
import { ProductionPage } from './production/features/board/ProductionPage';
import { productionApi } from './production/lib/api';
import { PipelinePage } from './pipeline/PipelinePage';
import { pipelineApi } from './pipeline/lib/api';
import { SettingsPage } from './settings/SettingsPage';
import { TemplatesPage } from './templates/TemplatesPage';
import { templatesApi } from './templates/lib/api';
import { ReviewRoute } from './production/features/review/ReviewRoute';
import { batchHash, batchIdFromHash, cardIdFromHash, goTo, useHash } from './shared/lib/route';
import { settingsApi } from './settings/lib/api';

const TABS = [
  { id: 'collection', label: 'Collection', enabled: true },
  { id: 'pipeline', label: 'Pipeline', enabled: true },
  { id: 'production', label: 'Production', enabled: true },
  { id: 'templates', label: 'Templates', enabled: true },
];

type Section = 'collection' | 'pipeline' | 'production' | 'templates' | 'settings';

export default function App() {
  const [section, setSection] = useState<Section>('collection');
  const [openPipelineId, setOpenPipelineId] = useState<number | null>(null);  // set only by a link to one pipeline
  const show = (next: Section, pipelineId: number | null = null) => {
    setOpenPipelineId(pipelineId);
    setSection(next);
  };
  const hash = useHash();
  const cardId = cardIdFromHash(hash);
  const batchId = batchIdFromHash(hash);
  const header = (
    <AppHeader
      tabs={TABS}
      activeTab={section}
      onSelect={(id) => {
        goTo('');  // a tab leaves any review page behind
        show(id as Section);
      }}
      onSettings={() => setSection('settings')}
      settingsActive={section === 'settings'}
    />
  );
  return (
    <div className="flex min-h-screen flex-col gap-4 p-4">
      {header}
      {/* Collection stays mounted, so an unsaved edit survives a visit to another tab. */}
      <div className={section === 'collection' ? 'flex flex-1 flex-col' : 'hidden'}>
        <CollectionPage active={section === 'collection'} />
      </div>
      {section === 'pipeline' ? <PipelinePage api={pipelineApi} openId={openPipelineId} /> : null}
      {section === 'templates' ? <TemplatesPage api={templatesApi} /> : null}
      {section === 'settings' ? <SettingsPage api={settingsApi} /> : null}
      {section === 'production' && cardId !== null ? (
        <ReviewRoute api={productionApi} cardId={cardId} onBack={(batch) => goTo(batch === null ? '' : batchHash(batch))} onOpenPipeline={(id) => { goTo(''); show('pipeline', id); }} />
      ) : null}
      {section === 'production' && cardId === null ? (
        <ProductionPage
          api={productionApi}
          batchId={batchId}
          onSelect={(id) => goTo(id === null ? '' : batchHash(id))}
          onManagePipelines={() => show('pipeline')}
        />
      ) : null}
    </div>
  );
}
