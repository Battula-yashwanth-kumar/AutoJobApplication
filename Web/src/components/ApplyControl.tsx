import { useState, useEffect, useCallback } from 'react';
import { Play, RefreshCw, Loader2, CheckCircle, XCircle } from 'lucide-react';

const API = 'http://localhost:8000';

interface Counts { [ats: string]: number }
interface WorkerState {
  running: boolean;
  started_at?: string;
  last_result?: { applied: number; skipped: number; failed: number; total: number };
  error?: string;
}

// ── Platform definitions ──────────────────────────────────────────────────────

const EASY_APPLY_PLATFORMS = [
  { id: 'linkedin', label: 'LinkedIn Easy Apply',  color: 'from-blue-500 to-blue-700',    dot: '#0A66C2' },
  { id: 'naukri',   label: 'Naukri Quick Apply',   color: 'from-purple-500 to-purple-700', dot: '#4F46E5' },
];

const ATS_PLATFORMS = [
  { id: 'indeed',     label: 'Indeed',     color: 'from-sky-500 to-sky-700',    dot: '#003A9B' },
  { id: 'foundit',    label: 'Foundit',    color: 'from-orange-500 to-orange-700', dot: '#FF5B00' },
  { id: 'hirist',     label: 'Hirist',     color: 'from-teal-500 to-teal-700',   dot: '#00BFA5' },
  { id: 'wellfound',  label: 'Wellfound',  color: 'from-emerald-500 to-emerald-700', dot: '#16A34A' },
  { id: 'workday',    label: 'Workday',    color: 'from-red-500 to-red-700',     dot: '#CC0000' },
  { id: 'greenhouse', label: 'Greenhouse', color: 'from-green-500 to-green-700', dot: '#24A47F' },
  { id: 'lever',      label: 'Lever',      color: 'from-indigo-500 to-indigo-700', dot: '#635BFF' },
];

// ── Platform card ─────────────────────────────────────────────────────────────

