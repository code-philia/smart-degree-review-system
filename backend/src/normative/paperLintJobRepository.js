const { randomUUID } = require('crypto');
const fs = require('fs');
const path = require('path');
const { get, withTransaction } = require('../database/db_runtime');
const { estimateJobEta } = require('./paperLintEta');
const { notifyReportEmailReady } = require('../notifications/reportEmailWakeup');
const { quotaAdmission, quotaExceeded } = require('./paperLintQuota');
const { validatePdf } = require('./reviewPilotPaperLintService');
const { visiblePaperLintResult } = require('../../../shared/paper-lint-presentation.mjs');
const { isRetiredPaperLintRule } = require('../../../shared/paper-lint-rule-policy.mjs');
const { requireReferenceRuleAccess } = require('../auth/referencePersonalAccess');
const { accountAdmission, getAccountActivity, activityConflict } = require('./paperLintAccountActivity');
const { resolveModelSelection, jobModelSelection } = require('./paperLintModelProfiles');

async function requireTrustedBatchOwner(userId) {
  const owner = await get('SELECT role FROM auth_users WHERE id = ?', [userId]);
  if (!['SCHOOL_ADMIN', 'COLLEGE_ADMIN'].includes(owner?.role)) {
    throw Object.assign(new Error('仅管理员可启动后台批测任务'), { status: 403 });
  }
}

function jobsDirectory() {
  return path.resolve(process.env.PAPER_LINT_JOBS_DIR || path.join(process.cwd(), 'data', 'paper-lint-jobs'));
}

function publicJob(row) {
  if (!row) return null;
  return {
    job_id: row.id, status: row.cancelled_at ? 'cancelled' : row.status, report_id: row.report_id || null,
    error_message: row.error_message || null, created_at: row.created_at,
    updated_at: row.updated_at,
    user_id: row.user_id, source_filename: row.source_filename,
    selected_rule_ids: JSON.parse(row.selected_rule_ids_json || '[]').filter(id => !isRetiredPaperLintRule(id)),
    model_selection: jobModelSelection(row),
    queue_position: row.status === 'pending' && !row.cancelled_at ? Number(row.queue_position || 1) : 0,
    progress: row.progress_json ? (() => { try { return visiblePaperLintResult(JSON.parse(row.progress_json)); } catch { return null; } })() : null,
  };
}

async function createJob({ userId, sourceFilename, pdfBuffer, selectedRuleIds, externalProcessingConsent, requestId = null, reuse = null, notificationLocale = 'zh', notifyCompletion = true, trustedBatchMaxPdfBytes, uploadToken = null, modelSelection }) {
  if (selectedRuleIds.some(isRetiredPaperLintRule)) throw Object.assign(new Error('该审查规则已下线，请刷新报告后重试。'), { status: 410, code: 'RULE_RETIRED' });
  // Only this server-side argument can create durable operator options.
  const envelope = reuse ? { ...reuse } : {};
  delete envelope.operator_options;
  await requireReferenceRuleAccess(userId, selectedRuleIds.filter(ruleId => !envelope.result?.rule_runs?.some(run => run.rule_id === ruleId)));
  if (trustedBatchMaxPdfBytes !== undefined) {
    await requireTrustedBatchOwner(userId);
    validatePdf(pdfBuffer, trustedBatchMaxPdfBytes);
    envelope.operator_options = { trusted_batch_max_pdf_bytes: trustedBatchMaxPdfBytes, start_requested: false };
  }
  if (requestId) {
    const existing = await get('SELECT id FROM paper_lint_jobs WHERE user_id = ? AND request_id = ?', [userId, requestId]);
    if (existing) return existing.id;
  }
  const model = resolveModelSelection(modelSelection);
  const id = randomUUID();
  const directory = jobsDirectory();
  const pdfPath = path.join(directory, id + '.pdf');
  await fs.promises.mkdir(directory, { recursive: true, mode: 0o700 });
  await fs.promises.writeFile(pdfPath, pdfBuffer, { flag: 'wx', mode: 0o600 });
  try {
    const now = new Date().toISOString();
    const guard = quotaAdmission(userId, now, selectedRuleIds.filter(ruleId=>!envelope.result?.rule_runs?.some(run=>run.rule_id===ruleId)));
    const accountGuard = accountAdmission(userId, uploadToken);
    const inserted = await withTransaction(async tx => {
      // Recheck after transfer in case another job completed during the upload.
      if (uploadToken && !reuse) await require('./findingDispositions').requireAnswered(userId, tx);
      return tx.run(`INSERT INTO paper_lint_jobs (id,user_id,source_filename,source_pdf_path,selected_rule_ids_json,external_consent,request_id,status,attempts,created_at,updated_at,reuse_json,notification_locale,notify_completion,model_selection_json)
      SELECT ?,?,?,?,?,?,?,?,?,?,?,?,?,?,? WHERE (${guard.sql}) AND (${accountGuard.sql})`,
      [id, userId, sourceFilename, pdfPath, JSON.stringify(selectedRuleIds),
        externalProcessingConsent ? 1 : 0, requestId, 'pending', 0, now, now, Object.keys(envelope).length ? JSON.stringify(envelope) : null,
        notificationLocale === 'en' ? 'en' : 'zh', notifyCompletion === false ? 0 : 1, JSON.stringify(model), ...guard.params, ...accountGuard.params]);
    });
    if (!inserted.changes) {
      await fs.promises.rm(pdfPath, { force: true });
      if (requestId) {
        const existing = await get('SELECT id FROM paper_lint_jobs WHERE user_id = ? AND request_id = ?', [userId, requestId]);
        if (existing) return existing.id;
      }
      const activity = await getAccountActivity(userId);
      if (activity.limited && activity.busy) throw activityConflict(activity);
      throw await quotaExceeded(userId);
    }
  } catch (error) {
    await fs.promises.rm(pdfPath, { force: true });
    if (requestId && String(error?.message || '').includes('UNIQUE')) {
      const existing = await get('SELECT id FROM paper_lint_jobs WHERE user_id = ? AND request_id = ?', [userId, requestId]);
      if (existing) return existing.id;
    }
    throw error;
  }
  return id;
}

