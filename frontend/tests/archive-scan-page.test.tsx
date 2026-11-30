import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthSessionProvider } from '../src/auth/AuthSessionProvider';
import ArchiveScanPage from '../src/pages/ArchiveScanPage';
import { fetchCurrentSession } from '../src/api/authSession';
import {
  fetchArchiveCatalog,
  fetchArchiveJob,
  fetchArchiveDocuments,
  fetchArchiveJobs,
  deleteArchiveJob,
  startArchiveJob,
} from '../src/api/archiveScans';
vi.mock('../src/api/authSession', async () => ({
  ...(await vi.importActual('../src/api/authSession')),
  fetchCurrentSession: vi.fn(),
}));
vi.mock('../src/api/archiveScans', () => ({
  fetchArchiveCatalog: vi.fn(),
  fetchArchiveJobs: vi.fn(),
  deleteArchiveJob: vi.fn(),
  startArchiveJob: vi.fn(),
  fetchArchiveJob: vi.fn(),
  fetchArchiveDocuments: vi.fn(),
}));
const rules = [18, 22, 24, 28].map((number) => ({
  rule_id: `sjtu_rule_${number}`,
  title: `规则 ${number}`,
  description: `检测规则 ${number}`,
  available: true,
}));
const admin = {
  id: 'admin',
  username: 'admin',
  role: 'SCHOOL_ADMIN',
  collegeId: null,
  supervisorId: null,
  scope: 'SCHOOL',
};
beforeEach(() => {
  vi.mocked(fetchCurrentSession).mockResolvedValue({ user: admin as never });
  vi.mocked(fetchArchiveCatalog).mockResolvedValue({ rules: rules as never, paper_count: 479 });
  vi.mocked(fetchArchiveJobs).mockResolvedValue({ jobs: [] });
  vi.mocked(deleteArchiveJob).mockResolvedValue(undefined);
  vi.mocked(startArchiveJob).mockResolvedValue({
    job: {
      id: 'job-1',
      total_count: 479,
      completed_count: 0,
      failed_count: 0,
      finding_count: 0,
      status: 'running',
      selected_rule_ids: ['sjtu_rule_18'],
    } as never,
  });
});
const savedJob = {
  id: 'saved',
  total_count: 1,
  completed_count: 1,
  failed_count: 0,
  inconclusive_count: 1,
  finding_count: 0,
  status: 'completed',
  selected_rule_ids: ['sjtu_rule_18', 'sjtu_rule_22'],
  created_at: '2026-09-26T00:00:00Z',
};
function renderPage() {
  return render(
    <MemoryRouter>
      <AuthSessionProvider>
        <ArchiveScanPage />
      </AuthSessionProvider>
    </MemoryRouter>,
  );
}
describe('archive scan page', () => {
  it('shows the expanded catalog and lets new and old rules share a batch', async () => {
    const expanded = [11, 13, 14, 15, 16, 18, 22, 24, 28, 29].map((number) => ({
      ...rules[0],
      rule_id: `sjtu_rule_${number}`,
      title: `规则 ${number}`,
    }));
    vi.mocked(fetchArchiveCatalog).mockResolvedValue({ rules: expanded as never, paper_count: 479 });
    renderPage();
    await screen.findByRole('checkbox', { name: '选择规则 11' });
    expect(screen.getByText('已开放规则').previousElementSibling).toHaveTextContent('10');
    expect(screen.getAllByRole('checkbox').map((element) => element.getAttribute('aria-label'))).toEqual([
      '选择规则 11',
      '选择规则 13',
      '选择规则 14',
      '选择规则 15',
      '选择规则 16',
      '选择规则 18',
      '选择规则 22',
      '选择规则 24',
      '选择规则 28',
      '选择规则 29',
    ]);
    await userEvent.click(screen.getByRole('checkbox', { name: '选择规则 29' }));
    await userEvent.click(screen.getByRole('checkbox', { name: '选择规则 18' }));
    await userEvent.click(screen.getByRole('button', { name: '扫描全部归档论文' }));
    await waitFor(() => expect(startArchiveJob).toHaveBeenCalledWith(['sjtu_rule_18', 'sjtu_rule_29']));
  });

  it('disables unavailable rules and excludes them from the available count', async () => {
    vi.mocked(fetchArchiveCatalog).mockResolvedValue({
      rules: [...rules, { ...rules[0], rule_id: 'sjtu_rule_13', title: '规则 13', available: false }] as never,
      paper_count: 479,
    });
    renderPage();
    expect(await screen.findByRole('checkbox', { name: '选择规则 13' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '仅运行规则 13' })).toBeDisabled();
    expect(screen.getByText('已开放规则').previousElementSibling).toHaveTextContent('4');
  });

  it('starts one rule from its card without selecting all rules', async () => {
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: '仅运行规则 18' }));
    await waitFor(() => expect(startArchiveJob).toHaveBeenCalledWith(['sjtu_rule_18']));
  });
  it('labels a paper inconclusive when a later selected rule cannot determine a result', async () => {
    vi.mocked(fetchArchiveJobs).mockResolvedValue({ jobs: [savedJob as never] });
    vi.mocked(fetchArchiveJob).mockResolvedValue({ job: savedJob as never });
    vi.mocked(fetchArchiveDocuments).mockResolvedValue({
      items: [
        {
          id: 'doc',
          job_id: 'saved',
          filename: '论文.pdf',
          relative_path: '硕士/论文.pdf',
          status: 'completed',
          finding_count: 0,
          rule_outcomes: { sjtu_rule_18: 'passed', sjtu_rule_22: 'inconclusive' },
        },
      ] as never,
      total: 1,
      page: 1,
      page_size: 25,
    });
    renderPage();
    expect(await screen.findByRole('link', { name: /论文.pdf/ })).toHaveTextContent('无法判定');
  });
  it('refreshes running job status while an older completed job is selected', async () => {
    const runningJob = { ...savedJob, id: 'running', status: 'running' };
    vi.mocked(fetchArchiveJobs)
      .mockResolvedValueOnce({ jobs: [savedJob, runningJob] as never })
      .mockResolvedValue({ jobs: [savedJob, { ...runningJob, status: 'completed' }] as never });
    vi.mocked(fetchArchiveJob).mockResolvedValue({ job: savedJob as never });
    vi.mocked(fetchArchiveDocuments).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 25 });
    renderPage();
    const button = await screen.findByRole('button', { name: '仅运行规则 18' });
    expect(button).toBeDisabled();
    await new Promise((resolve) => setTimeout(resolve, 3200));
    await waitFor(() => expect(button).toBeEnabled());
  }, 6500);
  it('clears an old rule filter when switching to a job that did not run that rule', async () => {
    const nextJob = { ...savedJob, id: 'next', selected_rule_ids: ['sjtu_rule_18'] };
    vi.mocked(fetchArchiveJobs).mockResolvedValue({ jobs: [savedJob, nextJob] as never });
    vi.mocked(fetchArchiveJob).mockImplementation(async (id) => ({
      job: (id === 'next' ? nextJob : savedJob) as never,
    }));
    vi.mocked(fetchArchiveDocuments).mockImplementation(async (id, params) => ({
      items:
        id === 'next' && params.rule_id === 'sjtu_rule_22'
          ? []
          : ([
              {
                id: 'doc',
                job_id: id,
                filename: '论文.pdf',
                relative_path: '论文.pdf',
                status: 'completed',
                finding_count: 0,
                rule_outcomes: { sjtu_rule_18: 'passed' },
              },
            ] as never),
      total: 1,
      page: 1,
      page_size: 25,
    }));
    renderPage();
    await screen.findByRole('link', { name: /论文.pdf/ });
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '按规则筛选' }), 'sjtu_rule_22');
    await userEvent.click(screen.getByRole('button', { name: /18 号规则/ }));
    await waitFor(() => expect(screen.getByRole('combobox', { name: '按规则筛选' })).toHaveValue(''));
    expect(await screen.findByRole('link', { name: /论文.pdf/ })).toBeInTheDocument();
  });
  it('confirms deletion of an older saved job and refreshes the list', async () => {
    const older = { ...savedJob, id: 'older', created_at: '2026-09-25T00:00:00Z' };
    vi.mocked(fetchArchiveJobs)
      .mockResolvedValueOnce({ jobs: [savedJob, older] as never })
      .mockResolvedValue({ jobs: [savedJob] as never });
    vi.mocked(fetchArchiveJob).mockResolvedValue({ job: savedJob as never });
    vi.mocked(fetchArchiveDocuments).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 25 });
    renderPage();
    const deleteButtons = await screen.findAllByRole('button', { name: /删除任务/ });
    expect(deleteButtons).toHaveLength(2);
    await userEvent.click(deleteButtons[1]);
    expect(await screen.findByRole('alertdialog')).toHaveTextContent('删除后无法恢复');
    await userEvent.click(screen.getByRole('button', { name: '取消' }));
    expect(deleteArchiveJob).not.toHaveBeenCalled();
    await userEvent.click(screen.getAllByRole('button', { name: /删除任务/ })[1]);
    await userEvent.click(screen.getByRole('button', { name: '确认删除' }));
    await waitFor(() => expect(deleteArchiveJob).toHaveBeenCalledWith('older'));
    await waitFor(() => expect(screen.getAllByRole('button', { name: /删除任务/ })).toHaveLength(1));
  });

  it('starts selected multiple rules as one job', async () => {
    renderPage();
    await userEvent.click(await screen.findByRole('checkbox', { name: '选择规则 18' }));
    await userEvent.click(screen.getByRole('checkbox', { name: '选择规则 22' }));
    await userEvent.click(screen.getByRole('button', { name: '扫描全部归档论文' }));
    await waitFor(() => expect(startArchiveJob).toHaveBeenCalledWith(['sjtu_rule_18', 'sjtu_rule_22']));
  });
});

