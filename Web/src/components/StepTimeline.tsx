import { motion } from 'framer-motion';
import { CheckCircle2, Circle, Loader2, AlertCircle, Clock, Zap, Bot } from 'lucide-react';

export interface Step {
  index:        number;
  agent_id:     string;
  description:  string;
  status:       'pending' | 'running' | 'done' | 'error' | 'skipped';
  achievement?: string;
  count?:       number;
}

const AGENT_LABELS: Record<string, string> = {
  'resume-analyst-agent': 'Resume Agent',
  'job-finder-agent':     'Job Agent',
  'outreach-agent':       'Outreach Agent',
  'general_chat':         'AI Assistant',
};

function StepIcon({ status }: { status: Step['status'] }) {
  if (status === 'done')    return <CheckCircle2 size={13} className="text-emerald-400" />;
  if (status === 'running') return <Loader2      size={13} className="text-yellow-400 animate-spin" />;
  if (status === 'error')   return <AlertCircle  size={13} className="text-red-400" />;
  if (status === 'skipped') return <AlertCircle  size={13} className="text-slate-600" />;
  return <Circle size={13} className="text-slate-700" />;
}

export default function StepTimeline({ steps, intentSummary }: {
  steps: Step[];
  intentSummary?: string;
}) {
  const done  = steps.filter(s => s.status === 'done' || s.status === 'skipped').length;
  const total = steps.length;
  const pct   = total > 0 ? Math.round((done / total) * 100) : 0;
  const running = steps.find(s => s.status === 'running');

  return (
    <div className="mt-2 rounded-2xl border border-white/[0.07] bg-white/[0.03] overflow-hidden">
      {/* Header */}
      <div className="px-4 py-2.5 border-b border-white/[0.05] flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          <Bot size={11} className="text-cyan-400 flex-shrink-0" />
          <span className="text-[10px] text-slate-400 truncate">
            {running ? running.description : intentSummary || 'Processing...'}
          </span>
        </div>
        <span className="text-[10px] font-bold text-cyan-400 flex-shrink-0">{done}/{total}</span>
      </div>

      {/* Progress bar */}
      <div className="h-[2px] bg-white/5">
        <motion.div
          className="h-full bg-gradient-to-r from-cyan-500 to-blue-500"
          initial={{ width: 0 }}
          animate={{ width: `${pct}%` }}
          transition={{ duration: 0.5, ease: 'easeOut' }}
        />
      </div>

      {/* Step list */}
      <div className="p-3 space-y-[3px]">
        {steps.map((step, i) => (
          <motion.div
            key={step.index}
            initial={{ opacity: 0, x: -6 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ delay: i * 0.06 }}
            className={`flex items-start gap-2.5 px-2.5 py-1.5 rounded-xl transition-all
              ${step.status === 'running' ? 'bg-yellow-400/[0.06] border border-yellow-400/10' : ''}
              ${step.status === 'done'    ? 'opacity-60' : ''}
              ${step.status === 'pending' ? 'opacity-40' : ''}
            `}
          >
            <div className="mt-[1px] flex-shrink-0">
              <StepIcon status={step.status} />
            </div>
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-1.5">
                <span className={`text-[9px] font-semibold uppercase tracking-wider flex-shrink-0
                  ${step.status === 'running' ? 'text-yellow-400' : 'text-slate-600'}`}>
                  {AGENT_LABELS[step.agent_id] ?? step.agent_id}
                </span>
                <span className="text-[9px] text-slate-500 truncate">· {step.description}</span>
              </div>
              {step.achievement && (
                <motion.div
                  initial={{ opacity: 0, y: 2 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="mt-[2px] flex items-center gap-1"
                >
                  <Zap size={8} className="text-cyan-400/70 flex-shrink-0" />
                  <span className="text-[9px] text-cyan-400/70">
                    {step.achievement}{step.count != null ? ` · ${step.count}` : ''}
                  </span>
                </motion.div>
              )}
            </div>
            {step.status === 'pending' && (
              <Clock size={9} className="text-slate-700 flex-shrink-0 mt-[2px]" />
            )}
          </motion.div>
        ))}
      </div>
    </div>
  );
}
