import { useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { type BackupImport, type SettingsApi } from './lib/api';

export interface BackupSectionProps {
  api: Pick<SettingsApi, 'exportBackup' | 'importBackup'>;
}

// Used only when the server sends no file name. The server's Content-Disposition name is the one rule for the name.
const FALLBACK_EXPORT_NAME = 'short_editor-export.db';
const IMPORT_ASK = 'Importing replaces the database on this computer with the file you chose. The current data is kept as a copy in the backups folder, and the saved keys stay. Continue?';

export function BackupSection({ api }: BackupSectionProps) {
  const [chosen, setChosen] = useState<File | null>(null);
  const [imported, setImported] = useState<BackupImport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Something went wrong');
    } finally {
      setBusy(false);
    }
  };

  const exportCopy = () =>
    run(async () => {
      const copy = await api.exportBackup();
      const url = URL.createObjectURL(copy.blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = copy.fileName ?? FALLBACK_EXPORT_NAME;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    });

  const importCopy = () => {
    if (chosen === null || !window.confirm(IMPORT_ASK)) return;
    void run(async () => {
      setImported(await api.importBackup(chosen));
      setChosen(null);
    });
  };

  return (
    <SectionCard title="Backup" description="Export a copy of the database without the saved keys, or replace this computer's database with a copy. The keys already saved here stay.">
      <div className="flex flex-col gap-3">
        <div className="flex gap-2">
          <Button disabled={busy} onClick={() => void exportCopy()}>Export backup</Button>
        </div>
        <div className="flex flex-col gap-2">
          <label htmlFor="backup-file" className="text-small text-text-2">Backup file</label>
          <input
            id="backup-file"
            type="file"
            accept=".db,application/x-sqlite3"
            aria-label="Backup file"
            className="file-input file-input-sm"
            onChange={(event) => setChosen(event.target.files?.[0] ?? null)}
          />
          <div className="flex gap-2">
            <Button variant="primary" disabled={busy || chosen === null} onClick={importCopy}>Import backup</Button>
          </div>
        </div>
        {imported ? (
          <p role="status" className="text-small text-ok">
            Imported. The database from before is kept in the backups folder as {imported.backupName}.
          </p>
        ) : null}
        {error ? <p role="alert" className="text-small text-bad">{error}</p> : null}
      </div>
    </SectionCard>
  );
}
