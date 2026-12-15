import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AppShell } from './AppShell';

describe('AppShell', () => {
  it('renders every slot', { tags: ['full'] }, () => {
    render(
      <AppShell
        sidebar={<p>side</p>}
        title={<h1>title</h1>}
        actions={<button type="button">act</button>}
        main={<p>main</p>}
        panel={<p>panel</p>}
      />,
    );
    for (const text of ['side', 'title', 'main', 'panel']) {
      expect(screen.getByText(text)).toBeInTheDocument();
    }
    expect(screen.getByRole('button', { name: 'act' })).toBeInTheDocument();
  });

  it('puts the title row above the sidebar and the main area', { tags: ['full'] }, () => {
    render(<AppShell sidebar={<p>side</p>} title={<h1>title</h1>} actions={<button type="button">act</button>} main={<p>main</p>} />);
    const heading = screen.getByRole('heading', { name: 'title' });
    const button = screen.getByRole('button', { name: 'act' });
    const side = screen.getByRole('complementary', { name: 'Collectors' });
    const row = heading.parentElement?.parentElement;
    expect(row).toContainElement(button);
    expect(row).not.toContainElement(side);
    expect(heading.compareDocumentPosition(side) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(row?.parentElement).toBe(side.parentElement?.parentElement);
  });

  it('has no title row without a title or actions', () => {
    render(<AppShell sidebar={<p>side</p>} main={<p>main</p>} />);
    expect(screen.queryByRole('heading')).toBeNull();
    expect(screen.getByRole('complementary').parentElement?.parentElement?.children).toHaveLength(1);
  });

  it('has two columns and no schedule section when there is no panel', () => {
    render(<AppShell sidebar={<p>side</p>} sidebarLabel="Batches" main={<p>main</p>} />);
    expect(screen.getByRole('complementary', { name: 'Batches' })).toHaveTextContent('side');
    expect(screen.getByRole('main')).toHaveTextContent('main');
    expect(screen.queryByRole('region', { name: 'Schedule' })).toBeNull();
  });
});
