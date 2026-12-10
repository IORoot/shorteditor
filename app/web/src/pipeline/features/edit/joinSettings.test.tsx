import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { detail, joinSettings, joinStage, library, steps } from '../../test-fixtures';
import { PipelineEditor, type PipelineEditorProps } from './PipelineEditor';

async function showJoin(settings: Record<string, unknown> = {}) {
  const existing = detail({ steps: [...steps().slice(0, 1), { key: 'join_pieces', settings: { ...joinSettings, ...settings }, enabled: true }, ...steps().slice(2)] });
  const api = {
    get: vi.fn().mockResolvedValue(existing),
    template: vi.fn().mockResolvedValue(steps()),
    stages: vi.fn().mockResolvedValue([...library, joinStage]),
    check: vi.fn().mockResolvedValue([]),
    create: vi.fn(),
    save: vi.fn().mockResolvedValue({ id: 1 }),
    duplicate: vi.fn(),
    deletePipeline: vi.fn(),
  };
  render(<PipelineEditor api={api as unknown as PipelineEditorProps['api']} id={1} onOpen={vi.fn()} onClose={vi.fn()} />);
  await screen.findByRole('listitem', { name: 'Stage 1 Scan folder' });
  fireEvent.click(screen.getByRole('button', { name: 'Select Join in order 2' }));
  return api;
}

const savedJoin = async (api: Awaited<ReturnType<typeof showJoin>>) => {
  const button = screen.getByRole('button', { name: 'Save pipeline' });
  await waitFor(() => expect(button).toBeEnabled());
  fireEvent.click(button);
  await waitFor(() => expect(api.save).toHaveBeenCalled());
  return api.save.mock.calls[0][1].steps[1].settings;
};

const preset = (name: string) => screen.getByRole('radio', { name });
const presetButtons = () => within(screen.getByRole('radiogroup', { name: 'Size presets' })).getAllByRole('radio');
const pressed = () => presetButtons().filter((button) => button.getAttribute('aria-checked') === 'true').map((button) => button.textContent);

describe('Size presets', () => {
  it('shows each preset with its name and size, and the one matching the current size looks selected', async () => {
    await showJoin();
    expect(presetButtons().map((b) => b.textContent)).toEqual(['Portrait1080×1920', 'Landscape1920×1080', 'Square1080×1080', 'Portrait 4:51080×1350']);
    expect(pressed()).toEqual(['Portrait1080×1920']);
  });

  it('fills in Width and Height and changes nothing else', async () => {
    const api = await showJoin({ fit: 'blur', fps: 24, loudness: false });
    fireEvent.click(preset('Landscape 1920×1080'));
    expect(screen.getByLabelText('Width (pixels)')).toHaveValue('1920');
    expect(screen.getByLabelText('Height (pixels)')).toHaveValue('1080');
    expect(await savedJoin(api)).toEqual({ ...joinSettings, width: 1920, height: 1080, fit: 'blur', fps: 24, loudness: false });
  });

  it('follows the numbers: none selected for a custom size, and typing a preset size selects it', async () => {
    await showJoin();
    fireEvent.change(screen.getByLabelText('Width (pixels)'), { target: { value: '1000' } });
    expect(pressed()).toEqual([]);
    fireEvent.change(screen.getByLabelText('Width (pixels)'), { target: { value: '1080' } });
    fireEvent.change(screen.getByLabelText('Height (pixels)'), { target: { value: '1080' } });
    expect(pressed()).toEqual(['Square1080×1080']);
  });

  it('draws each preset frame at its true shape', async () => {
    await showJoin();
    const shape = (name: string) => {
      const frame = within(preset(name)).getByTestId('preset-frame');
      return parseFloat(frame.style.width) / parseFloat(frame.style.height);
    };
    expect(shape('Landscape 1920×1080')).toBeCloseTo(1920 / 1080, 1);
    expect(shape('Portrait 1080×1920')).toBeCloseTo(1080 / 1920, 1);
    expect(shape('Square 1080×1080')).toBeCloseTo(1, 1);
  });

  it('is not drawn for a stage that declares no presets', async () => {
    await showJoin();
    fireEvent.click(screen.getByRole('button', { name: 'Select Render 3' }));
    expect(screen.queryByRole('radiogroup', { name: 'Size presets' })).not.toBeInTheDocument();
  });
});

