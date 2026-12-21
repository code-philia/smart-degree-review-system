const fs = require('fs');
const path = require('path');
const sqlite3 = require('sqlite3').verbose();

const DEFAULT_DB_FILENAME = 'database.db';

let db = null;
let initPromise = null;
let currentDbPath = resolveDbPath(
  process.env.ARC_DB_FILE || process.env.DATABASE_FILE || DEFAULT_DB_FILENAME,
);

function resolveDbPath(inputPath = DEFAULT_DB_FILENAME) {
  const candidate = String(inputPath || DEFAULT_DB_FILENAME).trim() || DEFAULT_DB_FILENAME;
  return path.resolve(process.cwd(), candidate);
}

function ensureDbDirectory(filePath) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
}

function getDbPath() {
  return currentDbPath;
}

async function setDbPath(nextPath) {
  const resolvedPath = resolveDbPath(nextPath);
  if (resolvedPath === currentDbPath) {
    return currentDbPath;
  }

  await closeDb();
  currentDbPath = resolvedPath;
  return currentDbPath;
}

function getDb() {
  if (!db) {
    ensureDbDirectory(currentDbPath);
    db = new sqlite3.Database(currentDbPath);
    db.configure('busyTimeout', 15000);
  }
  return db;
}

function runStatement(database, sql) {
  return new Promise((resolve, reject) => {
    database.run(sql, (err) => {
      if (err) {
        reject(err);
        return;
      }
      resolve();
    });
  });
}

