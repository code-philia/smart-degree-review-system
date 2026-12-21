const { createHash } = require('node:crypto');
const db = require('../database/db_runtime');
const presentation = import('../../../shared/paper-lint-presentation.mjs');
const { isRetiredPaperLintRule } = require('../../../shared/paper-lint-rule-policy.mjs');

const choices = ['modified', 'planned', 'retained', 'disputed', 'undecided'];
const enabled = () => process.env.PAPER_LINT_DISPOSITIONS_ENABLED !== '0';
const problem = (status, message) => Object.assign(new Error(message), { status });
const identity = (item) => JSON.stringify([item.rule_id, item.finding_id]);

async function eligible(result) {
  const { visiblePaperLintResult, referenceInfoFindings, numericDisplayFindings } = await presentation;
  const items = new Map();
  for (const run of visiblePaperLintResult(result)?.rule_runs || []) {
    if (
      run.rule_id === 'document_type_check' ||
      run.execution_status !== 'completed' ||
      run.outcome === 'passed' || run.outcome === 'not_applicable'
    )
      continue;
    const numeric = run.rule_id === 'abstract_numeric_consistency_check';
    const findings = numeric
      ? numericDisplayFindings(run)
      : run.rule_id === 'sjtu_rule_32'
        ? referenceInfoFindings(run)
        : run.findings || [];
    for (const f of findings) {
      if (
        typeof f.finding_id !== 'string' || !f.finding_id ||
        !f.message ||
        f.finding_id.startsWith('execution-warning:') ||
        f.reference_review === 'insufficient_evidence' ||
        f.reference_check?.category === 'unverified' ||
        (f.prompt_only && f.reference_review !== 'supported_suspicion') ||
        (numeric && f.severity === 'info')
      )
        continue;
      const item = {
        rule_id: run.rule_id,
        finding_id: f.finding_id,
        message: f.message,
        severity: run.rule_id === 'sjtu_rule_32' ? 'info' : f.severity || run.severity || 'info',
        page_number:
          run.rule_id === 'required_section_completeness_check'
            ? null
            : f.location?.page_number || f.anchors?.[0]?.location?.page_number || null,
      };
      items.set(identity(item), item);
    }
  }
  return items;
}

async function register(tx, id, userId, result) {
  const parent = result.incremental?.source_report_id;
  const prior = parent
    ? await tx.all(
        `SELECT d.* FROM paper_lint_dispositions d
    JOIN paper_lint_reports r ON d.report_id=r.id WHERE r.user_id=? AND r.id=?`,
        [userId, parent],
      )
    : [];
  const byKey = new Map(prior.map((row) => [identity(row), row]));
  for (const [key, item] of await eligible(result)) {
    const fingerprint = createHash('sha256').update(JSON.stringify(item)).digest('hex');
    const old = byKey.get(key);
    const same = old?.fingerprint === fingerprint;
    await tx.run(
      `INSERT INTO paper_lint_dispositions
      (report_id,rule_id,finding_id,fingerprint,severity,page_number,choice,reason,revision,updated_at,origin_id)
      VALUES (?,?,?,?,?,?,?,?,?,?,?)`,
      [
        id,
        item.rule_id,
        item.finding_id,
        fingerprint,
        item.severity,
        item.page_number,
        same ? old.choice : null,
        same ? old.reason : null,
        same ? old.revision : 0,
        same ? old.updated_at : null,
        same ? old.origin_id : id,
      ],
    );
  }
}

// Check only the newest valid report, even if it has zero actionable findings.
async function pending(userId, query = db) {
  if (!enabled()) return null;
  const row = await query.get(
    `SELECT r.id FROM paper_lint_reports r
    LEFT JOIN paper_lint_jobs j ON j.id=r.id
    WHERE r.user_id=? AND r.collect_dispositions=1 AND (j.id IS NULL OR j.status='completed')
    ORDER BY r.created_at DESC,r.rowid DESC LIMIT 1`,
    [userId],
  );
  if (!row) return null;
  const outstanding = await query.all(
    'SELECT DISTINCT rule_id FROM paper_lint_dispositions WHERE report_id=? AND choice IS NULL',
    [row.id],
  );
  return outstanding.some((v) => !isRetiredPaperLintRule(v.rule_id)) ? row.id : null;
}

async function requireAnswered(userId, tx) {
  const id = await pending(userId, tx);
  if (id)
    throw Object.assign(problem(409, '请先反馈上次检测的问题处理情况。'), {
      code: 'DISPOSITIONS_REQUIRED',
      pendingReportId: id,
    });
}

async function read(userId, id) {
  const row = await db.get(
    'SELECT source_filename,created_at,result_json FROM paper_lint_reports WHERE id=? AND user_id=? AND collect_dispositions=1',
    [id, userId],
  );
  if (!row || !enabled()) throw problem(404, '未找到可反馈的报告');
  const targets = await eligible(JSON.parse(row.result_json));
  const saved = await db.all(
    'SELECT rule_id,finding_id,choice,reason,revision FROM paper_lint_dispositions WHERE report_id=? ORDER BY rowid',
    [id],
  );
  return {
    report_id: id,
    filename: row.source_filename,
    created_at: row.created_at,
    items: saved.filter((v) => targets.has(identity(v))).map((v) => ({ ...targets.get(identity(v)), ...v })),
  };
}