describe('Fit buttons', () => {
  it('shows the four modes as buttons with the current one selected and its caption beneath', async () => {
    await showJoin();
    const group = within(screen.getByRole('radiogroup', { name: 'Fit' }));
    expect(group.getAllByRole('radio').map((b) => b.textContent)).toEqual(['Fill', 'Blur', 'Fit', 'Stretch']);
    expect(group.getByRole('radio', { name: 'Fill' })).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByText('Covers the whole frame and cuts off whatever overflows.')).toBeInTheDocument();
  });

  it('shows the caption of Blur and of Fit when each is chosen', async () => {
    await showJoin();
    fireEvent.click(screen.getByRole('radio', { name: 'Blur' }));
    expect(screen.getByText('Keeps the whole clip over a blurred copy.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Fit' }));
    expect(screen.getByText('Keeps the whole clip, with solid bars.')).toBeInTheDocument();
  });

  it('saves the chosen mode and warns on Stretch', async () => {
    const api = await showJoin();
    fireEvent.click(screen.getByRole('radio', { name: 'Stretch' }));
    expect(screen.getByRole('radio', { name: 'Stretch' })).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByText(/Shapes will look distorted/)).toBeInTheDocument();
    expect(screen.queryByText('Covers the whole frame and cuts off whatever overflows.')).not.toBeInTheDocument();
    expect((await savedJoin(api)).fit).toBe('stretch');
  });
});

describe('Bar colour', () => {
  const choose = (name: string) => fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Fit' })).getByRole('radio', { name }));

  it('shows only while Fit is chosen', async () => {
    await showJoin();
    expect(screen.queryByLabelText('Bar colour')).not.toBeInTheDocument();
    choose('Fit');
    expect(screen.getByLabelText('Bar colour')).toHaveValue('#000000');
    choose('Blur');
    expect(screen.queryByLabelText('Bar colour')).not.toBeInTheDocument();
  });

  it('keeps the swatch and the hex box in step, and saves the colour', async () => {
    const api = await showJoin({ fit: 'contain' });
    fireEvent.change(screen.getByLabelText('Bar colour swatch'), { target: { value: '#ff8800' } });
    expect(screen.getByLabelText('Bar colour')).toHaveValue('#ff8800');
    fireEvent.change(screen.getByLabelText('Bar colour'), { target: { value: '#112233' } });
    expect(screen.getByLabelText('Bar colour swatch')).toHaveValue('#112233');
    expect(await savedJoin(api)).toMatchObject({ fit: 'contain', barColor: '#112233' });
  });

  it('refuses an invalid colour with a message and will not save it', async () => {
    await showJoin({ fit: 'contain' });
    fireEvent.change(screen.getByLabelText('Bar colour'), { target: { value: '#12' } });
    expect(screen.getByText('Use a colour like #1a2b3c')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save pipeline' })).toBeDisabled();
  });

  it('does not let an invalid colour typed under Fit block Save once another mode hides the field, and saves the last good colour', async () => {
    const api = await showJoin({ fit: 'contain' });
    fireEvent.change(screen.getByLabelText('Bar colour'), { target: { value: '#112233' } });
    fireEvent.change(screen.getByLabelText('Bar colour'), { target: { value: '#12' } });
    expect(screen.getByRole('button', { name: 'Save pipeline' })).toBeDisabled();
    choose('Blur');
    expect(await savedJoin(api)).toMatchObject({ fit: 'blur', barColor: '#112233' });
  });

  it('keeps the chosen colour when switching to another mode and back', async () => {
    const api = await showJoin({ fit: 'contain' });
    fireEvent.change(screen.getByLabelText('Bar colour'), { target: { value: '#abcdef' } });
    choose('Stretch');
    choose('Fit');
    expect(screen.getByLabelText('Bar colour')).toHaveValue('#abcdef');
    expect(await savedJoin(api)).toMatchObject({ barColor: '#abcdef' });
  });
});

describe('Summary line', () => {
  it('uses the button names and the size', async () => {
    await showJoin({ fit: 'contain', width: 1920, height: 1080 });
    expect(within(screen.getByRole('listitem', { name: 'Stage 2 Join in order' })).getByText('Fit to 1920×1080')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Stretch' }));
    expect(within(screen.getByRole('listitem', { name: 'Stage 2 Join in order' })).getByText('Stretch to 1920×1080')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Fill' }));
    expect(within(screen.getByRole('listitem', { name: 'Stage 2 Join in order' })).getByText('Fill to 1920×1080')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Blur' }));
    expect(within(screen.getByRole('listitem', { name: 'Stage 2 Join in order' })).getByText('Blur to 1920×1080')).toBeInTheDocument();
  });
});
