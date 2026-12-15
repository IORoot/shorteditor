import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AppShell } from './AppShell';

describe('AppShell', () => {
  it('renders every slot', { tags: ['full'] }, () => {
    render(
      <AppShell
        sidebar={<p>side</p>}
        actions={<button type="button">act</button>}
        main={<p>main</p>}
        panel={<p>panel</p>}
      />,
    );
    for (const text of ['side', 'main', 'panel']) {
      expect(screen.getByText(text)).toBeInTheDocument();
    }
    expect(screen.getByRole('button', { name: 'act' })).toBeInTheDocument();
  });

  it('puts the actions row above the sidebar and the main area', { tags: ['full'] }, () => {
    render(<AppShell sidebar={<p>side</p>} actions={<button type="button">act</button>} main={<p>main</p>} />);
    const button = screen.getByRole('button', { name: 'act' });
    const side = screen.getByRole('complementary', { name: 'Collectors' });
    const row = button.parentElement;
    expect(row).not.toContainElement(side);
    expect(button.compareDocumentPosition(side) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(row?.parentElement?.children).toHaveLength(2);
  });

  it('has no actions row and no heading without actions', () => {
    render(<AppShell sidebar={<p>side</p>} main={<p>main</p>} />);
    expect(screen.queryByRole('heading')).toBeNull();
    expect(screen.getByRole('complementary').parentElement?.children).toHaveLength(2);
  });

  it('has two columns and no schedule section when there is no panel', () => {
    render(<AppShell sidebar={<p>side</p>} sidebarLabel="Batches" main={<p>main</p>} />);
    expect(screen.getByRole('complementary', { name: 'Batches' })).toHaveTextContent('side');
    expect(screen.getByRole('main')).toHaveTextContent('main');
    expect(screen.queryByRole('region', { name: 'Schedule' })).toBeNull();
  });
});
