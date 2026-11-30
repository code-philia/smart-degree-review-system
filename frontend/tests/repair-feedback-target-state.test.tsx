import {act,renderHook,waitFor} from '@testing-library/react';
import {beforeEach,expect,it,vi} from 'vitest';
import {useRepairFeedback} from '../src/hooks/useRepairFeedback';

const api=vi.hoisted(()=>({fetchRepairFeedback:vi.fn(),saveRepairFeedback:vi.fn(),deleteRepairFeedback:vi.fn()}));
vi.mock('../src/api/repairFeedback',()=>api);
beforeEach(()=>{Object.values(api).forEach(fn=>fn.mockReset());api.fetchRepairFeedback.mockResolvedValue(null);});
const item={key:'finding',ruleRun:{rule_id:'sjtu_rule_24'},finding:{finding_id:'unused-157'}} as any;

it('keeps a late failure vote off a newer successful suggestion',async()=>{
 let resolveOld!:(value:any)=>void;
 api.saveRepairFeedback.mockReturnValueOnce(new Promise(resolve=>{resolveOld=resolve}));
 const {result,rerender}=renderHook(({suggestions,errors})=>useRepairFeedback({reportId:'report',findings:[item],suggestions,errors}),
  {initialProps:{suggestions:{} as any,errors:{finding:'generation failed'} as any}});
 await waitFor(()=>expect(api.fetchRepairFeedback).toHaveBeenCalledTimes(1));
 let pending!:Promise<void>;
 act(()=>{pending=result.current.onValue(item,'negative')});
 rerender({suggestions:{finding:{suggestion_id:'new-success'}},errors:{}});
 await waitFor(()=>expect(api.fetchRepairFeedback).toHaveBeenLastCalledWith(expect.objectContaining({suggestionId:'new-success'})));
 await act(async()=>{resolveOld({id:'old-failure-vote',feedback_value:'negative'});await pending});
 expect(result.current.suggestionFeedbackByFindingKey.finding).toBeNull();
 api.saveRepairFeedback.mockResolvedValueOnce({id:'new-vote',feedback_value:'positive'});
 await act(async()=>{await result.current.onValue(item,'positive')});
 expect(api.saveRepairFeedback).toHaveBeenLastCalledWith(expect.objectContaining({suggestionId:'new-success'}),{feedback_value:'positive'});
 expect(result.current.suggestionFeedbackByFindingKey.finding?.id).toBe('new-vote');
});

it('does not reuse a failure vote across reports with identical finding IDs',async()=>{
 api.saveRepairFeedback.mockResolvedValue({id:'first-vote',feedback_value:'negative'});
 const {result,rerender}=renderHook(({reportId})=>useRepairFeedback({reportId,findings:[item],suggestions:{},errors:{finding:'failed'}}),{initialProps:{reportId:'first-report'}});
 await act(async()=>{await result.current.onValue(item,'negative')});
 rerender({reportId:'second-report'});
 await waitFor(()=>expect(api.fetchRepairFeedback).toHaveBeenLastCalledWith(expect.objectContaining({reportId:'second-report'})));
 expect(result.current.suggestionFeedbackByFindingKey.finding?.id).not.toBe('first-vote');
});

it.each(['save','cancel'] as const)('keeps the completed %s result when a read started during the mutation arrives late',async mutation=>{
 const another={...item,key:'another',finding:{finding_id:'unused-158'}};
 let finishWrite!:(value:any)=>void;
 let finishRead!:(value:any)=>void;
 api.fetchRepairFeedback.mockResolvedValueOnce({id:'old-vote',feedback_value:'negative'});
 const {result,rerender}=renderHook(({findings,errors})=>useRepairFeedback({reportId:'report',findings,suggestions:{},errors}),
  {initialProps:{findings:[item],errors:{finding:'failed'} as Record<string,string>}});
 await waitFor(()=>expect(result.current.suggestionFeedbackByFindingKey.finding?.id).toBe('old-vote'));
 const write=new Promise(resolve=>{finishWrite=resolve});
 if(mutation==='save')api.saveRepairFeedback.mockReturnValueOnce(write);
 else api.deleteRepairFeedback.mockReturnValueOnce(write);
 let pending!:Promise<void>;
 act(()=>{pending=mutation==='save'?result.current.onValue(item,'positive'):result.current.onCancel(item)});
 api.fetchRepairFeedback.mockReturnValueOnce(new Promise(resolve=>{finishRead=resolve}));
 rerender({findings:[item,another],errors:{finding:'failed',another:'failed'}});
 await waitFor(()=>expect(api.fetchRepairFeedback).toHaveBeenCalledTimes(3));
 const saved=mutation==='save'?{id:'new-vote',feedback_value:'positive'}:null;
 await act(async()=>{finishWrite(saved);await pending});
 expect(result.current.suggestionFeedbackByFindingKey.finding).toEqual(saved);
 await act(async()=>{finishRead({id:'old-vote',feedback_value:'negative'});await Promise.resolve()});
 expect(result.current.suggestionFeedbackByFindingKey.finding).toEqual(saved);
});
