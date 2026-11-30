import {deleteRepairGenerationFeedback,deleteSuggestionFeedback,fetchRepairGenerationFeedback,fetchSuggestionFeedback,saveRepairGenerationFeedback,saveSuggestionFeedback,type FindingFeedback} from './feedback';

export type RepairFeedbackTarget={reportId:string;ruleId:string;findingId:string;suggestionId?:string};
type Input={feedback_value:'positive'|'negative';reason_code?:string|null;reason_text?:string|null};
export function fetchRepairFeedback(target:RepairFeedbackTarget):Promise<FindingFeedback|null>{
 return target.suggestionId ? fetchSuggestionFeedback(target.reportId,target.suggestionId)
  : fetchRepairGenerationFeedback(target.reportId,target.ruleId,target.findingId);
}
export function saveRepairFeedback(target:RepairFeedbackTarget,input:Input):Promise<FindingFeedback>{
 return target.suggestionId ? saveSuggestionFeedback(target.reportId,target.suggestionId,input)
  : saveRepairGenerationFeedback(target.reportId,target.ruleId,target.findingId,input);
}
export function deleteRepairFeedback(target:RepairFeedbackTarget){
 return target.suggestionId ? deleteSuggestionFeedback(target.reportId,target.suggestionId)
  : deleteRepairGenerationFeedback(target.reportId,target.ruleId,target.findingId);
}
