const express = require('express');
const { requireAuth } = require('../auth/authMiddleware');
const defaultService = require('./reviewPilotPaperLintService');
const defaultExampleService = require('./paperLintExampleService');
const paperLintReportRepository = require('./paperLintReportRepository');
const paperLintDocumentMetrics = require('./paperLintDocumentMetrics');
const { sendPrivatePdf } = require('./privatePdfResponse');
const defaultJobService = require('./paperLintJobService');
const defaultCompilerService = require('./paperCompilerService');
const { getDailyQuota } = require('./paperLintQuota');
const { getAccountCredit } = require('./paperLintCredit');
const { getEnabledMvpRuleIds } = require('../../rules/registry');
const { requireReferenceRuleAccess } = require('../auth/referencePersonalAccess');
const dispositions = require('./findingDispositions');
const accountActivity = require('./paperLintAccountActivity');
const { resolveUploadModelSelection, listModelOptions, listReportModelOptions } = require('./paperLintModelProfiles');

const allowedRoles = ['STUDENT', 'SUPERVISOR', 'SCHOOL_ADMIN', 'COLLEGE_ADMIN'];
const managementRoles = ['SCHOOL_ADMIN', 'COLLEGE_ADMIN'];
const MVP_RULE_IDS = new Set(getEnabledMvpRuleIds());

function filterMvpCatalog(catalog) {
  return { ...catalog, rules: catalog.rules.filter((rule) => MVP_RULE_IDS.has(rule.rule_id)) };
}

function sendError(error, res, next) {
  if (error?.type === 'entity.too.large') {
    res.status(413).json({ code: 413, message: 'PDF 文件大小不能超过 50 MB' });
  } else if (error?.status) {
    // Exhausted lifetime allowances do not become available after a delay.
    if (error.quota && error.quota.used < error.quota.limit) {
      res.set('Retry-After', '30');
    }
    res.status(error.status).json({ code: error.status, message: error.message,
      ...(error.code === 'reference_key_required' ? { error_code: 'reference_key_required' } : {}),
      ...(error.code === 'MODEL_PROVIDER_UNAVAILABLE' ? { error_code: error.code } : {}),
      ...(error.pendingReportId ? { error_code: error.code, pending_report_id: error.pendingReportId } : {}),
      ...(error.activity ? { error_code: error.code, activity: error.activity } : {}),
      ...(error.quota ? { error_code: error.code, quota: error.quota } : {}), ...(error.credit ? {error_code:error.code,credit:error.credit}: {}) });
  } else {
    next(error);
  }
}

