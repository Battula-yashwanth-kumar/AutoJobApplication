import { Briefcase, Target, Send, Trophy, MessageSquare } from 'lucide-react';
import { motion } from 'framer-motion';

interface Job { status: string; }

interface Props {
  jobs: Job[];
  postsCount?: number;
}

export default function StatsBar({ jobs, postsCount = 0 }: Props) {
  const total     = jobs.length;
  const matched   = jobs.filter(j => j.status === 'not applied').length;
  const applied   = jobs.filter(j => j.status === 'applied').length;
  const interview = jobs.filter(j => j.status === 'interview').length;

  const stats = [
    { label: 'Total Jobs',     value: total,      icon: Briefcase,    color: 'from-cyan-400 to-cyan-600',    glow: 'rgba(34,211,238,0.15)' },
    { label: 'Matched',        value: matched,    icon: Target,       color: 'from-blue-400 to-blue-600',    glow: 'rgba(59,130,246,0.15)' },
    { label: 'Applied',        value: applied,    icon: Send,         color: 'from-emerald-400 to-emerald-600', glow: 'rgba(52,211,153,0.15)' },
    { label: 'Interviews',     value: interview,  icon: Trophy,       color: 'from-amber-400 to-amber-600',  glow: 'rgba(251,191,36,0.15)' },
    { label: 'Hiring Posts',   value: postsCount, icon: MessageSquare, color: 'from-violet-400 to-violet-600', glow: 'rgba(139,92,246,0.15)' },
  ];

  return (
    <div className="grid grid-cols-2 lg:grid-cols-5 gap-4 mb-8">
      {stats.map((s, i) => (
        <motion.div
          key={s.label}
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: i * 0.08 }}
          className="glass rounded-2xl p-5 flex items-center gap-4 hover:bg-white/[0.04] transition-all"
          style={{ boxShadow: `0 0 30px ${s.glow}` }}
        >
          <div className={`w-11 h-11 rounded-xl bg-gradient-to-br ${s.color} flex items-center justify-center text-white/90 shrink-0`}>
            <s.icon size={18} />
          </div>
          <div>
            <div className="text-2xl font-black tracking-tight">{s.value}</div>
            <div className="text-[10px] text-slate-500 uppercase tracking-widest font-semibold">{s.label}</div>
          </div>
        </motion.div>
      ))}
    </div>
  );
}
