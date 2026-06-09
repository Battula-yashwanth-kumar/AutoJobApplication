import { ExternalLink, ArrowUpDown, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { motion } from 'framer-motion';
import axios from 'axios';


interface Job {
  link: string;
  title: string;
  company: string;
  score: number;
  status: string;
  platform?: string;
  apply_url?: string;
  easy_apply?: boolean;
  query?: string;
  matching_skills?: string;
  missing_skills?: string;
  summary?: string;
  created_at?: string;
}

// Short label for platform badges
const PLATFORM_LABEL: Record<string, string> = {
  linkedin:      'LinkedIn',
  linkedin_post: 'LI Post',
  indeed:        'Indeed',
  naukri:        'Naukri',
  freshersworld: 'Freshers',
  adzuna:        'Adzuna',
  hirist:        'Hirist',
  wellfound:     'Wellfound',
  cutshort:      'Cutshort',
  foundit:       'Foundit',
  shine:         'Shine',
  internshala:   'Internshala',
  apna:          'Apna',
  timesjobs:     'TimesJobs',
  remoteok:      'RemoteOK',
  remotive:      'Remotive',
  weworkremotely:'WeRemote',
  noDesk:        'NoDesk',
};

const PLATFORM_COLOR: Record<string, string> = {
  linkedin:      'text-blue-400  bg-blue-500/10  border-blue-500/20',
  indeed:        'text-orange-400 bg-orange-500/10 border-orange-500/20',
  naukri:        'text-purple-400 bg-purple-500/10 border-purple-500/20',
  adzuna:        'text-emerald-400 bg-emerald-500/10 border-emerald-500/20',
  hirist:        'text-cyan-400  bg-cyan-500/10  border-cyan-500/20',
  wellfound:     'text-amber-400 bg-amber-500/10 border-amber-500/20',
  freshersworld: 'text-pink-400  bg-pink-500/10  border-pink-500/20',
};

function PlatformBadge({ platform }: { platform?: string }) {
  if (!platform) return null;
  const label = PLATFORM_LABEL[platform] || platform.charAt(0).toUpperCase() + platform.slice(1);
  const color = PLATFORM_COLOR[platform] || 'text-slate-400 bg-white/5 border-white/10';
  return (
    <span className={`text-[8px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded border ${color}`}>
      {label}
    </span>
  );
}

interface Props {
  jobs: Job[];
  onRefresh: () => void;
}

const STATUS_BADGE: Record<string, string> = {
  'not applied': 'badge-not-applied',
  'applied': 'badge-applied',
  'interview': 'badge-interview',
  'rejected': 'badge-rejected',
  'offer': 'badge-offer',
};

export default function JobTable({ jobs, onRefresh }: Props) {
  const [sortAsc, setSortAsc] = useState(false);
  const [filter, setFilter] = useState('all');
  const [expanded, setExpanded] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');     // NEW
  const [dateFilter, setDateFilter] = useState('all');

  const filtered = jobs
    .filter(j => filter === 'all' || j.status === filter)
    .filter(j => j.title.toLowerCase().includes(searchQuery.toLowerCase()) || j.company.toLowerCase().includes(searchQuery.toLowerCase()))
    .filter(j => {
      if (dateFilter === 'all') return true;
      if (!j.created_at) return true;
      const diffTime = Math.abs(new Date().getTime() - new Date(j.created_at).getTime());
      const diffDays = Math.ceil(diffTime / (1000 * 60 * 60 * 24));
      return diffDays <= parseInt(dateFilter);
    })
    .sort((a, b) => sortAsc ? a.score - b.score : b.score - a.score);


  return (
    <div className="glass rounded-2xl overflow-hidden">
      {/* Toolbar */}
      {/* Toolbar */}
      <div className="flex flex-col gap-4 px-6 py-4 border-b border-white/5 bg-white/[0.01]">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <h2 className="text-sm font-bold uppercase tracking-widest text-slate-400">Job Pipeline</h2>
            <span className="text-[10px] bg-white/5 px-2 py-0.5 rounded-full text-slate-500 font-mono">{filtered.length}</span>
          </div>
          <div className="flex items-center gap-2">
            {['all', 'not applied', 'applied', 'interview', 'rejected'].map(f => (
              <button
                key={f}
                onClick={() => setFilter(f)}
                className={`text-[10px] uppercase tracking-wider px-3 py-1.5 rounded-lg font-bold transition-all
                  ${filter === f ? 'bg-cyan-500/15 text-cyan-400' : 'text-slate-500 hover:text-slate-300 hover:bg-white/5'}`}
              >
                {f === 'all' ? 'All' : f}
              </button>
            ))}
            <button onClick={onRefresh} className="ml-2 text-[10px] uppercase tracking-wider px-3 py-1.5 rounded-lg font-bold text-slate-500 hover:text-cyan-400 hover:bg-white/5 transition-all">
              ↻ Refresh
            </button>
          </div>
        </div>

        {/* Search & Date Filters */}
        <div className="flex gap-3">
          <input
            type="text"
            placeholder="Search by Title or Company..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="flex-1 bg-black/20 border border-white/5 rounded-lg px-4 py-2 text-xs outline-none focus:border-cyan-500/50 transition-all text-slate-300 placeholder:text-slate-600"
          />
          <select
            value={dateFilter}
            onChange={(e) => setDateFilter(e.target.value)}
            className="bg-black/20 border border-white/5 rounded-lg px-4 py-2 text-xs outline-none focus:border-cyan-500/50 text-slate-300 appearance-none cursor-pointer w-40"
          >
            <option value="all">All Time</option>
            <option value="1">Last 24 Hours</option>
            <option value="3">Last 3 Days</option>
            <option value="7">Last 7 Days</option>
          </select>
        </div>
      </div>


      {/* Table Header */}
      <div className="grid grid-cols-[60px_1fr_180px_120px_100px] px-6 py-3 text-[10px] uppercase tracking-widest text-slate-500 font-bold border-b border-white/5">
        <button onClick={() => setSortAsc(!sortAsc)} className="flex items-center gap-1 hover:text-cyan-400 transition-colors">
          Score <ArrowUpDown size={10} />
        </button>
        <span>Position</span>
        <span>Company</span>
        <span>Status</span>
        <span className="text-right">Actions</span>
      </div>

      {/* Rows */}
      <div className="max-h-[calc(100vh-340px)] overflow-y-auto">
        {filtered.map((job, i) => (
          <motion.div
            key={job.link}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ delay: i * 0.03 }}
          >
            {/* Main Row */}
            <div
              onClick={() => setExpanded(expanded === job.link ? null : job.link)}
              className={`grid grid-cols-[60px_1fr_180px_120px_100px] px-6 py-4 items-center cursor-pointer transition-all duration-200
                ${i % 2 === 0 ? 'bg-white/[0.01]' : ''}
                hover:bg-cyan-500/[0.03] border-b border-white/[0.03]`}
            >
              {/* Score Ring */}
              <div className="relative w-10 h-10">
                <svg className="w-10 h-10 transform -rotate-90">
                  <circle cx="20" cy="20" r="17" stroke="rgba(255,255,255,0.05)" strokeWidth="3" fill="transparent" />
                  <circle cx="20" cy="20" r="17"
                    stroke={job.score >= 85 ? '#22d3ee' : job.score >= 70 ? '#3b82f6' : '#64748b'}
                    strokeWidth="3" strokeDasharray={106.8} strokeDashoffset={106.8 - (106.8 * job.score) / 100}
                    fill="transparent" strokeLinecap="round"
                  />
                </svg>
                <span className="absolute inset-0 flex items-center justify-center text-[10px] font-bold">{job.score}</span>
              </div>

              {/* Title */}
              <div className="min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <div className="text-sm font-semibold text-white/90 truncate">{job.title}</div>
                  <PlatformBadge platform={job.platform} />
                  {job.easy_apply && (
                    <span className="text-[8px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded border text-emerald-400 bg-emerald-500/10 border-emerald-500/20">
                      Easy Apply
                    </span>
                  )}
                </div>
                {job.query && <div className="text-[10px] text-slate-500 mt-0.5">{job.query}</div>}
              </div>

              {/* Company */}
              <div className="text-xs text-slate-400 truncate">{job.company}</div>

              {/* Status */}
              {/* Status — Click to change */}
              <div className="relative">
                <select
                  value={job.status}
                  onChange={(e) => {
                    e.stopPropagation();
                    const newStatus = e.target.value;
                    // Optimistic update
                    const updated = filtered.map(j => j.link === job.link ? { ...j, status: newStatus } : j);
                    // Call backend
                    axios.post('http://localhost:8000/api/jobs/status', { link: job.link, status: newStatus })
                      .then(() => onRefresh())
                      .catch(() => alert('Failed to update status'));
                  }}
                  onClick={(e) => e.stopPropagation()}
                  className={`badge cursor-pointer appearance-none bg-transparent outline-none pr-6
      ${STATUS_BADGE[job.status] || 'badge-not-applied'}`}
                  style={{ WebkitAppearance: 'none' }}
                >
                  <option value="not applied">Not Applied</option>
                  <option value="applied">Applied</option>
                  <option value="interview">Interview</option>
                  <option value="rejected">Rejected</option>
                  <option value="offer">Offer</option>
                </select>
                <span className="absolute right-1 top-1/2 -translate-y-1/2 text-[8px] pointer-events-none">▼</span>
              </div>


              {/* Actions */}
              <div className="flex justify-end">
                <a
                  href={job.apply_url || job.link}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={(e) => e.stopPropagation()}
                  className="flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-cyan-400 hover:text-white bg-cyan-500/10 hover:bg-cyan-500/20 px-3 py-1.5 rounded-lg transition-all"
                >
                  {job.easy_apply ? 'Apply' : 'View'} <ExternalLink size={10} />
                </a>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    if (confirm('Are you sure you want to delete this job?')) {
                      axios.delete(`http://localhost:8000/api/jobs?link=${encodeURIComponent(job.link)}`)
                        .then(() => onRefresh())
                        .catch(() => alert('Failed to delete job'));
                    }
                  }}
                  className="flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-red-400 hover:text-white bg-red-500/10 hover:bg-red-500/20 px-3 py-1.5 rounded-lg transition-all"
                >
                  <Trash2 size={12} />
                </button>
              </div>
            </div>

            {/* Expanded Details */}
            {expanded === job.link && (
              <motion.div
                initial={{ height: 0, opacity: 0 }}
                animate={{ height: 'auto', opacity: 1 }}
                exit={{ height: 0, opacity: 0 }}
                className="px-6 py-5 bg-white/[0.02] border-b border-white/5"
              >
                {job.summary && (
                  <p className="text-xs text-slate-400 leading-relaxed mb-4">{job.summary}</p>
                )}
                <div className="grid grid-cols-2 gap-4">
                  {job.matching_skills && (
                    <div>
                      <div className="text-[10px] uppercase tracking-widest text-emerald-400 font-bold mb-2">Matching Skills</div>
                      <div className="flex flex-wrap gap-1.5">
                        {(typeof job.matching_skills === 'string' ? job.matching_skills.replace(/[\[\]']/g, '').split(',') : []).map((s: string) => (
                          <span key={s.trim()} className="text-[10px] bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 px-2 py-0.5 rounded-full">{s.trim()}</span>
                        ))}
                      </div>
                    </div>
                  )}
                  {job.missing_skills && (
                    <div>
                      <div className="text-[10px] uppercase tracking-widest text-red-400 font-bold mb-2">Missing Skills</div>
                      <div className="flex flex-wrap gap-1.5">
                        {(typeof job.missing_skills === 'string' ? job.missing_skills.replace(/[\[\]']/g, '').split(',') : []).map((s: string) => (
                          <span key={s.trim()} className="text-[10px] bg-red-500/10 text-red-400 border border-red-500/20 px-2 py-0.5 rounded-full">{s.trim()}</span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              </motion.div>
            )}
          </motion.div>
        ))}

        {filtered.length === 0 && (
          <div className="text-center py-16 text-slate-500 text-xs uppercase tracking-widest">
            No jobs found — use the chat to search & match
          </div>
        )}
      </div>
    </div>
  );
}