describe('archive counts follow the selected rule', () => {
  it('shows the complete filtered total and restores all-rule counts when cleared', async () => {
    const job = { ...savedJob, finding_count: 90, inconclusive_count: 0 };
    vi.mocked(fetchArchiveJobs).mockResolvedValue({ jobs: [job as never] });
    vi.mocked(fetchArchiveJob).mockResolvedValue({ job: job as never });
    vi.mocked(fetchArchiveDocuments).mockImplementation(async (_id, params) => ({
      items: [
        {
          id: 'mixed',
          job_id: 'saved',
          filename: 'mixed.pdf',
          relative_path: 'mixed.pdf',
          status: 'completed',
          finding_count: params.rule_id ? 2 : 9,
          rule_outcomes: { sjtu_rule_18: 'issues_found', sjtu_rule_22: 'issues_found' },
        },
      ] as never,
      total: 30,
      page: 1,
      page_size: 25,
      finding_count: params.rule_id ? 12 : 90,
    }));
    renderPage();
    const row = await screen.findByRole('link', { name: /mixed.pdf/ });
    expect(row).toHaveTextContent('9 处问题');
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '按结果筛选' }), 'issues_found');
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '按规则筛选' }), 'sjtu_rule_18');
    await waitFor(() => expect(row).toHaveTextContent('2 处问题'));
    expect(screen.getByText('发现问题', { selector: 'p' }).previousElementSibling).toHaveTextContent('12');
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '按规则筛选' }), '');
    await waitFor(() => expect(row).toHaveTextContent('9 处问题'));
    expect(screen.getByText('发现问题', { selector: 'p' }).previousElementSibling).toHaveTextContent('90');
  });
  it('uses the selected rule outcome despite other inconclusive results', async () => {
    vi.mocked(fetchArchiveJobs).mockResolvedValue({ jobs: [savedJob as never] });
    vi.mocked(fetchArchiveJob).mockResolvedValue({ job: savedJob as never });
    vi.mocked(fetchArchiveDocuments).mockResolvedValue({
      items: [
        {
          id: 'mixed',
          job_id: 'saved',
          filename: 'passed.pdf',
          relative_path: 'passed.pdf',
          status: 'completed',
          finding_count: 0,
          rule_outcomes: { sjtu_rule_18: 'passed', sjtu_rule_22: 'inconclusive' },
        },
      ] as never,
      total: 1,
      page: 1,
      page_size: 25,
      finding_count: 0,
    } as never);
    renderPage();
    const row = await screen.findByRole('link', { name: /passed.pdf/ });
    expect(row).toHaveTextContent('无法判定');
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '按规则筛选' }), 'sjtu_rule_18');
    await waitFor(() => expect(row).toHaveTextContent('通过'));
    expect(row).not.toHaveTextContent('无法判定');
  });
});