async function markTrustedBatchStarted(id, userId, envelope) {
  // Compare the validated envelope so concurrent starts cannot overwrite metadata.
  const started = { ...envelope, operator_options: { ...envelope.operator_options, start_requested: true } };
  const changed = await withTransaction(tx => tx.run("UPDATE paper_lint_jobs SET reuse_json = ?, updated_at = ? WHERE id = ? AND user_id = ? AND status = 'pending' AND cancelled_at IS NULL AND reuse_json = ?",
    [JSON.stringify(started), new Date().toISOString(), id, userId, JSON.stringify(envelope)]));
  return changed.changes > 0;
}

async function getJob(id) {
  return get('SELECT * FROM paper_lint_jobs WHERE id = ?', [id]);
}
async function getJobIdForRequest(userId, requestId) {
  return (await get('SELECT id FROM paper_lint_jobs WHERE user_id = ? AND request_id = ?', [userId, requestId]))?.id || null;
}

async function getJobForUser(id, userId) {
  const row = await get(`SELECT job.*, 1 + (SELECT count(*) FROM paper_lint_jobs other
    WHERE other.id != job.id AND other.cancelled_at IS NULL
      AND (other.status = 'running' OR (other.status = 'pending' AND other.rowid < job.rowid))) AS queue_position
    FROM paper_lint_jobs job WHERE job.id = ? AND job.user_id = ?`, [id, userId]);
  return row ? {...publicJob(row),eta:await estimateJobEta(row)} : null;
}

async function recoverJobs() {
  return withTransaction(async tx => {
    await tx.run("UPDATE paper_lint_jobs SET status = 'pending', updated_at = ? WHERE status = 'running'",
      [new Date().toISOString()]);
    return tx.all("SELECT id FROM paper_lint_jobs WHERE status = 'pending' ORDER BY rowid");
  });
}

async function claimJob(id) {
  const now=new Date().toISOString();
  const changed = await withTransaction(tx => tx.run("UPDATE paper_lint_jobs SET status = 'running', attempts = attempts + 1, updated_at = ?, started_at = ? WHERE id = ? AND status = 'pending'",
    [now,now,id]));
  return changed.changes > 0;
}

async function updateProgress(id, progress) {
  const progressJson = JSON.stringify(progress || null);
  await withTransaction(tx => tx.run("UPDATE paper_lint_jobs SET progress_json = ?, updated_at = ? WHERE id = ? AND status = 'running'",
    [progressJson, new Date().toISOString(), id]));
}

async function completeJob(id, reportId) {
  let notificationQueued=false;
  const completed=await withTransaction(async tx => {
    const now = new Date().toISOString();
    const changed = await tx.run("UPDATE paper_lint_jobs SET status = 'completed', report_id = ?, error_message = NULL, updated_at = ? WHERE id = ? AND status = 'running' AND cancelled_at IS NULL",
      [reportId, now, id]);
    if (!changed.changes) return false;
    const queued=await tx.run(`INSERT OR IGNORE INTO report_email_outbox
      (job_id,user_id,report_id,status,attempts,next_attempt_at,created_at,updated_at)
      SELECT id,user_id,report_id,'pending',0,?,?,? FROM paper_lint_jobs WHERE id=? AND notify_completion=1`, [now,now,now,id]);
    notificationQueued=queued.changes>0;
    return true;
  });
  if (notificationQueued) notifyReportEmailReady();
  return completed;
}

async function cancelJobForUser(id, userId) {
  // Serialize cancellation with other work on the shared connection so an
  // unrelated transaction cannot roll back an acknowledged cancellation.
  return withTransaction(async tx => {
    const now = new Date().toISOString();
    // Retain the existing terminal-state CHECK while recording cancellation explicitly.
    await tx.run("UPDATE paper_lint_jobs SET status = 'failed', cancelled_at = ?, error_message = NULL, updated_at = ? WHERE id = ? AND user_id = ? AND status IN ('pending','running')",
      [now, now, id, userId]);
    return tx.get('SELECT * FROM paper_lint_jobs WHERE id = ? AND user_id = ?', [id, userId]);
  });
}

async function failJob(id, message) {
  await withTransaction(tx => tx.run("UPDATE paper_lint_jobs SET status = 'failed', error_message = ?, updated_at = ? WHERE id = ? AND status = 'running'",
    [message, new Date().toISOString(), id]));
}

module.exports = { createJob, requireTrustedBatchOwner, markTrustedBatchStarted, getJob, getJobIdForRequest, getJobForUser, recoverJobs, claimJob, updateProgress, completeJob, cancelJobForUser, failJob, publicJob };
