import { useState, useEffect } from 'react';
import axios from 'axios';
import { RefreshCw, Zap, Mail } from 'lucide-react';
import StatsBar from './StatsBar';
import JobTable from './JobTable';

interface Job {
  link: string;
  title: string;
  company: string;
  score: number;
  status: string;
  query?: string;
  matching_skills?: string;
  missing_skills?: string;
  summary?: string;
}

interface Props {
  refreshKey: number;
}

export default function Dashboard({ refreshKey }: Props) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(false);
  const [syncingMail, setSyncingMail] = useState(false);

  const handleSyncEmails = () => {
    setSyncingMail(true);
    axios.post('http://localhost:8000/api/sync-emails')
      .then(() => alert('Email sync initiated! Note: If this is the first time, check your backend terminal for a Google Auth link.'))
      .catch(() => alert('Failed to start email sync'))
      .finally(() => setTimeout(() => setSyncingMail(false), 2000));
  };

  const fetchJobs = () => {
    setLoading(true);
    axios.get('http://localhost:8000/api/jobs')
      .then(r => setJobs(r.data))
      .catch(() => setJobs([]))
      .finally(() => setLoading(false));
  };

  useEffect(() => { fetchJobs(); }, [refreshKey]);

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
        <div className="flex gap-2">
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

      {/* Stats */}
      <StatsBar jobs={jobs} />

      {/* Table */}
      <JobTable jobs={jobs} onRefresh={fetchJobs} />
    </div>
  );
}