it('displays a compiler archive NO_ALERT as no alarm with the matching filter', async () => {
  const ids=[31,32,33].map(number=>`sjtu_rule_${number}`);
  const job={...savedJob,id:'compiler-final',selected_rule_ids:ids,total_count:479,completed_count:479,inconclusive_count:0};
  vi.mocked(fetchArchiveCatalog).mockResolvedValue({rules:ids.map(rule_id=>({...rules[0],rule_id,title:rule_id})) as never,paper_count:479});
  vi.mocked(fetchArchiveJobs).mockResolvedValue({jobs:[job as never]});
  vi.mocked(fetchArchiveJob).mockResolvedValue({job:job as never});
  vi.mocked(fetchArchiveDocuments).mockResolvedValue({items:[{id:'no-alert',job_id:job.id,filename:'no-alert.pdf',relative_path:'no-alert.pdf',status:'completed',finding_count:0,rule_outcomes:Object.fromEntries(ids.map(id=>[id,'no_alert']))}] as never,total:479,page:1,page_size:25,finding_count:0});
  renderPage();
  const row=await screen.findByRole('link',{name:/no-alert.pdf/});
  expect(row).toHaveTextContent('未触发告警');
  expect(row).not.toHaveTextContent('通过');
  expect(screen.getByRole('option',{name:'未触发告警'})).toHaveValue('no_alert');
  expect(screen.queryByText('无法判定',{exact:true})).not.toBeInTheDocument();
});

