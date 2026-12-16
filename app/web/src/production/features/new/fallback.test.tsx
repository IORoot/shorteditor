import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { defaultSettings, runOnFor, type SettingsForm } from '../../lib/presets';
import { BatchSettingsFields } from './BatchSettingsFields';

const workers = [{ id: 'local', label: 'This computer' }, { id: 'ssh-mac', label: 'Mac' }];
const browse = vi.fn();

function show(over: Partial<SettingsForm>) {
  const onChange = vi.fn();
  render(<BatchSettingsFields value={{ ...defaultSettings(), ...over }} onChange={onChange} defaults={{ outputRoot: '/out', workers }} pipelines={[]} browse={browse} />);
  return onChange;
}

describe('Fallback order', () => {
  it('is a Run on choice that turns on Process on worker', () => {
    const onChange = show({ runOn: 'ssh-mac' });
    expect(screen.getByRole('option', { name: 'Fallback order' })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Run on'), { target: { value: 'fallback' } });
    expect(onChange).toHaveBeenLastCalledWith({ runOn: 'fallback', processOnWorker: true });
  });

  it('gives way to a single worker when Process on worker is turned off', () => {
    const onChange = show({ runOn: 'fallback', processOnWorker: true });
    fireEvent.click(screen.getByRole('switch', { name: 'Process on worker' }));
    expect(onChange).toHaveBeenLastCalledWith({ processOnWorker: false, runOn: 'ssh-mac' });
  });

  it('is kept when a batch is copied', () => {
    expect(runOnFor('fallback', workers)).toBe('fallback');
  });
});
