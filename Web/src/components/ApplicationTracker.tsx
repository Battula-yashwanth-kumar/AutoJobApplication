import { useState, useEffect } from 'react';
import axios from 'axios';
import {
  RefreshCw, Play, Loader2,
  CheckCircle2, XCircle, Clock, SkipForward,
} from 'lucide-react';

interface Application {
  ats_type:  string;
  status:    'queued' | 'in_progress' | 'submitted' | 'failed' | 'skipped';
  attempts:  number;
  applied_at: string | null;
  error:     string | null;
  title:     string;
  company:   string;
  score:     number;
}

interface Stats {
  total:          number;
  queued:         number;
  in_progress:    number;
  submitted:      number;
  failed:         number;
  skipped:        number;
  submitted_today: number;
}

const STATUS_CFG = {
  submitted:   { label: 'Submitted',   color: 'text-green-400',  bg: 'bg-green-500/10',  icon: CheckCircle2 },
  queued:      { label: 'Queued',      color: 'text-cyan-400',   bg: 'bg-cyan-500/10',   icon: Clock },
  in_progress: { label: 'In Progress', color: 'text-yellow-400', bg: 'bg-yellow-500/10', icon: Loader2 },
  failed:      { label: 'Failed',      color: 'text-red-400',    bg: 'bg-red-500/10',    icon: XCircle },
  skipped:     { label: 'Skipped',     color: 'text-slate-400',  bg: 'bg-slate-500/10',  icon: SkipForward },
} as const;

const ATS_COLOR: Record<string, string> = {
  linkedin:        'text-blue-400',
  naukri:          'text-orange-400',
  workday:         'text-teal-400',
  greenhouse:      'text-green-400',
  lever:           'text-purple-400',
  icims:           'text-cyan-400',
  taleo:           'text-yellow-400',
  smartrecruiters: 'text-pink-400',
  ashby:           'text-indigo-400',
  indeed:          'text-blue-300',
  internshala:     'text-emerald-400',
  wellfound:       'text-rose-400',
  foundit:         'text-amber-400',
  shine:           'text-violet-400',
};

type FilterKey = 'all' | Application['status'];