it('shows one combined task and distinct-paper statistics separately from issue counts',async()=>{
 const job={...savedJob,id:'archive-479-combined',selected_rule_ids:['sjtu_rule_18','sjtu_rule_24'],source_job_ids:['one','two','three'],total_count:479,completed_count:479,finding_count:145,violating_paper_count:50,
 rule_statistics:[{rule_id:'sjtu_rule_18',finding_count:5,paper_count:4},{rule_id:'sjtu_rule_24',finding_count:140,paper_count:49}]};
 vi.mocked(fetchArchiveJobs).mockResolvedValue({jobs:[job as never]});
 vi.mocked(fetchArchiveJob).mockResolvedValue({job:job as never});
 vi.mocked(fetchArchiveDocuments).mockImplementation(async(_id,params)=>({items:[],total:479,page:1,page_size:25,finding_count:params.rule_id?5:145,violating_paper_count:params.rule_id?4:50}));
 renderPage();
 const table=await screen.findByRole('table',{name:'各规则违反论文数量'});
 expect(table).toHaveTextContent('违反该规则的论文数');
 expect(table).toHaveTextContent('49');expect(table).toHaveTextContent('140');
 expect(screen.queryByRole('button',{name:/删除任务 archive-479-combined/})).not.toBeInTheDocument();
 expect(screen.getByText('违反对应规则的论文').previousElementSibling).toHaveTextContent('50');
 await userEvent.selectOptions(screen.getByRole('combobox',{name:'按规则筛选'}),'sjtu_rule_18');
 await waitFor(()=>expect(screen.getByText('违反对应规则的论文').previousElementSibling).toHaveTextContent('4'));
});

