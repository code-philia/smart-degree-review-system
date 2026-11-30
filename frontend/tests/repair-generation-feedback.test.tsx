import {render,screen} from '@testing-library/react';
import {useState} from 'react';
import userEvent from '@testing-library/user-event';
import {beforeEach,expect,it,vi} from 'vitest';
import {FindingsPane} from '../src/components/paperLint/FindingsPane';
import {deleteRepairFeedback,fetchRepairFeedback,saveRepairFeedback} from '../src/api/repairFeedback';

const api=vi.hoisted(()=>({fetchRepairGenerationFeedback:vi.fn(),saveRepairGenerationFeedback:vi.fn(),deleteRepairGenerationFeedback:vi.fn(),fetchSuggestionFeedback:vi.fn(),saveSuggestionFeedback:vi.fn(),deleteSuggestionFeedback:vi.fn()}));
vi.mock('../src/api/feedback',()=>api);
beforeEach(()=>{for(const fn of Object.values(api))fn.mockReset();
 api.saveRepairGenerationFeedback.mockImplementation(async(_report,_rule,_finding,input)=>({id:'failure-feedback',...input}));
 api.deleteRepairGenerationFeedback.mockResolvedValue(undefined);
});
const target={reportId:'report-1',ruleId:'sjtu_rule_24',findingId:'unused-157'};

it('uses the existing thumbs, reason form and cancellation when no AI suggestion was saved',async()=>{
 const user=userEvent.setup();const onFindingClick=vi.fn();
 const finding={finding_id:'unused-157',rule_id:'sjtu_rule_24',message:'参考文献 [157] 未在全文引用',suggestion:'请核对原文。'};
 const item={key:'unused-157',index:0,finding,ruleRun:{rule_id:'sjtu_rule_24',findings:[finding]}} as any;
 function Preview(){const[feedback,setFeedback]=useState<any>(null);return <FindingsPane
  findings={[item]} rules={[]} activeFindingKey={item.key} activeAnchorId={null}
  onFindingClick={onFindingClick} onAnchorClick={()=>{}} onGenerateRepairSuggestion={()=>{}}
  repairSuggestionErrorByFindingKey={{[item.key]:'修复建议模型返回了无效操作步骤'}}
  suggestionFeedbackByFindingKey={{[item.key]:feedback}}
  onSuggestionFeedback={async(_item,value)=>setFeedback(await saveRepairFeedback(target,{feedback_value:value}))}
  onSuggestionFeedbackReason={async(_item,code,text)=>setFeedback(await saveRepairFeedback(target,{feedback_value:'negative',reason_code:code,reason_text:text}))}
  onSuggestionFeedbackCancel={async()=>{await deleteRepairFeedback(target);setFeedback(null)}}/>}
 render(<Preview/>);
 expect(screen.getByText('这条修复建议是否有帮助？')).toBeInTheDocument();
 expect(screen.queryByRole('button',{name:'反馈生成问题'})).not.toBeInTheDocument();
 await user.click(screen.getByRole('button',{name:'需要改进'}));
 expect(api.saveRepairGenerationFeedback).toHaveBeenLastCalledWith('report-1','sjtu_rule_24','unused-157',{feedback_value:'negative'});
 await user.selectOptions(screen.getByRole('combobox',{name:'负面反馈原因'}),'not_directly_executable');
 await user.type(screen.getByRole('textbox',{name:'反馈补充说明'}),'没有生成建议');
 await user.click(screen.getByRole('button',{name:'提交反馈'}));
 expect(await screen.findByRole('heading',{name:'提交成功'})).toBeInTheDocument();
 expect(api.saveRepairGenerationFeedback).toHaveBeenLastCalledWith('report-1','sjtu_rule_24','unused-157',{
  feedback_value:'negative',reason_code:'not_directly_executable',reason_text:'没有生成建议'});
 await user.click(screen.getByRole('button',{name:'知道了'}));
 await user.click(screen.getByRole('button',{name:'取消评价'}));
 expect(api.deleteRepairGenerationFeedback).toHaveBeenCalledWith('report-1','sjtu_rule_24','unused-157');
 expect(screen.queryByRole('button',{name:'取消评价'})).not.toBeInTheDocument();
 expect(api.saveSuggestionFeedback).not.toHaveBeenCalled();expect(onFindingClick).not.toHaveBeenCalled();
});

it('reads failure votes separately and keeps successful feedback bound to its saved version',async()=>{
 await fetchRepairFeedback(target);
 expect(api.fetchRepairGenerationFeedback).toHaveBeenCalledWith('report-1','sjtu_rule_24','unused-157');
 const saved={...target,suggestionId:'saved-generation'};
 await fetchRepairFeedback(saved);await saveRepairFeedback(saved,{feedback_value:'positive'});await deleteRepairFeedback(saved);
 expect(api.fetchSuggestionFeedback).toHaveBeenCalledWith('report-1','saved-generation');
 expect(api.saveSuggestionFeedback).toHaveBeenCalledWith('report-1','saved-generation',{feedback_value:'positive'});
 expect(api.deleteSuggestionFeedback).toHaveBeenCalledWith('report-1','saved-generation');
});
