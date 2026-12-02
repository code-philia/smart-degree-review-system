const {unlimited_account_roles:roles}=require('../../../shared/paper-lint-credit-policy.json');

function unlimitedCreditUser(user){
  return Boolean(user)&&user.id===user.username&&Object.hasOwn(roles,user.id)&&user.role===roles[user.id];
}

// All identity values remain bound SQL parameters, never browser-provided flags.
const entries=Object.entries(roles);
const unlimitedCreditSql={
  sql:entries.length?`u.id=u.username AND (${entries.map(()=>'(u.id=? AND u.role=?)').join(' OR ')})`:'0',
  params:entries.flat(),
};
module.exports={unlimitedCreditUser,unlimitedCreditSql};