function createReviewPilotPaperLintRouter(service = defaultService, exampleService = defaultExampleService, jobService = defaultJobService, compilerService = defaultCompilerService) {
  const router = express.Router();
  router.get('/models', requireAuth({ allowedRoles }), (req, res) => {
    res.set('Cache-Control', 'private, no-store');
    res.json({ models: listModelOptions() });
  });

  router.get('/activity', requireAuth({ allowedRoles }), async (req, res, next) => {
    try { res.set('Cache-Control', 'private, no-store'); const activity = await accountActivity.getAccountActivity(req.user.id);
      const pending = !activity.busy && await dispositions.pending(req.user.id);
      res.json(pending ? { ...activity, pending_report_id: pending } : activity); }
    catch (error) { sendError(error, res, next); }
  });

  async function reserveUpload(req, res, next) {
    try {
      const reservation = await accountActivity.acquireUpload(req.user.id,
        req.get('x-paper-lint-request-id') || null, typeof req.query.filename === 'string' ? req.query.filename.slice(0, 255) : '论文.pdf');
      if (reservation.existingJobId) {
        req.resume();
        return res.status(202).json(await jobService.getForUser(reservation.existingJobId, req.user.id));
      }
      req.paperLintUploadToken = reservation.token;
      if (req.aborted || res.destroyed) {
        await accountActivity.releaseUpload(req.user.id, reservation.token);
        return;
      }
      if (reservation.token) {
        let released = false;
        const timer = setInterval(() => { void accountActivity.renewUpload(req.user.id, reservation.token).catch(() => {}); }, 30000);
        timer.unref();
        const release = () => {
          if (released) return;
          released = true; clearInterval(timer);
          void accountActivity.releaseUpload(req.user.id, reservation.token).catch(() => {});
        };
        req.once('aborted', release); res.once('finish', release); res.once('close', release);
      }
      next();
    } catch (error) { req.resume(); sendError(error, res, next); }
  }

  router.get('/control', requireAuth({ allowedRoles: managementRoles }), async (_req, res, next) => {
    try { res.json(await compilerService.runCompilerControl('status')); }
    catch (error) { sendError(error, res, next); }
  });
  router.put('/control/freeze', requireAuth({ allowedRoles: managementRoles }), express.json({ limit: '4kb' }), async (req, res, next) => {
    if (typeof req.body?.freeze !== 'boolean') return res.status(400).json({ code: 400, message: '冻结设置必须为布尔值' });
    try { return res.json(await compilerService.runCompilerControl(req.body.freeze ? 'freeze' : 'unfreeze')); }
    catch (error) { return sendError(error, res, next); }
  });
  router.get('/control/history', requireAuth({ allowedRoles: managementRoles }), async (_req, res, next) => {
    try { res.json(await compilerService.runCompilerControl('history')); }
    catch (error) { sendError(error, res, next); }
  });
  router.post('/control/rollback', requireAuth({ allowedRoles: managementRoles }), express.json({ limit: '4kb' }), async (req, res, next) => {
    if (typeof req.body?.version_id !== 'string' || !req.body.version_id.trim()) return res.status(400).json({ code: 400, message: '请选择有效历史版本' });
    try { return res.json(await compilerService.runCompilerControl('rollback', { version: req.body.version_id })); }
    catch (error) { return sendError(error, res, next); }
  });

  router.get('/examples', requireAuth({ allowedRoles }), async (_req, res, next) => {
    try {
      res.json(await exampleService.listPaperLintExamples());
    } catch (error) {
      sendError(error, res, next);
    }
  });

  router.get('/examples/:caseId/pdf', requireAuth({ allowedRoles }), async (req, res, next) => {
    try {
      const pdf = await exampleService.readPaperLintExamplePdf(req.params.caseId);
      res.set('Content-Type', 'application/pdf');
      res.set('Content-Disposition', 'inline; filename="built-in-review-case.pdf"');
      res.send(pdf.content);
    } catch (error) {
      sendError(error, res, next);
    }
  });

  router.get('/examples/:caseId', requireAuth({ allowedRoles }), async (req, res, next) => {
    try {
      res.json(await exampleService.getPaperLintExample(req.params.caseId));
    } catch (error) {
      sendError(error, res, next);
    }
  });

  router.get('/quota', requireAuth({ allowedRoles }), async (req, res, next) => {
    try {
      res.set('Cache-Control', 'private, no-store');
      return res.json(await getDailyQuota(req.user.id));
    } catch (error) { return sendError(error, res, next); }
  });

  router.get('/credit', requireAuth({allowedRoles}), async(req,res,next)=>{
    try{res.set('Cache-Control','private, no-store');return res.json(await getAccountCredit(req.user.id));}
    catch(error){return sendError(error,res,next);}
  });

  router.get('/rules', requireAuth({ allowedRoles }), async (_req, res, next) => {
    try {
      const catalog = await service.getPaperLintCatalog({ mvpOnly: false });
      res.json({ ...filterMvpCatalog(catalog), model_options: listModelOptions(), report_model_options: listReportModelOptions() });
    } catch (error) {
      sendError(error, res, next);
    }
  });

  router.get('/reports/:reportId/dispositions', requireAuth({ allowedRoles }), async (req, res, next) => {
    try {
      res.set('Cache-Control','private, no-store');
      res.json(await dispositions.read(req.user.id, req.params.reportId));
    } catch (error) { sendError(error, res, next); }
  });
  router.put('/reports/:reportId/dispositions', requireAuth({ allowedRoles }), express.json({ limit:'8kb' }), async (req, res, next) => {
    try {
      res.json(await dispositions.save(req.user.id, req.params.reportId, req.body));
    } catch (error) { sendError(error, res, next); }
  });

  router.get('/reports', requireAuth({ allowedRoles }), async (req, res, next) => {
    try {
      res.json({ records: await paperLintReportRepository.listPaperLintReportsByUser(req.user.id) });
    } catch (error) {
      sendError(error, res, next);
    }
  });

  router.delete('/reports', requireAuth({ allowedRoles }), express.json({ limit: '64kb' }), async (req, res, next) => {
    const ids = req.body?.report_ids;
    if (!Array.isArray(ids) || !ids.length || ids.some(id => typeof id !== 'string' || !id.trim())) {
      return res.status(400).json({ code: 400, message: '请选择需要删除的报告' });
    }
    try {
      const deletedIds = await paperLintReportRepository.deletePaperLintReportsForUser(ids, req.user.id);
      if (!deletedIds) return res.status(404).json({ code: 404, message: '所选报告不存在或不属于当前账号' });
      return res.json({ deleted_ids: deletedIds });
    } catch (error) { return sendError(error, res, next); }
  });

  router.delete('/reports/:reportId', requireAuth({ allowedRoles }), async (req, res, next) => {
    try {
      const deleted = await paperLintReportRepository.deletePaperLintReportForUser(req.params.reportId, req.user.id);
      if (!deleted) return res.status(404).json({ code: 404, message: '未找到该审查报告' });
      return res.json({ deleted_ids: [req.params.reportId] });
    } catch (error) { return sendError(error, res, next); }
  });

  router.post('/reports/:reportId/rerun', requireAuth({ allowedRoles }), express.json({ limit: '16kb' }), async (req, res, next) => {
    try {
      const ids = req.body?.selected_rule_ids;
      if (!Array.isArray(ids) || ids.length > MVP_RULE_IDS.size || ids.some(id => typeof id !== 'string' || !MVP_RULE_IDS.has(id))) {
        return res.status(400).json({ code: 400, message: '请选择有效的检测规则' });
      }
      const job = await jobService.enqueueIncremental({
        userId: req.user.id, reportId: req.params.reportId, selectedRuleIds: ids,
        externalProcessingConsent: true,
        requestId: typeof req.get('x-paper-lint-request-id') === 'string' ? req.get('x-paper-lint-request-id') : null,
        notificationLocale: req.get('x-paper-lint-notification-locale'),
      });
      return res.status(202).json(job);
    } catch (error) { sendError(error, res, next); }
  });

  router.get('/reports/:reportId/document-metrics', requireAuth({ allowedRoles }), async (req, res, next) => {
    try {
      const pdf = await paperLintReportRepository.getPaperLintReportPdfFile(req.params.reportId, req.user.id);
      if (!pdf) return res.status(404).json({ code: 404, message: '未找到该审查报告' });
      if (!pdf.path) return res.status(410).json({ code: 410, message: '该报告的原始 PDF 已不可用' });
      res.set('Cache-Control', 'private, no-store');
      return res.json(await paperLintDocumentMetrics.getPaperLintDocumentMetrics(pdf.path));
    } catch (error) {
      return sendError(error, res, next);
    }
  });

  router.get('/reports/:reportId/pdf', requireAuth({ allowedRoles }), async (req, res, next) => {
    try {
      const pdf = await paperLintReportRepository.getPaperLintReportPdfFile(req.params.reportId, req.user.id);
      if (!pdf) return res.status(404).json({ code: 404, message: '未找到该审查报告' });
      if (!pdf.path) return res.status(410).json({ code: 410, message: '该报告的原始 PDF 已不可用' });
      return sendPrivatePdf(req, res, pdf.path, pdf.source_filename, next);
    } catch (error) {
      return sendError(error, res, next);
    }
  });

  router.get('/reports/:reportId', requireAuth({ allowedRoles }), async (req, res, next) => {
    try {
      const report = await paperLintReportRepository.findPaperLintReportByIdForUser(req.params.reportId, req.user.id);
      if (!report) return res.status(404).json({ code: 404, message: '未找到该审查报告' });
      return res.json(report);
    } catch (error) {
      return sendError(error, res, next);
    }
  });

  router.get('/jobs/:jobId/pdf', requireAuth({ allowedRoles }), async (req, res, next) => {
    try {
      const pdf = await jobService.getPdfForUser(req.params.jobId, req.user.id);
      if (!pdf) return res.status(404).json({ code: 404, message: '未找到该检查任务' });
      if (!pdf.path) return res.status(410).json({ code: 410, message: '该任务的原始 PDF 已不可用' });
      return sendPrivatePdf(req, res, pdf.path, pdf.source_filename, next);
    } catch (error) { return sendError(error, res, next); }
  });

  router.get('/jobs/:jobId', requireAuth({ allowedRoles }), async (req, res, next) => {
    try {
      const job = await jobService.getForUser(req.params.jobId, req.user.id);
      if (!job) return res.status(404).json({ code: 404, message: '未找到该检查任务' });
      return res.json(job);
    } catch (error) {
      return sendError(error, res, next);
    }
  });
  router.post('/jobs/:jobId/start', requireAuth({ allowedRoles: managementRoles }), express.json({ limit: '4kb' }), async (req, res, next) => {
    if (!req.is('application/json') || !req.body || Array.isArray(req.body) || typeof req.body !== 'object' || Object.keys(req.body).length) {
      return res.status(400).json({ code: 400, message: '启动后台批测任务不接受输入参数' });
    }
    try {
      const job = await jobService.startTrustedForUser(req.params.jobId, req.user.id);
      if (!job) return res.status(404).json({ code: 404, message: '未找到该检查任务' });
      return res.status(202).json(job);
    } catch (error) { return sendError(error, res, next); }
  });
  router.post('/jobs/:jobId/cancel', requireAuth({ allowedRoles }), async (req, res, next) => {
    try {
      const job = await jobService.cancelForUser(req.params.jobId, req.user.id);
      if (!job) return res.status(404).json({ code: 404, message: '未找到该检查任务' });
      return res.json(job);
    } catch (error) { return sendError(error, res, next); }
  });
  router.post(
    '/run',
    requireAuth({ allowedRoles }),
    reserveUpload,
    express.raw({ type: 'application/pdf', limit: service.MAX_PDF_BYTES }),
    async (req, res, next) => {
      try {
        const selectedRuleIds = String(req.get('x-paper-lint-rule-ids') || '')
          .split(',')
          .map((value) => value.trim())
          .filter(Boolean);
        const unsupportedMvpRule = selectedRuleIds.find((ruleId) => !MVP_RULE_IDS.has(ruleId));
        if (unsupportedMvpRule) {
          return res.status(400).json({ code: 400, message: `MVP 暂不支持该审查规则：${unsupportedMvpRule}` });
        }
        const externalProcessingConsent = req.get('x-paper-lint-external-processing-consent') === 'confirmed';
        const modelSelection = resolveUploadModelSelection(req.get('x-paper-lint-model-provider') || undefined);
        service.validatePdf(req.body);
        await requireReferenceRuleAccess(req.user.id, selectedRuleIds);
        const normalizedRuleIds = await service.normalizeSelectedRuleIds(selectedRuleIds, externalProcessingConsent, modelSelection);
        const job = await jobService.enqueue({
          userId: req.user.id,
          sourceFilename: typeof req.query.filename === 'string' ? req.query.filename.slice(0, 255) : '论文.pdf',
          requestId: typeof req.get('x-paper-lint-request-id') === 'string' ? req.get('x-paper-lint-request-id') : null,
          pdfBuffer: req.body, selectedRuleIds: normalizedRuleIds, externalProcessingConsent, modelSelection,
          notificationLocale: req.get('x-paper-lint-notification-locale'),
          uploadToken: req.paperLintUploadToken,
        });
        return res.status(202).json(job);
      } catch (error) {
        sendError(error, res, next);
      }
    },
  );

  return router;
}

module.exports = createReviewPilotPaperLintRouter();
module.exports.createReviewPilotPaperLintRouter = createReviewPilotPaperLintRouter;
module.exports.filterMvpCatalog = filterMvpCatalog;