function PlatformCard({
  id, label, color,
  count, state,
  onTrigger,
}: {
  id: string; label: string; color: string;
  count: number; state: WorkerState | undefined;
  onTrigger: (id: string) => void;
}) {
  const running = state?.running ?? false;
  const result  = state?.last_result;
  const err     = state?.error;

  return (
    <div className="glass-dark border border-white/10 rounded-2xl p-5 flex flex-col gap-3">
      {/* Header */}
      <div className="flex items-center justify-between">
        <span className="text-sm font-semibold text-slate-200">{label}</span>
        <span className={`text-xs font-bold px-2.5 py-1 rounded-full bg-gradient-to-r ${color} text-white`}>
          {count} queued
        </span>
      </div>

      {/* Result badge */}
      {result && !running && (
        <div className="flex gap-2 text-xs flex-wrap">
          <span className="text-emerald-400 flex items-center gap-1">
            <CheckCircle size={12} /> {result.applied} applied
          </span>
          <span className="text-yellow-400">{result.skipped} skipped</span>
          {result.failed > 0 && (
            <span className="text-red-400 flex items-center gap-1">
              <XCircle size={12} /> {result.failed} failed
            </span>
          )}
        </div>
      )}
      {err && !running && (
        <p className="text-xs text-red-400 truncate" title={err}>{err}</p>
      )}

      {/* Trigger button */}
      <button
        onClick={() => onTrigger(id)}
        disabled={running || count === 0}
        className={`w-full flex items-center justify-center gap-2 py-2 rounded-xl text-sm font-semibold
          transition-all duration-200
          ${running
            ? 'bg-white/5 text-slate-400 cursor-not-allowed'
            : count === 0
              ? 'bg-white/5 text-slate-600 cursor-not-allowed'
              : `bg-gradient-to-r ${color} text-white hover:opacity-90 active:scale-95 shadow-lg`
          }`}
      >
        {running ? (
          <><Loader2 size={14} className="animate-spin" /> Running…</>
        ) : (
          <><Play size={14} /> Start Apply</>
        )}
      </button>
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function ApplyControl() {
  const [counts,  setCounts]  = useState<Counts>({});
  const [states,  setStates]  = useState<{ [k: string]: WorkerState }>({});
  const [loading, setLoading] = useState(false);
  const [total,   setTotal]   = useState(0);

  const fetchCounts = useCallback(async () => {
    try {
      const r = await fetch(`${API}/api/apply/queue-counts`);
      const d = await r.json();
      setCounts(d.counts ?? {});
      setTotal(d.total ?? 0);
    } catch { /* silently ignore */ }
  }, []);

  const fetchStates = useCallback(async () => {
    try {
      const r = await fetch(`${API}/api/apply/worker-status`);
      const d = await r.json();
      setStates(d);
    } catch { /* silently ignore */ }
  }, []);

  // Initial load
  useEffect(() => {
    fetchCounts();
    fetchStates();
  }, [fetchCounts, fetchStates]);

  // Poll worker status while any worker is running
  useEffect(() => {
    const anyRunning = Object.values(states).some(s => s.running);
    if (!anyRunning) return;

    const t = setInterval(async () => {
      await fetchStates();
      // Refresh counts when a worker finishes
      const updated = await fetch(`${API}/api/apply/worker-status`).then(r => r.json()).catch(() => ({}));
      const stillRunning = Object.values(updated as Record<string, WorkerState>).some(s => s.running);
      if (!stillRunning) {
        fetchCounts();
        clearInterval(t);
      }
      setStates(updated);
    }, 4000);

    return () => clearInterval(t);
  }, [states, fetchCounts]);

  const handleTrigger = async (platform: string) => {
    setStates(prev => ({ ...prev, [platform]: { running: true } }));
    try {
      await fetch(`${API}/api/apply/trigger/${platform}`, { method: 'POST' });
    } catch (e) {
      setStates(prev => ({ ...prev, [platform]: { running: false, error: String(e) } }));
    }
    // Re-fetch status after 1s to confirm it started
    setTimeout(fetchStates, 1000);
  };

  const handleRefresh = async () => {
    setLoading(true);
    await Promise.all([fetchCounts(), fetchStates()]);
    setLoading(false);
  };

  return (
    <div className="p-8 max-w-5xl mx-auto space-y-8">
      {/* Page header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-white">Apply Control Panel</h1>
          <p className="text-sm text-slate-400 mt-1">
            {total} jobs queued across all platforms
          </p>
        </div>
        <button
          onClick={handleRefresh}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm text-slate-300
            bg-white/5 hover:bg-white/10 border border-white/10 transition-all"
        >
          <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
          Refresh
        </button>
      </div>

      {/* Easy Apply section */}
      <section className="space-y-4">
        <div className="flex items-center gap-3">
          <div className="h-px flex-1 bg-white/5" />
          <span className="text-xs font-semibold text-cyan-400 uppercase tracking-widest whitespace-nowrap">
            Easy Apply / Quick Apply
          </span>
          <div className="h-px flex-1 bg-white/5" />
        </div>
        <p className="text-xs text-slate-500">
          One browser session per platform — login once, apply to all queued jobs, then close.
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {EASY_APPLY_PLATFORMS.map(p => (
            <PlatformCard
              key={p.id}
              {...p}
              count={counts[p.id] ?? 0}
              state={states[p.id]}
              onTrigger={handleTrigger}
            />
          ))}
        </div>
      </section>

      {/* ATS / Portal section */}
      <section className="space-y-4">
        <div className="flex items-center gap-3">
          <div className="h-px flex-1 bg-white/5" />
          <span className="text-xs font-semibold text-violet-400 uppercase tracking-widest whitespace-nowrap">
            Portal &amp; ATS Apply
          </span>
          <div className="h-px flex-1 bg-white/5" />
        </div>
        <p className="text-xs text-slate-500">
          Portal passthrough jobs — each opens its own browser and dispatches to the real ATS handler.
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {ATS_PLATFORMS.map(p => (
            <PlatformCard
              key={p.id}
              {...p}
              count={counts[p.id] ?? 0}
              state={states[p.id]}
              onTrigger={handleTrigger}
            />
          ))}
        </div>
      </section>
    </div>
  );
}