export default function ApplicationTracker() {
  const [apps, setApps]               = useState<Application[]>([]);
  const [stats, setStats]             = useState<Stats | null>(null);
  const [filter, setFilter]           = useState<FilterKey>('all');
  const [loading, setLoading]         = useState(false);
  const [workerRunning, setWorkerRunning] = useState(false);

  const fetchAll = () => {
    setLoading(true);
    Promise.all([
      axios.get<Application[]>('http://localhost:8000/api/apply/queue'),
      axios.get<Stats>('http://localhost:8000/api/apply/stats'),
    ])
      .then(([qRes, sRes]) => { setApps(qRes.data); setStats(sRes.data); })
      .catch(() => {})
      .finally(() => setLoading(false));
  };

  useEffect(() => { fetchAll(); }, []);

  const runWorker = () => {
    setWorkerRunning(true);
    axios.post('http://localhost:8000/api/apply/run-worker')
      .then(() => setTimeout(fetchAll, 3000))
      .catch(() => {})
      .finally(() => setTimeout(() => setWorkerRunning(false), 2000));
  };

  const filtered = filter === 'all' ? apps : apps.filter(a => a.status === filter);

  const relTime = (iso: string | null) => {
    if (!iso) return '—';
    const mins = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
    if (mins < 1)  return 'just now';
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24)  return `${hrs}h ago`;
    return `${Math.floor(hrs / 24)}d ago`;
  };

  return (
    <div className="p-8 pb-20 max-w-7xl mx-auto">

      {/* Header */}
      <header className="mb-8 flex justify-between items-end">
        <div>
          <h1 className="text-4xl font-black tracking-tighter text-white mb-1">
            APP<span className="text-cyan-400">TRACKER</span>
          </h1>
          <p className="text-slate-500 font-mono text-[10px]">AUTO-APPLY STATUS — LIVE QUEUE</p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={runWorker}
            disabled={workerRunning}
            className={`flex items-center gap-2 text-[10px] uppercase tracking-widest font-bold px-4 py-2 rounded-xl transition-all border
              ${workerRunning
                ? 'border-yellow-500/30 text-yellow-400'
                : 'border-green-500/30 text-green-400 hover:bg-green-500/10'}`}
          >
            {workerRunning
              ? <Loader2 size={12} className="animate-spin" />
              : <Play size={12} />}
            {workerRunning ? 'Running…' : 'Run Worker'}
          </button>
          <button
            onClick={fetchAll}
            className={`flex items-center gap-2 text-[10px] uppercase tracking-widest font-bold px-4 py-2 rounded-xl transition-all
              ${loading ? 'text-slate-500' : 'text-cyan-400 hover:bg-cyan-500/10'}`}
          >
            <RefreshCw size={12} className={loading ? 'animate-spin' : ''} />
            {loading ? 'Loading…' : 'Refresh'}
          </button>
        </div>
      </header>

      {/* Stats */}
      {stats && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 mb-8">
          {[
            { label: 'Submitted Today', value: stats.submitted_today, color: 'text-green-400',  border: 'border-green-500/20' },
            { label: 'Total Submitted', value: stats.submitted,       color: 'text-cyan-400',   border: 'border-cyan-500/20' },
            { label: 'In Queue',        value: stats.queued,          color: 'text-yellow-400', border: 'border-yellow-500/20' },
            { label: 'Failed',          value: stats.failed,          color: 'text-red-400',    border: 'border-red-500/20' },
          ].map(s => (
            <div key={s.label} className={`glass-dark rounded-2xl p-5 border ${s.border}`}>
              <p className={`text-3xl font-black ${s.color}`}>{s.value}</p>
              <p className="text-slate-500 text-[10px] uppercase tracking-widest mt-1">{s.label}</p>
            </div>
          ))}
        </div>
      )}

      {/* Filter tabs */}
      <div className="flex gap-2 mb-4 flex-wrap">
        {(['all', 'submitted', 'queued', 'in_progress', 'failed', 'skipped'] as FilterKey[]).map(f => {
          const cfg = f !== 'all' ? STATUS_CFG[f] : null;
          const count = f === 'all' ? apps.length : apps.filter(a => a.status === f).length;
          return (
            <button
              key={f}
              onClick={() => setFilter(f)}
              className={`text-[10px] uppercase tracking-widest font-bold px-3 py-1.5 rounded-lg transition-all
                ${filter === f
                  ? `${cfg?.color ?? 'text-white'} ${cfg?.bg ?? 'bg-white/10'}`
                  : 'text-slate-500 hover:text-slate-300 hover:bg-white/5'}`}
            >
              {f === 'all' ? 'All' : cfg?.label} ({count})
            </button>
          );
        })}
      </div>

      {/* Table */}
      <div className="glass-dark rounded-2xl border border-white/5 overflow-hidden">
        {filtered.length === 0 ? (
          <p className="py-16 text-center text-slate-500 text-sm">
            {filter === 'all'
              ? 'No applications yet — run the worker to start.'
              : `No ${filter} applications.`}
          </p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-white/5">
                {['Job', 'Company', 'ATS', 'Status', 'Tries', 'Applied', 'Score'].map(h => (
                  <th key={h} className="text-left px-4 py-3 text-[10px] uppercase tracking-widest text-slate-500 font-bold">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {filtered.map((app, i) => {
                const cfg = STATUS_CFG[app.status] ?? STATUS_CFG.queued;
                const Icon = cfg.icon;
                return (
                  <tr
                    key={i}
                    title={app.error ?? ''}
                    className="border-b border-white/5 hover:bg-white/5 transition-colors"
                  >
                    <td className="px-4 py-3 font-medium text-slate-200 max-w-[200px] truncate">
                      {app.title || '—'}
                    </td>
                    <td className="px-4 py-3 text-slate-400 max-w-[140px] truncate">
                      {app.company || '—'}
                    </td>
                    <td className="px-4 py-3">
                      <span className={`text-[10px] font-bold uppercase ${ATS_COLOR[app.ats_type] ?? 'text-slate-400'}`}>
                        {app.ats_type}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <span className={`inline-flex items-center gap-1 text-[10px] font-bold uppercase px-2 py-1 rounded-md ${cfg.color} ${cfg.bg}`}>
                        <Icon size={10} className={app.status === 'in_progress' ? 'animate-spin' : ''} />
                        {cfg.label}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-slate-400 text-center">{app.attempts}</td>
                    <td className="px-4 py-3 text-slate-400 text-[11px]">{relTime(app.applied_at)}</td>
                    <td className="px-4 py-3">
                      <span className={`text-[11px] font-bold ${
                        app.score >= 80 ? 'text-green-400' :
                        app.score >= 60 ? 'text-yellow-400' : 'text-slate-400'
                      }`}>
                        {app.score ?? '—'}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {/* Failure details */}
      {filtered.some(a => a.status === 'failed' && a.error) && (
        <div className="mt-6 space-y-2">
          <p className="text-[10px] uppercase tracking-widest text-slate-500 font-bold">Failure Details</p>
          {filtered
            .filter(a => a.status === 'failed' && a.error)
            .map((app, i) => (
              <div key={i} className="glass-dark rounded-xl p-3 border border-red-500/10">
                <p className="text-[11px] font-semibold text-red-400">
                  {app.title} @ {app.company}
                </p>
                <p className="text-[11px] text-slate-400 mt-1 font-mono">{app.error}</p>
              </div>
            ))}
        </div>
      )}
    </div>
  );
}
