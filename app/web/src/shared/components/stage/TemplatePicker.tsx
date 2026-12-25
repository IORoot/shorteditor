import { useLoad } from '../../hooks/useLoad';

interface Choice {
  id: number;
  name: string;
}

async function listTemplates(): Promise<Choice[]> {
  const response = await fetch('/api/templates');
  if (!response.ok) throw new Error('The templates could not be loaded');
  return response.json() as Promise<Choice[]>;
}

export function TemplatePicker({ label, help, value, onChange }: { label: string; help: string; value: number | null; onChange: (value: number | null) => void }) {
  const { state } = useLoad(listTemplates, []);
  const choices = state.status === 'ready' ? state.data : [];
  return (
    <label className="flex flex-col gap-1.5">
      <span className="font-sans text-caption font-semibold text-text-2">{label}</span>
      {help ? <span className="text-caption text-text-3">{help}</span> : null}
      <select
        aria-label={label}
        value={value ?? ''}
        onChange={(event) => onChange(event.target.value === '' ? null : Number(event.target.value))}
        className="select select-sm rounded-[10px] border-0 bg-fill-2 text-small font-medium focus:outline-none focus:ring-2 focus:ring-primary/40"
      >
        <option value="">No template</option>
        {choices.map((item) => (
          <option key={item.id} value={item.id}>{item.name}</option>
        ))}
      </select>
    </label>
  );
}