it('hides retired catalog, history selections, statistics and outcome filters from a stale archive response',async()=>{
 const retired='sjtu_rule_32', active='sjtu_rule_18';
 const job={...savedJob,selected_rule_ids:[retired,active],source_job_ids:['one','two','three'],rule_statistics:[{rule_id:retired,finding_count:9,paper_count:1},{rule_id:active,finding_count:0,paper_count:0}]};
 vi.mocked(fetchArchiveCatalog).mockResolvedValue({rules:[...rules,{...rules[0],rule_id:retired,title:'隐藏的引用核验'}] as never,paper_count:479});
 vi.mocked(fetchArchiveJobs).mockResolvedValue({jobs:[job as never]});
 vi.mocked(fetchArchiveJob).mockResolvedValue({job:job as never});
 vi.mocked(fetchArchiveDocuments).mockResolvedValue({items:[{id:'only',job_id:'saved',filename:'only.pdf',relative_path:'only.pdf',status:'completed',finding_count:0,rule_outcomes:{sjtu_rule_32:'inconclusive',sjtu_rule_18:'passed'}}] as never,total:1,page:1,page_size:25,finding_count:0});
 renderPage();
 const row=await screen.findByRole('link',{name:/only.pdf/});
 expect(row).toHaveTextContent('通过');
 expect(row).not.toHaveTextContent('无法判定');
 expect(screen.queryByRole('checkbox',{name:'选择隐藏的引用核验'})).not.toBeInTheDocument();
 expect(screen.queryByRole('option',{name:'隐藏的引用核验'})).not.toBeInTheDocument();
 expect(screen.queryByText('sjtu_rule_32')).not.toBeInTheDocument();
 expect(screen.getByRole('table',{name:'各规则违反论文数量'})).not.toHaveTextContent('9');
 expect(screen.getAllByText(/1条规则 · 归档论文汇总/).length).toBeGreaterThan(0);
});

it('shows an archived task with no active rules neutrally without failure counts or a completion claim',async()=>{
 const job={...savedJob,status:'failed',selected_rule_ids:[],completed_count:0,failed_count:0};
 vi.mocked(fetchArchiveJobs).mockResolvedValue({jobs:[job as never]});
 vi.mocked(fetchArchiveJob).mockResolvedValue({job:job as never});
 vi.mocked(fetchArchiveDocuments).mockResolvedValue({items:[{id:'hidden',job_id:'saved',filename:'hidden.pdf',relative_path:'hidden.pdf',status:'hidden',finding_count:0,error_message:null,rule_outcomes:{}}] as never,total:1,page:1,page_size:25,finding_count:0});
 renderPage();
 const row=await screen.findByRole('link',{name:/hidden.pdf/});
 expect(row).toHaveTextContent('暂无可展示的检测结果。');
 expect(row).not.toHaveTextContent('检测失败');
 expect(screen.queryByText('任务中断')).not.toBeInTheDocument();
 expect(screen.queryByText('已完成',{selector:'p'})).not.toBeInTheDocument();
 expect(screen.queryByText('失败',{selector:'p'})).not.toBeInTheDocument();
 expect(screen.queryByRole('progressbar')).not.toBeInTheDocument();
 expect(screen.getByRole('button',{name:'删除任务 saved'})).toBeEnabled();
});

it('shows automatic diagnostic results even when all selected rules are retired',async()=>{
 const job={...savedJob,selected_rule_ids:[],has_visible_results:true,inconclusive_count:0,finding_count:1};
 vi.mocked(fetchArchiveJobs).mockResolvedValue({jobs:[job as never]});
 vi.mocked(fetchArchiveJob).mockResolvedValue({job:job as never});
 vi.mocked(fetchArchiveDocuments).mockResolvedValue({items:[{id:'automatic',job_id:'saved',filename:'automatic.pdf',relative_path:'automatic.pdf',status:'completed',finding_count:1,error_message:null,rule_outcomes:{required_section_completeness_check:'issues_found'}}] as never,total:1,page:1,page_size:25,finding_count:1});
 renderPage();
 expect(await screen.findByRole('link',{name:/automatic.pdf/})).toHaveTextContent('1 处问题');
 expect(screen.getAllByText(/自动检查结果/).length).toBeGreaterThan(0);
 expect(screen.queryByText('暂无可展示的检测规则')).not.toBeInTheDocument();
 expect(screen.getByText('发现问题',{selector:'p'}).previousElementSibling).toHaveTextContent('1');
 expect(screen.getByRole('progressbar')).toBeInTheDocument();
});
