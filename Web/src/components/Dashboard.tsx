import { useState, useEffect, useRef } from 'react';
import axios from 'axios';
import { RefreshCw, Zap, Mail, Search, CheckCircle, AlertCircle } from 'lucide-react';
import StatsBar from './StatsBar';
import JobTable from './JobTable';
import HiringPostsPanel, { type HiringPost } from './HiringPostsPanel';

export interface Job {
  link: string;
  title: string;
  company: string;
  score: number;
  status: string;
  platform?: string;
  description?: string;
  apply_url?: string;
  easy_apply?: boolean;
  query?: string;
  matching_skills?: string;
  missing_skills?: string;
  summary?: string;
  created_at?: string;
}

interface PipelineState {
  running: boolean;
  phase: 'idle' | 'scraping' | 'matching' | 'outreach' | 'done' | 'error';
  jobs_found: number;
  jobs_matched: number;
  jobs_queued: number;
  error: string | null;
}

const PHASE_LABEL: Record<string, string> = {
  idle:     'Ready',
  scraping: 'Scraping platforms...',
  matching: 'Matching to resume...',
  outreach: 'Queuing outreach...',
  done:     'Done!',
  error:    'Error',
};

interface Props { refreshKey: number; }

export default function Dashboard({ refreshKey }: Props) {
  const [allItems, setAllItems] = useState<Job[]>([]);
  const [loading, setLoading]   = useState(false);
  const [syncingMail, setSyncingMail] = useState(false);
  const [pipeline, setPipeline] = useState<PipelineState>({
    running: false, phase: 'idle', jobs_found: 0, jobs_matched: 0, jobs_queued: 0, error: null,
  });
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // ── Split by type ──────────────────────────────────────────────────────────
  const regularJobs   = allItems.filter(j => j.platform !== 'linkedin_post');
  const hiringPosts   = allItems.filter(j => j.platform === 'linkedin_post') as HiringPost[];

  const fetchJobs = () => {
    setLoading(true);
    axios.get<Job[]>('http://localhost:8000/api/jobs')
      .then(r => setAllItems(r.data))
      .catch(() => setAllItems([]))
      .finally(() => setLoading(false));
  };

  const startPolling = () => {
    if (pollRef.current) return;
    pollRef.current = setInterval(async () => {
      try {
        const r = await axios.get<PipelineState>('http://localhost:8000/api/pipeline/status');
        setPipeline(r.data);
        if (!r.data.running && (r.data.phase === 'done' || r.data.phase === 'error')) {
          stopPolling();
          if (r.data.phase === 'done') fetchJobs();
        }
      } catch { stopPolling(); }
    }, 1500);
  };

  const stopPolling = () => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
  };

  useEffect(() => () => stopPolling(), []);

  const findJobs = async () => {
    if (pipeline.running) return;
    try {
      await axios.post('http://localhost:8000/api/pipeline/run');
      setPipeline(p => ({ ...p, running: true, phase: 'scraping', jobs_found: 0, jobs_matched: 0, jobs_queued: 0, error: null }));
      startPolling();
    } catch { alert('Failed to start pipeline — is the backend running?'); }
  };

  const handleSyncEmails = () => {
    setSyncingMail(true);
    axios.post('http://localhost:8000/api/sync-emails')
      .then(() => alert('Email sync initiated!'))
      .catch(() => alert('Failed to start email sync'))
      .finally(() => setTimeout(() => setSyncingMail(false), 2000));
  };

  useEffect(() => { fetchJobs(); }, [refreshKey]);

  const phaseIcon = () => {
    if (pipeline.phase === 'done')  return <CheckCircle size={12} className="text-green-400" />;
    if (pipeline.phase === 'error') return <AlertCircle size={12} className="text-red-400" />;
    return <Search size={12} className={pipeline.running ? 'animate-pulse' : ''} />;
  };

  return (
    <div className="p-8 pb-20 max-w-7xl mx-auto">
      {/* Header */}
      <header className="mb-8 flex justify-between items-end">
        <div>
          <h1 className="text-4xl font-black tracking-tighter text-white mb-1">
            JOB<span className="text-cyan-400">COMMAND</span>
          </h1>
          <div className="flex items-center gap-2 text-slate-500 font-mono text-[10px]">
            <Zap size={12} className="text-yellow-500" /> SYSTEM STATUS: OPTIMAL | SCHEDULER: ACTIVE
          </div>
        </div>

        <div className="flex gap-2 items-center">
          {/* Find Jobs + progress */}
          <div className="flex flex-col items-end gap-1">
            <button
              onClick={findJobs}
              disabled={pipeline.running}
              className={`flex items-center gap-2 text-[10px] uppercase tracking-widest font-bold px-5 py-2 rounded-xl transition-all border
                ${pipeline.running
                  ? 'border-cyan-500/30 text-slate-500 cursor-not-allowed'
                  : 'border-cyan-500/50 text-cyan-400 hover:bg-cyan-500/10 shadow-[0_0_12px_rgba(6,182,212,0.15)]'
                }`}
            >
              {phaseIcon()}
              {pipeline.running ? PHASE_LABEL[pipeline.phase] : 'Find Jobs'}
            </button>
            {pipeline.phase !== 'idle' && (
              <div className="flex gap-2 text-[9px] font-mono text-slate-500">
                <span className="text-slate-400">{pipeline.jobs_found} found</span>
                <span>·</span>
                <span className="text-cyan-400">{pipeline.jobs_matched} matched</span>
                <span>·</span>
                <span className="text-green-400">{pipeline.jobs_queued} queued</span>
                {pipeline.error && <span className="text-red-400 ml-1">{pipeline.error.slice(0, 40)}</span>}
              </div>
            )}
          </div>

          <button
            onClick={handleSyncEmails}
            disabled={syncingMail}
            className={`flex items-center gap-2 text-[10px] uppercase tracking-widest font-bold px-4 py-2 rounded-xl transition-all border border-purple-500/30
              ${syncingMail ? 'text-slate-500' : 'text-purple-400 hover:bg-purple-500/10'}`}
          >
            <Mail size={12} className={syncingMail ? 'animate-pulse' : ''} />
            {syncingMail ? 'Syncing...' : 'Sync Emails'}
          </button>

          <button
            onClick={fetchJobs}
            className={`flex items-center gap-2 text-[10px] uppercase tracking-widest font-bold px-4 py-2 rounded-xl transition-all
              ${loading ? 'text-slate-500' : 'text-cyan-400 hover:bg-cyan-500/10'}`}
          >
            <RefreshCw size={12} className={loading ? 'animate-spin' : ''} />
            {loading ? 'Syncing...' : 'Refresh'}
          </button>
        </div>
      </header>

      {/* Stats — regular jobs only */}
      <StatsBar jobs={regularJobs} postsCount={hiringPosts.length} />

      {/* Job table — regular jobs only */}
      <JobTable jobs={regularJobs} onRefresh={fetchJobs} />

      {/* Hiring posts section */}
      <HiringPostsPanel posts={hiringPosts} onRefresh={fetchJobs} />
    </div>
  );
}
