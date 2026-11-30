import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const authMocks = vi.hoisted(() => ({
  logout: vi.fn(async () => undefined),
  user: {
    id: 'student-ui-001', username: 'student01', role: 'STUDENT' as const,
    collegeId: 'college-001', supervisorId: 'supervisor-001', scope: 'COLLEGE' as const,
    displayName: undefined as string | undefined,
  },
}));

vi.mock('../src/auth/AuthSessionProvider', () => ({
  useAuthSession: () => ({
    status: 'authenticated' as const,
    user: authMocks.user,
    logout: authMocks.logout,
  }),
}));

import AppShell from '../src/layout/AppShell';
import { setLocale } from '../src/i18n/locale';

function renderShell(path = '/paper-upload') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/paper-upload" element={<h1>PDF 检测内容</h1>} />
          <Route path="/reports" element={<h1>历史报告内容</h1>} />
          <Route path="/reports/pdf/:reportId" element={<h1>报告详情内容</h1>} />
        </Route>
        <Route path="/auth" element={<h1>登录页</h1>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('AppShell shadcn layout', () => {
  beforeEach(() => {
    authMocks.logout.mockClear();
    Object.assign(authMocks.user, { id: 'student-ui-001', username: 'student01', displayName: undefined });
  });

  it.each([
    ['/paper-upload', '论文上传'],
    ['/reports', '历史报告'],
    ['/reports/pdf/example', '历史报告'],
  ])('marks exactly one sidebar destination on %s', (path, selectedLabel) => {
    const { container } = renderShell(path);
    const links = [...container.querySelectorAll('[aria-label="主导航菜单"] a')];
    const active = links.filter(link => link.getAttribute('data-active') === 'true');
    expect(active).toHaveLength(1);
    expect(active[0]).toHaveTextContent(selectedLabel);
    expect(active[0]).toHaveAttribute('aria-current', 'page');
    expect(links.filter(link => link.getAttribute('aria-current') === 'page')).toEqual(active);
  });

  it('shows the campus name in the account button and menu without role or scope captions', async () => {
    Object.assign(authMocks.user, { id: 'jaccount:person-1', username: 'jaccount:campus-account', displayName: '张三' });
    const user = userEvent.setup();
    renderShell();
    const account = screen.getByRole('button', { name: /张三/ });
    expect(account).toHaveTextContent('张三');
    expect(account).not.toHaveTextContent('学生');
    expect(screen.queryByText('jaccount:campus-account')).not.toBeInTheDocument();
    await user.click(account);
    expect(screen.getByRole('menu')).toHaveTextContent('张三');
    expect(screen.getByRole('menu')).not.toHaveTextContent('学生');
    expect(screen.getByRole('menu')).not.toHaveTextContent('本人范围');
  });

  it('keeps role-aware navigation and supports the shadcn sidebar collapsed state', async () => {
    const user = userEvent.setup();
    const { container } = renderShell();

    expect(screen.getAllByRole('link', { name: '论文上传' })[0]).toHaveAttribute('href', '/paper-upload');
    expect(screen.getAllByRole('link', { name: '历史报告' })[0]).toHaveAttribute('href', '/reports');
    expect(screen.queryByRole('link', { name: '内置审查案例' })).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'PDF 检测内容' })).toBeInTheDocument();

    const trigger = screen.getByRole('button', { name: '切换主导航' });
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    await user.click(trigger);
    expect(container.querySelector('[data-slot="sidebar"]')).toHaveAttribute('data-state', 'collapsed');
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    await user.keyboard('{Control>}b{/Control}');
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
  });

  it('logs out from the shadcn account dropdown and returns to the login route', async () => {
    const user = userEvent.setup();
    renderShell();

    await user.click(screen.getByRole('button', { name: /student01/ }));
    await user.click(screen.getByRole('menuitem', { name: '退出登录' }));

    expect(authMocks.logout).toHaveBeenCalledOnce();
    expect(await screen.findByRole('heading', { name: '登录页' })).toBeInTheDocument();
  });
});


it('opens settings between notifications and feedback and returns keyboard focus to its trigger', async () => {
  const user = userEvent.setup();
  const { container } = renderShell();
  const topbar = container.querySelector('.app-topbar') as HTMLElement;
  const settings = within(topbar).getByRole('button', { name: '设置', exact: true });
  const notifications = within(topbar).getByRole('button', { name: /通知/ });
  const feedback = within(topbar).getByRole('button', { name: '使用反馈' });
  expect(notifications.compareDocumentPosition(settings) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(settings.compareDocumentPosition(feedback) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(settings).toHaveAttribute('aria-haspopup', 'dialog');
  settings.focus();
  await user.keyboard('{Enter}');
  expect(screen.getByRole('dialog', { name: '设置', exact: true })).toBeInTheDocument();
  expect(settings).toHaveAttribute('aria-expanded', 'true');
  await user.keyboard('{Escape}');
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  await waitFor(() => expect(settings).toHaveFocus());
  await user.click(screen.getByRole('button', { name: /student01/ }));
  expect(screen.queryByRole('menuitem', { name: '设置', exact: true })).not.toBeInTheDocument();
});

it('keeps the topbar settings trigger localized and restores focus after changing language', async () => {
  setLocale('zh');
  const user = userEvent.setup();
  try {
    const { container } = renderShell();
    const topbar = container.querySelector('.app-topbar') as HTMLElement;
    const settings = within(topbar).getByRole('button', { name: '设置', exact: true });
    await user.click(settings);
    await user.click(screen.getByRole('button', { name: 'English', exact: true }));
    expect(settings).toHaveAttribute('title', 'Settings');
    expect(settings).toHaveAttribute('aria-label', 'Settings');
    expect(screen.getByRole('dialog', { name: 'Settings', exact: true })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Done', exact: true }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    await waitFor(() => expect(settings).toHaveFocus());
    expect(within(topbar).getByRole('button', { name: /Notifications/ })).toBeInTheDocument();
    expect(within(topbar).getByRole('button', { name: 'Feedback', exact: true })).toBeInTheDocument();
  } finally { act(() => setLocale('zh')); }
});
