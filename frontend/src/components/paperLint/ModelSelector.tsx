import { useId } from 'react';
import { Check } from 'lucide-react';
import type { PaperLintModelOption, PaperLintModelProvider } from '../../api/paperLint';

export function ModelSelector({ value, options, disabled, onChange }: {
  value: PaperLintModelProvider;
  options: PaperLintModelOption[];
  disabled?: boolean;
  onChange: (value: PaperLintModelProvider) => void;
}) {
  const name = useId();
  const description = useId();
  return <section aria-label="检测模型" className="border-t border-slate-100 px-[18px] py-5 sm:px-6">
    <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between sm:gap-6">
      <div className="flex items-start gap-2.5">
        <span className="inline-flex size-6.5 shrink-0 items-center justify-center rounded-lg border border-brand-100 bg-brand-50 text-[11px] font-semibold tabular-nums text-brand-600">02</span>
        <div>
          <h2 className="text-sm font-semibold leading-6 text-slate-900">检测模型</h2>
          <p id={description} className="mt-1 text-xs leading-5 text-slate-500">本次检测及后续修复建议使用所选模型</p>
        </div>
      </div>
      <fieldset aria-label="选择检测模型" aria-describedby={description} disabled={disabled} className="grid min-w-0 grid-cols-2 gap-2.5 sm:w-72 sm:shrink-0">
        {(['campus', 'external'] as const).map(provider => {
          const available = options.some(option => option.provider === provider && option.available);
          const selected = value === provider;
          const label = provider === 'campus' ? '校内' : '校外';
          return <label key={provider} className={`relative flex min-h-12 items-center justify-between gap-2 rounded-xl border px-3 py-3 sm:px-4 transition-[border-color,background-color,box-shadow] duration-150 motion-reduce:transition-none ${selected
            ? 'border-brand-400 bg-brand-50/70 text-brand-700 shadow-[0_1px_3px_rgba(35,72,146,.06)]'
            : 'border-slate-200 bg-white text-slate-600'} ${disabled || !available ? 'cursor-default' : 'cursor-pointer hover:border-brand-300 hover:bg-brand-50/40'} has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-brand-500`}>
            <input className="sr-only" type="radio" name={name} aria-label={label} value={provider}
              checked={selected} disabled={disabled || !available} onChange={() => onChange(provider)} />
            <span className="flex min-w-0 items-baseline gap-1.5">
              <span className={`whitespace-nowrap text-sm font-semibold ${!available && !selected ? 'text-slate-400' : ''}`}>{label}</span>
              {!available && !selected ? <span className="whitespace-nowrap text-[10px] text-slate-400">暂不可用</span> : null}
            </span>
            <span aria-hidden="true" className={`flex size-4 shrink-0 items-center justify-center rounded-full border transition-colors duration-150 motion-reduce:transition-none ${selected ? 'border-brand-600 bg-brand-600 text-white' : 'border-slate-300'}`}>
              {selected ? <Check className="size-2.5" strokeWidth={3} /> : null}
            </span>
          </label>;
        })}
      </fieldset>
    </div>
  </section>;
}
