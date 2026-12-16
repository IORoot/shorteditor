import { useEffect, useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { type SettingsApi, type VersionInfo } from './lib/api';

export const REPO_URL = 'https://github.com/IORoot/shorteditor';
const SHORT_SHA = 7;

/** The one line a bug report needs: the build and the commit it was made from. */
export function versionLine(version: VersionInfo): string {
  if (version.commit === null) return 'Short Editor development build';
  const build = version.build === null ? '' : `build ${version.build} `;
  return `Short Editor ${build}(commit ${version.commit.slice(0, SHORT_SHA)})`;
}

interface VersionSectionProps {
  api: Pick<SettingsApi, 'version'>;
}

export function VersionSection({ api }: VersionSectionProps) {
  const [version, setVersion] = useState<VersionInfo | null>(null);
  const [failed, setFailed] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let live = true;
    api.version().then((info) => { if (live) setVersion(info); }, () => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [api]);

  const copy = async () => {
    if (!version) return;
    await navigator.clipboard.writeText(versionLine(version));
    setCopied(true);
  };

  return (
    <SectionCard title="Version" description="The build of Short Editor this server is running, from its Docker image.">
      {failed ? <p role="alert" className="text-small text-bad">Could not read the version</p> : null}
      {version === null && !failed ? <p className="text-small text-text-3">Reading the version…</p> : null}
      {version ? (
        <div className="flex flex-col gap-3">
          <p className="text-body font-semibold">{versionLine(version)}</p>
          {version.commit !== null ? (
            <a className="text-small text-primary underline" href={`${REPO_URL}/commit/${version.commit}`} target="_blank" rel="noreferrer">
              View commit {version.commit.slice(0, SHORT_SHA)} on GitHub
            </a>
          ) : null}
          <a className="text-small text-primary underline" href={REPO_URL} target="_blank" rel="noreferrer">Repository on GitHub</a>
          <div className="flex items-center gap-3">
            <Button onClick={copy}>{copied ? 'Copied' : 'Copy version'}</Button>
          </div>
        </div>
      ) : null}
    </SectionCard>
  );
}
