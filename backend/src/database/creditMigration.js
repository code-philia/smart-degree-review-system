const fs=require('fs');
const path=require('path');

const exec=(db,sql)=>new Promise((resolve,reject)=>db.exec(sql,error=>error?reject(error):resolve()));
const get=(db,sql)=>new Promise((resolve,reject)=>db.get(sql,(error,row)=>error?reject(error):resolve(row)));
const all=(db,sql)=>new Promise((resolve,reject)=>db.all(sql,(error,rows)=>error?reject(error):resolve(rows)));

/** Change only the ceiling constraint; preserve every original column and value. */
async function initializeCreditSchema(db){
  const schema=fs.readFileSync(path.join(__dirname,'credit_schema.sql'),'utf8');
  await exec(db,'BEGIN IMMEDIATE;');
  try{
    const existing=await get(db,"SELECT sql FROM sqlite_master WHERE type='table' AND name='paper_lint_credit_accounts'");
    if(existing&&!existing.sql.includes('local_credit_usage_only')){
      const columns=await all(db,'PRAGMA table_info(paper_lint_credit_accounts)');
      if(columns.map(column=>column.name).join(',')!=='user_id,granted_nano,spent_nano,reserved_nano,created_at'){
        throw new Error('Unexpected credit account schema; refusing a lossy migration');
      }
      const create=schema.slice(0,schema.indexOf(');')+2)
        .replace('CREATE TABLE IF NOT EXISTS paper_lint_credit_accounts','CREATE TABLE paper_lint_credit_accounts_migrating');
      await exec(db,`DROP TRIGGER IF EXISTS paper_lint_credit_initial_grant;
        ${create}
        INSERT INTO paper_lint_credit_accounts_migrating(rowid,user_id,granted_nano,spent_nano,reserved_nano,created_at)
          SELECT rowid,user_id,granted_nano,spent_nano,reserved_nano,created_at FROM paper_lint_credit_accounts;
        DROP TABLE paper_lint_credit_accounts;
        ALTER TABLE paper_lint_credit_accounts_migrating RENAME TO paper_lint_credit_accounts;`);
    }
    await exec(db,schema);
    await exec(db,'COMMIT;');
  }catch(error){
    await exec(db,'ROLLBACK;');
    throw error;
  }
}
module.exports={initializeCreditSchema};
