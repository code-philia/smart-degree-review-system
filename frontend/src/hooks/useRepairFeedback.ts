import {useEffect,useRef,useState} from 'react';
import type {FindingFeedback} from '../api/feedback';
import type {RepairSuggestion} from '../api/repairSuggestions';
import type {PaperLintFindingItem} from '../components/paperLint/model';
import {deleteRepairFeedback,fetchRepairFeedback,saveRepairFeedback,type RepairFeedbackTarget} from '../api/repairFeedback';

type Descriptor={findingKey:string;key:string;target:RepairFeedbackTarget};
type Input={feedback_value:'positive'|'negative';reason_code?:string|null;reason_text?:string|null};
export function useRepairFeedback({reportId,findings,suggestions,errors}:{
 reportId?:string;findings:PaperLintFindingItem[];suggestions:Record<string,RepairSuggestion|undefined>;errors?:Record<string,string|undefined>;
}){
 const [byTarget,setByTarget]=useState<Record<string,FindingFeedback|null>>({});
 const revisions=useRef<Record<string,number>>({});
 const targets:Descriptor[]=reportId ? findings.flatMap(item=>{
  const suggestionId=suggestions[item.key]?.suggestion_id;
  if(!suggestionId&&!errors?.[item.key])return [];
  const target={reportId,ruleId:item.ruleRun.rule_id,findingId:item.finding.finding_id,suggestionId};
  return [{findingKey:item.key,key:JSON.stringify([reportId,target.ruleId,target.findingId,suggestionId||null]),target}];
 }) : [];
 const serializedTargets=JSON.stringify(targets);
 useEffect(()=>{
  let active=true;
  const current:Descriptor[]=JSON.parse(serializedTargets);
  for(const entry of current){
   const revision=revisions.current[entry.key]||0;
   void fetchRepairFeedback(entry.target).then(feedback=>{
    if(active&&(revisions.current[entry.key]||0)===revision)setByTarget(previous=>({...previous,[entry.key]:feedback}));
   }).catch(()=>{});
  }
  return()=>{active=false};
 },[serializedTargets]);
 function targetFor(item:PaperLintFindingItem){
  const entry=targets.find(candidate=>candidate.findingKey===item.key);
  if(!entry)throw new Error('请重新加载修复建议后提交反馈');
  return entry;
 }
 async function update(item:PaperLintFindingItem,input:Input){
  const entry=targetFor(item);const revision=(revisions.current[entry.key]||0)+1;revisions.current[entry.key]=revision;
  const feedback=await saveRepairFeedback(entry.target,input);
  if(revisions.current[entry.key]===revision){
   revisions.current[entry.key]=revision+1;
   setByTarget(previous=>({...previous,[entry.key]:feedback}));
  }
 }
 async function cancel(item:PaperLintFindingItem){
  const entry=targetFor(item);const revision=(revisions.current[entry.key]||0)+1;revisions.current[entry.key]=revision;
  await deleteRepairFeedback(entry.target);
  if(revisions.current[entry.key]===revision){
   revisions.current[entry.key]=revision+1;
   setByTarget(previous=>({...previous,[entry.key]:null}));
  }
 }
 return {suggestionFeedbackByFindingKey:Object.fromEntries(targets.map(entry=>[entry.findingKey,byTarget[entry.key]])),
  onValue:(item:PaperLintFindingItem,value:'positive'|'negative')=>update(item,{feedback_value:value}),
  onReason:(item:PaperLintFindingItem,code:string|null,text:string|null)=>update(item,{feedback_value:'negative',reason_code:code,reason_text:text}),
  onCancel:cancel};
}
