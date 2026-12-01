# Report unavailable recovery

The user approved the local preview at http://127.0.0.1:5185/reports/pdf/unavailable-preview and explicitly requested push and deployment to both existing environments.

For a report-detail API HTTP 404, show the approved white card, document icon, title “报告暂不可用”, copy “当前账号下找不到该报告，请从历史报告重新打开。”, primary “返回历史报告” link and secondary “上传论文” link. Match the preview styling. History uses the page's existing history destination; upload uses the current public upload route.

Classify by HTTP status, not error text. Preserve other errors, existing report rendering, authorization, storage, detection and session behavior. Provide an English translation through the existing translation registry. No backend/shared changes, new dependencies, data restoration or migrations.

Verify return links, 404 versus 401/403/500/network failures, valid reports and route changes. Review the complete change, then fast-forward remote main and deploy through the existing guarded publishers with health, asset and existing-data checks.