async function initializeDatabase(options = {}) {
  if (options.dbPath) {
    await setDbPath(options.dbPath);
  }
  if (options.reset) {
    await resetDatabaseFile();
  }
  if (initPromise) {
    return initPromise;
  }

  const database = getDb();
  initPromise = (async () => {
    await runStatement(database, 'PRAGMA foreign_keys = ON;');

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS auth_users (
        id TEXT PRIMARY KEY,
        username TEXT NOT NULL UNIQUE,
        display_name TEXT,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('STUDENT', 'SUPERVISOR', 'SCHOOL_ADMIN', 'COLLEGE_ADMIN')),
        college_id TEXT,
        supervisor_id TEXT,
        scope TEXT NOT NULL CHECK (scope IN ('COLLEGE', 'SCHOOL')),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
      );`,
    );

    const authUserColumns = await new Promise((resolve, reject) =>
      database.all('PRAGMA table_info(auth_users)', (error, rows) => error ? reject(error) : resolve(rows)));
    if (!authUserColumns.some((column) => column.name === 'display_name')) {
      await runStatement(database, 'ALTER TABLE auth_users ADD COLUMN display_name TEXT;');
    }
    if (!authUserColumns.some((column) => column.name === 'email')) {
      await runStatement(database, 'ALTER TABLE auth_users ADD COLUMN email TEXT;');
    }
    if (!authUserColumns.some((column) => column.name === 'default_locale')) {
      await runStatement(database, "ALTER TABLE auth_users ADD COLUMN default_locale TEXT CHECK (default_locale IN ('zh','en'));");
    }

    await runStatement(database, `CREATE TABLE IF NOT EXISTS auth_jaccount_states (
      state_hash TEXT PRIMARY KEY,
      expires_at TEXT NOT NULL
    );`);
    const campusStateColumns=await new Promise((resolve,reject)=>database.all('PRAGMA table_info(auth_jaccount_states)',(error,rows)=>error?reject(error):resolve(rows)));
    if(!campusStateColumns.some(column=>column.name==='return_path'))await runStatement(database,'ALTER TABLE auth_jaccount_states ADD COLUMN return_path TEXT;');

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS demo_seed_metadata (
        demo_key TEXT PRIMARY KEY,
        version TEXT NOT NULL,
        seeded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
      );`,
    );

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS auth_sessions (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
      );`,
    );

    await runStatement(database, `CREATE TABLE IF NOT EXISTS user_announcement_receipts (
      user_id TEXT NOT NULL,
      announcement_id TEXT NOT NULL,
      request_id TEXT NOT NULL,
      shown_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY (user_id, announcement_id),
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
    );`);

    await runStatement(database, `CREATE TABLE IF NOT EXISTS user_reference_settings (
      user_id TEXT NOT NULL,
      provider TEXT NOT NULL DEFAULT 'openalex' CHECK (provider IN ('openalex', 'serpapi')),
      encrypted_api_key TEXT NOT NULL,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY (user_id, provider),
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
    );`);

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS normative_rule_overrides (
        id TEXT PRIMARY KEY,
        scope_level TEXT NOT NULL CHECK (scope_level IN ('school', 'college')),
        college_id TEXT,
        rule_id TEXT NOT NULL,
        title TEXT NOT NULL,
        category TEXT NOT NULL,
        severity TEXT NOT NULL,
        enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
        match_params_json TEXT NOT NULL,
        prompt TEXT NOT NULL,
        updated_by TEXT NOT NULL,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (scope_level, college_id, rule_id)
      );`,
    );

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS normative_rule_drafts (
        id TEXT PRIMARY KEY,
        import_batch_id TEXT NOT NULL,
        scope_level TEXT NOT NULL CHECK (scope_level IN ('school', 'college')),
        college_id TEXT,
        rule_id TEXT NOT NULL,
        title TEXT NOT NULL,
        category TEXT NOT NULL,
        severity TEXT NOT NULL,
        enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
        message TEXT NOT NULL,
        params_json TEXT NOT NULL,
        updated_by TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (scope_level, college_id, rule_id)
      );`,
    );

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS normative_detection_tasks (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed')),
        source_type TEXT NOT NULL CHECK (source_type IN ('paste', 'file')),
        source_filename TEXT,
        original_text TEXT NOT NULL,
        rule_snapshot_json TEXT NOT NULL,
        issues_json TEXT NOT NULL,
        severity_counts_json TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
      );`,
    );

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS paper_lint_reports (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        source_filename TEXT NOT NULL,
        source_pdf_path TEXT NOT NULL,
        selected_rule_ids_json TEXT NOT NULL,
        result_json TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
      );`,
    );

    await runStatement(
      database,
      `CREATE INDEX IF NOT EXISTS idx_paper_lint_reports_user_created
       ON paper_lint_reports (user_id, created_at DESC);`,
    );

    const paperReportColumns = await new Promise((resolve, reject) =>
      database.all('PRAGMA table_info(paper_lint_reports)', (error, rows) => error ? reject(error) : resolve(rows)));
    if (!paperReportColumns.some(column => column.name === 'numeric_repeat_key')) {
      await runStatement(database, 'ALTER TABLE paper_lint_reports ADD COLUMN numeric_repeat_key TEXT;');
    }
    await runStatement(database, `CREATE INDEX IF NOT EXISTS idx_paper_lint_reports_numeric_repeat
      ON paper_lint_reports (user_id, numeric_repeat_key, created_at) WHERE numeric_repeat_key IS NOT NULL;`);

    // Reports predating the rollout must never block a new upload.
    if (!paperReportColumns.some(column => column.name === 'collect_dispositions')) {
      await runStatement(database, 'ALTER TABLE paper_lint_reports ADD COLUMN collect_dispositions INTEGER NOT NULL DEFAULT 0;');
    }
    await runStatement(database, `CREATE TABLE IF NOT EXISTS paper_lint_dispositions (
      report_id TEXT NOT NULL REFERENCES paper_lint_reports(id) ON DELETE CASCADE,
      rule_id TEXT NOT NULL, finding_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
      severity TEXT NOT NULL, page_number INTEGER,
      choice TEXT CHECK(choice IN ('modified','planned','retained','disputed','undecided')),
      reason TEXT, revision INTEGER NOT NULL DEFAULT 0, updated_at TEXT,
      origin_id TEXT NOT NULL,
      PRIMARY KEY(report_id,rule_id,finding_id)
    )`);
    await runStatement(database, `CREATE INDEX IF NOT EXISTS idx_disposition_origin
      ON paper_lint_dispositions (origin_id,rule_id,finding_id)`);
    await runStatement(database, `CREATE TABLE IF NOT EXISTS paper_lint_disposition_events (
      report_id TEXT NOT NULL, rule_id TEXT NOT NULL, finding_id TEXT NOT NULL,
      revision INTEGER NOT NULL, choice TEXT NOT NULL, reason TEXT, created_at TEXT NOT NULL,
      PRIMARY KEY(report_id,rule_id,finding_id,revision),
      FOREIGN KEY(report_id,rule_id,finding_id) REFERENCES paper_lint_dispositions(report_id,rule_id,finding_id) ON DELETE CASCADE
    )`);

    await runStatement(database, `CREATE TABLE IF NOT EXISTS supervision_report_resolutions (
      report_type TEXT NOT NULL CHECK (report_type IN ('paper_lint', 'normative', 'duplication', 'example')),
      report_id TEXT NOT NULL,
      resolved INTEGER NOT NULL CHECK (resolved IN (0, 1)),
      PRIMARY KEY (report_type, report_id)
    );`);

    await runStatement(database, `CREATE TABLE IF NOT EXISTS archive_scan_jobs (
      id TEXT PRIMARY KEY, created_by TEXT NOT NULL, selected_rule_ids_json TEXT NOT NULL,
      status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
      total_count INTEGER NOT NULL, completed_count INTEGER NOT NULL DEFAULT 0,
      failed_count INTEGER NOT NULL DEFAULT 0, inconclusive_count INTEGER NOT NULL DEFAULT 0,
      finding_count INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, finished_at TEXT,
      FOREIGN KEY (created_by) REFERENCES auth_users(id) ON DELETE RESTRICT
    );`);
    await runStatement(database, `CREATE UNIQUE INDEX IF NOT EXISTS idx_archive_scan_one_active
      ON archive_scan_jobs (status) WHERE status = 'running';`);
    await runStatement(database, `CREATE TABLE IF NOT EXISTS archive_scan_documents (
      id TEXT PRIMARY KEY, job_id TEXT NOT NULL, relative_path TEXT NOT NULL,
      filename TEXT NOT NULL, size_bytes INTEGER NOT NULL,
      status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
      finding_count INTEGER NOT NULL DEFAULT 0, rule_outcomes_json TEXT,
      result_json TEXT, error_message TEXT, finished_at TEXT,
      FOREIGN KEY (job_id) REFERENCES archive_scan_jobs(id) ON DELETE CASCADE,
      UNIQUE (job_id, relative_path)
    );`);
    await runStatement(database, `CREATE INDEX IF NOT EXISTS idx_archive_scan_documents_job
      ON archive_scan_documents (job_id, status, relative_path);`);

    await require('./repairSuggestionSchema').ensureArchiveRepairSchema(database);

    // Keep single-report suggestions separate from the archive cache. Archive
    // identities are job/document based, whereas uploaded-paper reports are
    // owned by a user and have report_id as their stable identity.
    await runStatement(database, `CREATE TABLE IF NOT EXISTS paper_lint_repair_suggestions (
      id TEXT PRIMARY KEY,
      report_id TEXT NOT NULL,
      user_id TEXT NOT NULL,
      document_sha256 TEXT NOT NULL,
      rule_id TEXT NOT NULL,
      finding_id TEXT NOT NULL,
      context_sha256 TEXT NOT NULL,
      generation INTEGER NOT NULL,
      status TEXT NOT NULL CHECK (status IN ('suggested', 'insufficient_context', 'evidence_conflict')),
      provider TEXT NOT NULL,
      model TEXT NOT NULL,
      model_version TEXT NOT NULL,
      prompt_version TEXT NOT NULL,
      response_json TEXT NOT NULL,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      FOREIGN KEY (report_id) REFERENCES paper_lint_reports(id) ON DELETE CASCADE,
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE,
      UNIQUE (report_id, rule_id, finding_id, context_sha256, model, model_version, prompt_version, generation)
    );`);
    await runStatement(database, `CREATE INDEX IF NOT EXISTS idx_paper_lint_repair_suggestions_finding
      ON paper_lint_repair_suggestions (report_id, rule_id, finding_id, created_at DESC);`);

    // Feedback is intentionally separate from reports and generated suggestions:
    // it can evolve independently and must not mutate the immutable audit data.
    await runStatement(database, `CREATE TABLE IF NOT EXISTS paper_lint_finding_feedback (
      id TEXT PRIMARY KEY,
      user_id TEXT NOT NULL,
      report_id TEXT NOT NULL,
      rule_id TEXT NOT NULL,
      finding_id TEXT NOT NULL,
      feedback_value TEXT NOT NULL CHECK (feedback_value IN ('positive', 'negative')),
      reason_code TEXT,
      reason_text TEXT,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE,
      FOREIGN KEY (report_id) REFERENCES paper_lint_reports(id) ON DELETE CASCADE,
      UNIQUE (user_id, report_id, rule_id, finding_id)
    );`);
    await runStatement(database, `CREATE INDEX IF NOT EXISTS idx_paper_lint_finding_feedback_report
      ON paper_lint_finding_feedback (report_id, rule_id, finding_id);`);
    await runStatement(database, `CREATE TABLE IF NOT EXISTS paper_lint_suggestion_feedback (
      id TEXT PRIMARY KEY,
      user_id TEXT NOT NULL,
      report_id TEXT NOT NULL,
      rule_id TEXT NOT NULL,
      finding_id TEXT NOT NULL,
      suggestion_id TEXT NOT NULL,
      generation INTEGER NOT NULL,
      feedback_value TEXT NOT NULL CHECK (feedback_value IN ('positive', 'negative')),
      reason_code TEXT,
      reason_text TEXT,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE,
      FOREIGN KEY (report_id) REFERENCES paper_lint_reports(id) ON DELETE CASCADE,
      FOREIGN KEY (suggestion_id) REFERENCES paper_lint_repair_suggestions(id) ON DELETE CASCADE,
      UNIQUE (user_id, suggestion_id)
    );`);
    await runStatement(database, `CREATE INDEX IF NOT EXISTS idx_paper_lint_suggestion_feedback_finding
      ON paper_lint_suggestion_feedback (report_id, rule_id, finding_id, generation);`);
    await runStatement(database, `CREATE TABLE IF NOT EXISTS system_feedback (
      id TEXT PRIMARY KEY,
      user_id TEXT NOT NULL,
      satisfaction_score INTEGER NOT NULL CHECK (satisfaction_score BETWEEN 1 AND 5),
      improvement_areas_json TEXT NOT NULL DEFAULT '[]',
      comment TEXT,
      request_id TEXT,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE,
      UNIQUE (user_id, request_id)
    );`);
    await runStatement(database, `CREATE INDEX IF NOT EXISTS idx_system_feedback_user_created
      ON system_feedback (user_id, created_at DESC);`);

    await runStatement(database, `CREATE TABLE IF NOT EXISTS paper_lint_jobs (
      id TEXT PRIMARY KEY, user_id TEXT NOT NULL, source_filename TEXT NOT NULL,
      source_pdf_path TEXT NOT NULL, selected_rule_ids_json TEXT NOT NULL,
      external_consent INTEGER NOT NULL DEFAULT 0,
      request_id TEXT,
      status TEXT NOT NULL CHECK (status IN ('pending','running','completed','failed')),
      attempts INTEGER NOT NULL DEFAULT 0, report_id TEXT, error_message TEXT, progress_json TEXT, cancelled_at TEXT,
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE,
      FOREIGN KEY (report_id) REFERENCES paper_lint_reports(id) ON DELETE SET NULL
    );`);
    const paperLintJobColumns = await new Promise((resolve, reject) =>
      database.all('PRAGMA table_info(paper_lint_jobs)', (error, rows) => error ? reject(error) : resolve(rows)));
    if (!paperLintJobColumns.some((column) => column.name === 'model_selection_json')) {
      await runStatement(database, 'ALTER TABLE paper_lint_jobs ADD COLUMN model_selection_json TEXT;');
    }
    if (!paperLintJobColumns.some((column) => column.name === 'cancelled_at')) {
      await runStatement(database, 'ALTER TABLE paper_lint_jobs ADD COLUMN cancelled_at TEXT;');
    }
    if (!paperLintJobColumns.some((column) => column.name === 'progress_json')) {
      await runStatement(database, 'ALTER TABLE paper_lint_jobs ADD COLUMN progress_json TEXT;');
    }
    if (!paperLintJobColumns.some((column) => column.name === 'reuse_json')) {
      await runStatement(database, 'ALTER TABLE paper_lint_jobs ADD COLUMN reuse_json TEXT;');
    }
    if (!paperLintJobColumns.some((column) => column.name === 'request_id')) {
      await runStatement(database, 'ALTER TABLE paper_lint_jobs ADD COLUMN request_id TEXT;');
    }
    // Existing jobs remain opted out: never send a backlog of old reports.
    if (!paperLintJobColumns.some((column) => column.name === 'notify_completion')) {
      await runStatement(database, 'ALTER TABLE paper_lint_jobs ADD COLUMN notify_completion INTEGER NOT NULL DEFAULT 0;');
    }
    if (!paperLintJobColumns.some((column) => column.name === 'started_at')) {
      await runStatement(database, 'ALTER TABLE paper_lint_jobs ADD COLUMN started_at TEXT;');
    }
    // Freeze the notification language at submission; legacy jobs use Chinese.
    if (!paperLintJobColumns.some((column) => column.name === 'notification_locale')) {
      await runStatement(database, "ALTER TABLE paper_lint_jobs ADD COLUMN notification_locale TEXT NOT NULL DEFAULT 'zh' CHECK (notification_locale IN ('zh','en'));");
    }
    // One durable cutover for the lifetime allowance; never reset on restart/deploy.
    await runStatement(database, `CREATE TABLE IF NOT EXISTS paper_lint_quota_policy (
      id INTEGER PRIMARY KEY CHECK (id=1), starts_at TEXT NOT NULL
    );`);
    await runStatement(database, `INSERT OR IGNORE INTO paper_lint_quota_policy(id,starts_at)
      VALUES (1,'${new Date().toISOString()}');`);
    await require('./creditMigration').initializeCreditSchema(database);
    await runStatement(database, `CREATE TABLE IF NOT EXISTS report_email_outbox (
      job_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, report_id TEXT NOT NULL,
      recipient TEXT, status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','sending','sent','blocked','failed','cancelled')),
      attempts INTEGER NOT NULL DEFAULT 0, next_attempt_at TEXT NOT NULL,
      lease_until TEXT, claim_token TEXT, error_code TEXT, sent_at TEXT,
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
      FOREIGN KEY (job_id) REFERENCES paper_lint_jobs(id) ON DELETE CASCADE,
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE,
      FOREIGN KEY (report_id) REFERENCES paper_lint_reports(id) ON DELETE CASCADE
    );`);
    await runStatement(database, `CREATE INDEX IF NOT EXISTS idx_report_email_pending
      ON report_email_outbox (status, next_attempt_at);`);
    await runStatement(database, `CREATE TABLE IF NOT EXISTS app_notification_config (
      id INTEGER PRIMARY KEY CHECK (id=1), starts_at TEXT NOT NULL
    );`);
    await runStatement(database, `INSERT OR IGNORE INTO app_notification_config(id,starts_at)
      VALUES (1,strftime('%Y-%m-%dT%H:%M:%fZ','now'));`);
    await runStatement(database, `CREATE TABLE IF NOT EXISTS user_notification_reads (
      user_id TEXT NOT NULL, notification_id TEXT NOT NULL, read_at TEXT NOT NULL,
      PRIMARY KEY (user_id,notification_id),
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
    );`);
    await runStatement(database, `CREATE UNIQUE INDEX IF NOT EXISTS idx_paper_lint_jobs_request
      ON paper_lint_jobs (user_id, request_id) WHERE request_id IS NOT NULL;`);
    await runStatement(database, `CREATE INDEX IF NOT EXISTS idx_paper_lint_jobs_status
      ON paper_lint_jobs (status, created_at);`);
    await runStatement(database, `CREATE INDEX IF NOT EXISTS idx_paper_lint_jobs_user_created
      ON paper_lint_jobs (user_id, created_at);`);
    await runStatement(database, `CREATE TABLE IF NOT EXISTS paper_lint_upload_leases (
      user_id TEXT PRIMARY KEY, token TEXT NOT NULL, source_filename TEXT NOT NULL, expires_at TEXT NOT NULL,
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
    );`);
    // Non-exclusive observations keep the UI informed without limiting local API clients.
    await runStatement(database, `CREATE TABLE IF NOT EXISTS paper_lint_observed_uploads (
      token TEXT PRIMARY KEY, user_id TEXT NOT NULL, source_filename TEXT NOT NULL, expires_at TEXT NOT NULL,
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
    );`);
    // Personal example-derived rules are deliberately isolated from normative rules.
    await runStatement(database, `CREATE TABLE IF NOT EXISTS example_rule_documents (
      id TEXT PRIMARY KEY, user_id TEXT NOT NULL, source_filename TEXT NOT NULL,
      source_pdf_path TEXT NOT NULL, annotations_json TEXT NOT NULL DEFAULT '[]',
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
    );`);
    await runStatement(database, `CREATE TABLE IF NOT EXISTS example_rule_definitions (
      id TEXT PRIMARY KEY, user_id TEXT NOT NULL, name TEXT NOT NULL, intent TEXT NOT NULL,
      status TEXT NOT NULL CHECK (status IN ('enabled', 'disabled')),
      version INTEGER NOT NULL, rule_json TEXT NOT NULL,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
    );`);
    await runStatement(database, `CREATE TABLE IF NOT EXISTS example_rule_versions (
      id TEXT PRIMARY KEY, rule_id TEXT NOT NULL, user_id TEXT NOT NULL, version INTEGER NOT NULL,
      rule_snapshot_json TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      UNIQUE (rule_id, version),
      FOREIGN KEY (rule_id) REFERENCES example_rule_definitions(id) ON DELETE CASCADE,
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
    );`);
    await runStatement(database, `CREATE TABLE IF NOT EXISTS example_rule_reports (
      id TEXT PRIMARY KEY, user_id TEXT NOT NULL, source_filename TEXT NOT NULL, source_pdf_path TEXT NOT NULL,
      rule_snapshots_json TEXT NOT NULL, result_json TEXT NOT NULL,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
    );`);
    await runStatement(database, `CREATE INDEX IF NOT EXISTS idx_example_rule_documents_user_created ON example_rule_documents (user_id, created_at DESC);`);
    await runStatement(database, `CREATE INDEX IF NOT EXISTS idx_example_rule_definitions_user_updated ON example_rule_definitions (user_id, updated_at DESC);`);
    await runStatement(database, `CREATE INDEX IF NOT EXISTS idx_example_rule_reports_user_created ON example_rule_reports (user_id, created_at DESC);`);

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS duplication_corpus_samples (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        subject TEXT NOT NULL,
        year INTEGER NOT NULL,
        content TEXT NOT NULL,
        source_type TEXT NOT NULL CHECK (source_type IN ('paste', 'file')),
        source_filename TEXT,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (created_by) REFERENCES auth_users(id) ON DELETE RESTRICT
      );`,
    );

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS duplication_detection_reports (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        source_type TEXT NOT NULL CHECK (source_type IN ('paste', 'file')),
        source_filename TEXT,
        original_text TEXT NOT NULL,
        total_similarity_rate REAL NOT NULL,
        writing_risk_score REAL NOT NULL,
        sample_count INTEGER NOT NULL,
        report_json TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
      );`,
    );

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS whole_polish_results (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        source_type TEXT NOT NULL CHECK (source_type IN ('paste', 'file')),
        source_filename TEXT,
        original_text TEXT NOT NULL,
        polished_text TEXT NOT NULL,
        level TEXT NOT NULL CHECK (level IN ('basic', 'standard', 'enhanced')),
        changes_json TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
      );`,
    );

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS local_polish_results (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        original_text TEXT NOT NULL,
        polished_text TEXT NOT NULL,
        level TEXT NOT NULL CHECK (level IN ('basic', 'standard', 'enhanced')),
        rule_version TEXT NOT NULL,
        changes_json TEXT NOT NULL,
        diff_segments_json TEXT NOT NULL,
        source_result_id TEXT,
        retry_of TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
      );`,
    );

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS innovation_assessment_snapshots (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        thesis_title TEXT NOT NULL,
        degree_type TEXT NOT NULL CHECK (degree_type IN ('doctoral', 'master')),
        primary_discipline TEXT NOT NULL,
        secondary_discipline TEXT NOT NULL,
        research_direction TEXT NOT NULL,
        input_snapshot_json TEXT NOT NULL,
        scoring_snapshot_json TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
      );`,
    );

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS ai_review_runs (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        thesis_title TEXT NOT NULL,
        template_id TEXT NOT NULL,
        source_type TEXT NOT NULL CHECK (source_type IN ('paste', 'file')),
        source_filename TEXT,
        original_text TEXT NOT NULL,
        section_snapshot_json TEXT NOT NULL,
        reference_count INTEGER NOT NULL,
        character_count INTEGER NOT NULL,
        normative_issues_json TEXT NOT NULL,
        score_items_json TEXT NOT NULL,
        total_score INTEGER NOT NULL,
        result_label TEXT NOT NULL,
        missing_sections_json TEXT NOT NULL,
        rubric_snapshot_json TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE
      );`,
    );

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS report_submissions (
        id TEXT PRIMARY KEY,
        batch_id TEXT NOT NULL,
        student_id TEXT NOT NULL,
        supervisor_id TEXT NOT NULL,
        source_type TEXT NOT NULL CHECK (source_type IN ('normative', 'duplication', 'innovation', 'ai_review')),
        report_id TEXT NOT NULL,
        status TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (student_id) REFERENCES auth_users(id) ON DELETE CASCADE,
        FOREIGN KEY (supervisor_id) REFERENCES auth_users(id) ON DELETE RESTRICT
      );`,
    );

    await runStatement(
      database,
      `UPDATE report_submissions
          SET status = status
        WHERE status IN ('submitted_pending_review', 'review_completed_feedback', 'student_viewed_feedback');`,
    );

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS supervisor_review_feedback (
        id TEXT PRIMARY KEY,
        submission_id TEXT NOT NULL UNIQUE,
        supervisor_id TEXT NOT NULL,
        annotations_json TEXT NOT NULL,
        overall_evaluation TEXT NOT NULL,
        improvement_suggestions TEXT,
        locked_at TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (submission_id) REFERENCES report_submissions(id) ON DELETE CASCADE,
        FOREIGN KEY (supervisor_id) REFERENCES auth_users(id) ON DELETE RESTRICT
      );`,
    );

    await runStatement(
      database,
      `CREATE TABLE IF NOT EXISTS in_app_todos (
        id TEXT PRIMARY KEY,
        submission_id TEXT NOT NULL,
        assignee_id TEXT NOT NULL,
        actor_id TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'done')),
        title TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (submission_id) REFERENCES report_submissions(id) ON DELETE CASCADE,
        FOREIGN KEY (assignee_id) REFERENCES auth_users(id) ON DELETE CASCADE,
        FOREIGN KEY (actor_id) REFERENCES auth_users(id) ON DELETE CASCADE
      );`,
    );

    return database;

    /**
     * Guide model instructions:
     * 1. Use CREATE TABLE IF NOT EXISTS to create new tables.
     * 2. When adding fields, use ALTER TABLE ... ADD COLUMN ... and guard it with existence checks or tolerant error handling.
     * 3. Keep schema evolution idempotent and centralized in this file.
     * 4. Reuse `db_runtime.js` for CRUD helpers and `test_harness.js` for test DB lifecycle instead of re-implementing one-off connection logic elsewhere.
     */
  })();

  try {
    await initPromise;
  } catch (error) {
    initPromise = null;
    throw error;
  }

  return database;
}

function closeDb() {
  if (!db) {
    initPromise = null;
    return Promise.resolve();
  }

  const currentDb = db;
  db = null;
  initPromise = null;
  return new Promise((resolve, reject) => {
    currentDb.close((err) => {
      if (err) {
        reject(err);
        return;
      }
      resolve();
    });
  });
}

async function removeDatabaseFile(targetPath = currentDbPath) {
  const resolvedPath = resolveDbPath(targetPath);
  if (resolvedPath === currentDbPath) {
    await closeDb();
  }
  if (fs.existsSync(resolvedPath)) {
    fs.rmSync(resolvedPath, { force: true });
  }
}

async function resetDatabaseFile(targetPath = currentDbPath) {
  await removeDatabaseFile(targetPath);
}

module.exports = {
  DEFAULT_DB_FILENAME,
  resolveDbPath,
  getDbPath,
  setDbPath,
  getDb,
  initializeDatabase,
  closeDb,
  removeDatabaseFile,
  resetDatabaseFile,
};
