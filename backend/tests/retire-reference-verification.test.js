import {beforeEach,afterEach,expect,it,vi} from 'vitest';
import {createRequire} from 'node:module';
import express from 'express';
import request from 'supertest';
const require=createRequire(import.meta.url),db=require('../src/database');
const id='reference_verification_check',active='keyword_count_check';
let harness,cookie;
beforeEach(async()=>{
 harness=db.createTestDatabaseHarness({label:'reference-retirement'});await harness.setup();
 await db.run("INSERT INTO auth_users(id,username,password_hash,role,scope) VALUES ('owner','owner','test','STUDENT','COLLEGE')");
 cookie='arc_session='+(await require('../src/auth/sessionService').createUserSession({id:'owner'})).sessionId;
});
afterEach(async()=>{vi.restoreAllMocks();await harness.cleanup();});
it('disables public catalogs and rejects stale requests before credential lookup or execution',async()=>{
 const policy=require('../../shared/paper-lint-rule-policy.mjs');expect(policy.isRetiredPaperLintRule(id)).toBe(true);
 expect(require('../rules/registry').getRuleDefinition(id)).not.toBeNull();
 expect(require('../rules/registry').getEnabledMvpRuleIds()).not.toContain(id);
 const service=require('../src/normative/reviewPilotPaperLintService');
 expect(()=>service.validateSelectedRuleIds({rules:[{rule_id:id,available:true}]},[id])).toThrow(/已下线/);
 const credentials=vi.spyOn(require('../src/auth/referenceSettingsService'),'getReferenceCredentials');
 await expect(require('../src/auth/referencePersonalAccess').requireReferenceRuleAccess('owner',[id])).rejects.toMatchObject({status:410,code:'RULE_RETIRED'});
 expect(credentials).not.toHaveBeenCalled();
 await expect(require('../src/auth/referencePersonalAccess').requireReferenceRuleAccess('owner',[active])).resolves.toBeUndefined();
});
it('closes authenticated key settings without changing saved encrypted credentials',async()=>{
 await db.run("INSERT INTO user_reference_settings(user_id,provider,encrypted_api_key) VALUES ('owner','openalex','unchanged-ciphertext')");
 const validate=vi.spyOn(require('../src/auth/referenceCredentialValidation'),'validateReferenceCredentials').mockResolvedValue();
 const app=express();app.use('/settings',require('../src/auth/referenceSettingsRoutes'));
 await request(app).get('/settings').expect(401);
 for(const method of ['get','put','delete']){
  let r=request(app)[method]('/settings').set('Cookie',cookie);
  if(method!=='get')r=r.set('Content-Type','application/json').send({expected_user_id:'owner',api_key:'unused-preview-key'});
  const result=await r.expect(410);expect(result.body.error_code).toBe('rule_retired');
 }
 expect(validate).not.toHaveBeenCalled();
 expect((await db.get("SELECT encrypted_api_key FROM user_reference_settings WHERE user_id='owner'")).encrypted_api_key).toBe('unchanged-ciphertext');
});
it.each(['completed','unsupported','error'])('hides %s archived reference results for owners, administrators and translation/export without rewriting saved rows',async status=>{
 const keep={rule_id:active,severity:'warning',execution_status:'completed',outcome:'issues_found',findings:[{finding_id:'keep',message:'保留的关键词问题'}]};
 const result={rule_runs:[{rule_id:id,execution_status:status,outcome:'inconclusive',message:'隐藏核验原因',findings:[{finding_id:'old',rule_id:id,message:'隐藏引用问题'}],params:{reference_verification:{entries:[{entry:{title:'隐藏元数据'},sources:[{provider:'openalex'}]}]}}},keep],finding_reviews:[{rule_id:id,reason:'隐藏复核原因'}],summary:{rule_count:2,finding_count:99,error_rule_count:1}};
 const raw=JSON.stringify(result);await db.run('INSERT INTO paper_lint_reports(id,user_id,source_filename,source_pdf_path,selected_rule_ids_json,result_json,created_at) VALUES (?,?,?,?,?,?,?)',['report','owner','paper.pdf','unused.pdf',JSON.stringify([id,active]),raw,'now']);
 const repo=require('../src/normative/paperLintReportRepository');
 const own=await repo.findPaperLintReportByIdForUser('report','owner');expect(own.result.rule_runs).toEqual([keep]);expect(own.selected_rule_ids).toEqual([active]);
 expect(own.summary).toMatchObject({rule_count:1,finding_count:1,error_rule_count:0,execution_warning_count:0});
 expect(own.result.finding_reviews).toEqual([]);
 const admin=await require('../src/supervision/supervisionRepository').reportDetail('report','paper_lint');expect(admin.report.result).toEqual(own.result);
 expect((await repo.listPaperLintReportsByUser('owner'))[0].summary).toEqual(own.summary);
 const texts=require('../src/normative/reportTranslationService').extractTexts(result,[]);expect(texts.join(' ')).not.toMatch(/隐藏/);
 expect(()=>require('../src/normative/reportExportService').validateExportModel({schema_version:1,reports:[{findings:[{rule_id:id}]}]},'report')).toThrow(/已下线/);
 expect((await db.get("SELECT result_json FROM paper_lint_reports WHERE id='report'")).result_json).toBe(raw);
});
it('hides retired finding and generation-failure feedback before supervisor pagination and summary counts',async()=>{
 await db.run('INSERT INTO paper_lint_reports(id,user_id,source_filename,source_pdf_path,selected_rule_ids_json,result_json,created_at) VALUES (?,?,?,?,?,?,?)',['report','owner','paper.pdf','unused.pdf','[]','{"rule_runs":[],"summary":{}}','now']);
 for(const [index,rule] of [id,'sjtu_rule_32','repair-generation:'+id,active].entries()){
  await db.run('INSERT INTO paper_lint_finding_feedback(id,user_id,report_id,rule_id,finding_id,feedback_value,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)',
   ['feedback-'+index,'owner','report',rule,'finding-'+index,'negative','2026-12-01T01:00:00Z','now']);
 }
 const repo=require('../src/supervision/supervisionRepository');
 const result=await repo.listFeedback({page_size:'1'});expect(result.total).toBe(1);expect(result.items).toHaveLength(1);expect(result.items[0].rule_id).toBe(active);
 expect(await repo.summary()).toMatchObject({feedback:1,negative_feedback:1});
 expect((await db.get('SELECT count(*) AS n FROM paper_lint_finding_feedback')).n).toBe(4);
});