async function save(userId, id, payload) {
  const { rule_id, finding_id, choice, revision, reason = '' } = payload || {};
  if (
    !enabled() ||
    typeof rule_id !== 'string' ||
    typeof finding_id !== 'string' ||
    isRetiredPaperLintRule(rule_id) ||
    !choices.includes(choice) ||
    !Number.isSafeInteger(revision) ||
    revision < 0 ||
    typeof reason !== 'string' ||
    reason.length > 300
  )
    throw problem(400, '请检查问题、处理选项或原因长度');
  const note = ['disputed', 'retained'].includes(choice) ? reason.trim() : '';
  return db.withTransaction(async (tx) => {
    const keys = [id, rule_id, finding_id];
    const item = await tx.get(
      `SELECT d.revision,d.choice,d.reason FROM paper_lint_dispositions d
      JOIN paper_lint_reports r ON d.report_id=r.id WHERE d.report_id=? AND d.rule_id=? AND d.finding_id=? AND r.user_id=?`,
      [...keys, userId],
    );
    if (!item) throw problem(404, '未找到可反馈的问题');
    if (item.choice === choice && (item.reason || '') === note) return item;
    if (item.revision !== revision) throw problem(409, '反馈已在其他页面更新，请刷新后重试');
    const now = new Date().toISOString();
    await tx.run(
      `UPDATE paper_lint_dispositions SET choice=?,reason=?,revision=revision+1,updated_at=?
      WHERE report_id=? AND rule_id=? AND finding_id=?`,
      [choice, note, now, ...keys],
    );
    await tx.run(
      'INSERT INTO paper_lint_disposition_events (report_id,rule_id,finding_id,revision,choice,reason,created_at) VALUES (?,?,?,?,?,?,?)',
      [...keys, revision + 1, choice, note, now],
    );
    return { choice, reason: note, revision: revision + 1 };
  });
}

async function overview(query) {
  // Count an unchanged finding once across supplemental runs, even after a revised answer.
  const where = [
    `NOT EXISTS (SELECT 1 FROM paper_lint_dispositions newer
    WHERE newer.origin_id=d.origin_id AND newer.rule_id=d.rule_id
      AND newer.finding_id=d.finding_id AND newer.rowid>d.rowid)`,
  ];
  const args = [];
  const filters = { rule: 'd.rule_id', severity: 'd.severity', status: "COALESCE(d.choice,'unanswered')" };
  for (const [name, field] of Object.entries(filters)) {
    if (query[name]) {
      where.push(field + '=?');
      args.push(String(query[name]));
    }
  }
  if (query.date) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(query.date)) throw problem(400, '日期格式错误');
    where.push("date(r.created_at,'+8 hours')=?");
    args.push(query.date);
  }
  if (query.reason) {
    where.push('instr(d.reason,?)>0');
    args.push(String(query.reason).slice(0, 80));
  }
  const page = Math.min(100000, Math.max(1, parseInt(query.page, 10) || 1));
  const from =
    ' FROM paper_lint_dispositions d JOIN paper_lint_reports r ON d.report_id=r.id WHERE ' +
    where.join(' AND ');
  const summary = await db.all(
    "SELECT d.rule_id, COALESCE(d.choice,'unanswered') AS status, count(*) AS count" +
      from +
      ' GROUP BY d.rule_id,d.choice',
    args,
  );
  const items = await db.all(
    `SELECT d.report_id,d.rule_id,d.finding_id,d.page_number,d.severity,d.choice,d.reason,
    d.updated_at,d.revision,r.created_at` +
      from +
      ' ORDER BY r.created_at DESC,d.rowid DESC LIMIT 25 OFFSET ?',
    [...args, (page - 1) * 25],
  );
  return { summary, items, page };
}

async function history(reportId, ruleId, findingId) {
  const row = await db.get(
    `SELECT r.result_json,d.origin_id FROM paper_lint_dispositions d
    JOIN paper_lint_reports r ON r.id=d.report_id WHERE d.report_id=? AND d.rule_id=? AND d.finding_id=?`,
    [reportId, ruleId, findingId],
  );
  if (!row) throw problem(404, '未找到问题');
  const finding = (await eligible(JSON.parse(row.result_json))).get(
    identity({ rule_id: ruleId, finding_id: findingId }),
  );
  const events = await db.all(
    `SELECT e.choice,e.reason,e.created_at FROM paper_lint_disposition_events e
    JOIN paper_lint_dispositions d USING(report_id,rule_id,finding_id)
    WHERE d.origin_id=? AND d.rule_id=? AND d.finding_id=? ORDER BY e.created_at DESC,e.rowid DESC`,
    [row.origin_id, ruleId, findingId],
  );
  return { message: finding?.message, events };
}

module.exports = { history, overview, enabled, register, pending, requireAnswered, read, save, choices };
