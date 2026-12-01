import { ArrowLeft, FileQuestion, FileUp } from 'lucide-react';
import { Card, LinkButton } from '../ui';
import { REVIEW_ROUTES } from '../../nav/reviewRoutes';

export default function ReportUnavailableState({ historyPath = REVIEW_ROUTES.history }: { historyPath?: string }) {
  return (
    <Card className="mx-auto w-full max-w-3xl px-6 py-12 text-center sm:px-10 sm:py-16">
      <div role="status" aria-labelledby="report-unavailable-title" className="flex flex-col items-center">
        <span className="mb-5 inline-flex size-12 items-center justify-center rounded-2xl border border-slate-200 bg-slate-50 text-slate-500">
          <FileQuestion className="size-6" strokeWidth={1.5} aria-hidden="true" />
        </span>
        <h1 id="report-unavailable-title" className="text-xl font-semibold tracking-tight text-slate-900">报告暂不可用</h1>
        <p className="mt-3 max-w-md text-sm leading-7 text-slate-500">当前账号下找不到该报告，请从历史报告重新打开。</p>
        <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
          <LinkButton to={historyPath}>
            <ArrowLeft className="size-4" aria-hidden="true" />返回历史报告
          </LinkButton>
          <LinkButton to={REVIEW_ROUTES.upload} variant="secondary">
            <FileUp className="size-4" aria-hidden="true" />上传论文
          </LinkButton>
        </div>
      </div>
    </Card>
  );
}
