import { useState } from 'react';
import { ExternalLink, Copy, Check, MessageSquare, Trash2, ChevronDown } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import axios from 'axios';

const API = 'http://localhost:8000';

// ── Types ─────────────────────────────────────────────────────────────────────

export interface HiringPost {
  link: string;
  title: string;
  company: string;
  description: string;
  score: number;
  status: string;
  matching_skills?: string;
  missing_skills?: string;
  created_at?: string;
  platform: string;
}

// ── Status config for hiring posts ────────────────────────────────────────────

const STATUS_LABEL: Record<string, string> = {
  'not applied': 'New',
  'applied':     'Reached Out',
  'interview':   'Responded',
  'rejected':    'Archived',
  'offer':       'Opportunity',
};

const STATUS_COLOR: Record<string, string> = {
  'not applied': 'text-amber-400  bg-amber-500/10  border-amber-500/30',
  'applied':     'text-emerald-400 bg-emerald-500/10 border-emerald-500/30',
  'interview':   'text-blue-400   bg-blue-500/10   border-blue-500/30',
  'rejected':    'text-slate-500  bg-white/5       border-white/10',
  'offer':       'text-purple-400 bg-purple-500/10 border-purple-500/30',
};

// ── Helpers ───────────────────────────────────────────────────────────────────

function cleanPostBody(description: string): string {
  return description
    .replace(/^\[LinkedIn Hiring Post\]\s*/i, '')
    .trim();
}

function relTime(iso: string | undefined): string {
  if (!iso) return '';
  const mins = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1)  return 'just now';
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24)  return `${hrs}h ago`;
  return `${Math.floor(hrs / 24)}d ago`;
}

function buildOutreachMessage(post: HiringPost): string {
  // Extract role hint from title
  const roleHint = post.title
    .replace(/we are hiring\s*/i, '')
    .replace(/hiring\s*/i, '')
    .replace(/looking for\s*/i, '')
    .replace(/job opening\s*/i, '')
    .replace(/opportunity\s*/i, '')
    .split('\n')[0]
    .trim()
    .substring(0, 60);

  const skills = post.matching_skills
    ? post.matching_skills
        .replace(/[\[\]'"]/g, '')
        .split(',')
        .map(s => s.trim())
        .filter(Boolean)
        .slice(0, 4)
        .join(', ')
    : '';

  return `Hi ${post.company},

I noticed your recent post about ${roleHint ? `the ${roleHint} position` : 'an opening at your company'} and I'm very interested in this opportunity.

${skills ? `I have strong hands-on experience with ${skills}.` : 'I believe my background aligns well with what you are looking for.'}

I would love to connect and learn more about this role. Are you open to a quick conversation?

Looking forward to hearing from you!`;
}

// ── Score Ring ────────────────────────────────────────────────────────────────

function ScoreRing({ score }: { score: number }) {
  const color = score >= 85 ? '#22d3ee' : score >= 70 ? '#3b82f6' : '#64748b';
  const r = 14;
  const circ = 2 * Math.PI * r;
  const dash = circ - (circ * score) / 100;
  return (
    <div className="relative w-9 h-9 shrink-0">
      <svg className="w-9 h-9 -rotate-90" viewBox="0 0 36 36">
        <circle cx="18" cy="18" r={r} stroke="rgba(255,255,255,0.06)" strokeWidth="3" fill="none" />
        <circle cx="18" cy="18" r={r} stroke={color} strokeWidth="3" strokeDasharray={circ}
          strokeDashoffset={dash} fill="none" strokeLinecap="round" />
      </svg>
      <span className="absolute inset-0 flex items-center justify-center text-[9px] font-bold">{score}</span>
    </div>
  );
}

// ── Post Card ─────────────────────────────────────────────────────────────────

function PostCard({ post, onRefresh }: { post: HiringPost; onRefresh: () => void }) {
  const [copied, setCopied]     = useState(false);
  const [expanded, setExpanded] = useState(false);

  const postBody  = cleanPostBody(post.description);
  const preview   = postBody.length > 220 ? postBody.slice(0, 220) + '…' : postBody;
  const hasMore   = postBody.length > 220;

  const skills = post.matching_skills
    ? post.matching_skills.replace(/[\[\]'"]/g, '').split(',').map(s => s.trim()).filter(Boolean)
    : [];

  const handleCopyOutreach = () => {
    navigator.clipboard.writeText(buildOutreachMessage(post)).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  };

  const handleStatusChange = (newStatus: string) => {
    axios.post(`${API}/api/jobs/status`, { link: post.link, status: newStatus })
      .then(onRefresh)
      .catch(() => {});
  };

  const handleDelete = () => {
    if (!confirm('Remove this hiring post?')) return;
    axios.delete(`${API}/api/jobs?link=${encodeURIComponent(post.link)}`)
      .then(onRefresh)
      .catch(() => {});
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      className="glass-dark rounded-2xl border border-blue-500/10 hover:border-blue-500/25 transition-all duration-200 p-5 flex flex-col gap-3"
    >
      {/* Top row: score + badges + time */}
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <ScoreRing score={post.score} />
          <div>
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className="text-[9px] font-bold uppercase tracking-widest text-blue-400 bg-blue-500/10 border border-blue-500/20 px-2 py-0.5 rounded-full">
                LinkedIn Post
              </span>
              {post.status !== 'not applied' && (
                <span className={`text-[9px] font-bold uppercase tracking-widest px-2 py-0.5 rounded-full border ${STATUS_COLOR[post.status] || STATUS_COLOR['not applied']}`}>
                  {STATUS_LABEL[post.status] || post.status}
                </span>
              )}
            </div>
            <p className="text-[10px] text-slate-600 mt-0.5">{relTime(post.created_at)}</p>
          </div>
        </div>

        {/* Status dropdown */}
        <div className="relative shrink-0">
          <select
            value={post.status}
            onChange={e => handleStatusChange(e.target.value)}
            className={`text-[9px] font-bold uppercase tracking-widest px-2.5 py-1 pr-6 rounded-lg border appearance-none cursor-pointer bg-transparent outline-none transition-all
              ${STATUS_COLOR[post.status] || STATUS_COLOR['not applied']}`}
          >
            {Object.entries(STATUS_LABEL).map(([val, label]) => (
              <option key={val} value={val} className="text-slate-800 bg-slate-900">{label}</option>
            ))}
          </select>
          <ChevronDown size={9} className="absolute right-1.5 top-1/2 -translate-y-1/2 pointer-events-none text-current" />
        </div>
      </div>

      {/* Company */}
      <div className="flex items-center gap-2">
        <MessageSquare size={12} className="text-blue-400 shrink-0" />
        <span className="text-sm font-semibold text-slate-200 truncate">{post.company}</span>
      </div>

      {/* Post body */}
      <div className="text-[12px] text-slate-400 leading-relaxed">
        {expanded ? postBody : preview}
        {hasMore && (
          <button
            onClick={() => setExpanded(!expanded)}
            className="ml-2 text-blue-400 hover:text-blue-300 text-[10px] font-bold uppercase tracking-wider"
          >
            {expanded ? 'Show less' : 'Read more'}
          </button>
        )}
      </div>

      {/* Matching skills */}
      {skills.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {skills.slice(0, 5).map(s => (
            <span key={s} className="text-[9px] bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 px-2 py-0.5 rounded-full">
              {s}
            </span>
          ))}
          {skills.length > 5 && (
            <span className="text-[9px] text-slate-600">+{skills.length - 5} more</span>
          )}
        </div>
      )}

      {/* Actions */}
      <div className="flex items-center gap-2 pt-1">
        <a
          href={post.link}
          target="_blank"
          rel="noopener noreferrer"
          className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-blue-400 hover:text-white bg-blue-500/10 hover:bg-blue-500/20 border border-blue-500/20 px-3 py-1.5 rounded-lg transition-all"
        >
          <ExternalLink size={11} /> View Post
        </a>

        <button
          onClick={handleCopyOutreach}
          className={`flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider px-3 py-1.5 rounded-lg border transition-all
            ${copied
              ? 'text-emerald-400 bg-emerald-500/10 border-emerald-500/30'
              : 'text-slate-400 hover:text-white bg-white/5 hover:bg-white/10 border-white/10'
            }`}
        >
          {copied ? <Check size={11} /> : <Copy size={11} />}
          {copied ? 'Copied!' : 'Copy Outreach'}
        </button>

        <button
          onClick={handleDelete}
          className="ml-auto w-7 h-7 flex items-center justify-center rounded-lg text-slate-700 hover:text-red-400 hover:bg-red-500/10 transition-all"
        >
          <Trash2 size={12} />
        </button>
      </div>
    </motion.div>
  );
}

// ── Main component ─────────────────────────────────────────────────────────────

interface Props {
  posts: HiringPost[];
  onRefresh: () => void;
}

export default function HiringPostsPanel({ posts, onRefresh }: Props) {
  const [filter, setFilter] = useState<string>('all');
  const [search, setSearch] = useState('');

  const filtered = posts
    .filter(p => filter === 'all' || p.status === filter)
    .filter(p =>
      p.company.toLowerCase().includes(search.toLowerCase()) ||
      p.title.toLowerCase().includes(search.toLowerCase()) ||
      p.description.toLowerCase().includes(search.toLowerCase())
    )
    .sort((a, b) => b.score - a.score);

  const newCount = posts.filter(p => p.status === 'not applied').length;

  if (posts.length === 0) return null;

  return (
    <div className="mt-8">
      {/* Section header */}
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <MessageSquare size={14} className="text-blue-400" />
            <h2 className="text-sm font-bold uppercase tracking-widest text-slate-400">
              LinkedIn Hiring Posts
            </h2>
          </div>
          <span className="text-[10px] bg-blue-500/10 border border-blue-500/20 text-blue-400 px-2 py-0.5 rounded-full font-mono">
            {posts.length}
          </span>
          {newCount > 0 && (
            <span className="text-[9px] font-bold uppercase tracking-wider bg-amber-500/15 border border-amber-500/25 text-amber-400 px-2 py-0.5 rounded-full">
              {newCount} new
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          <input
            type="text"
            placeholder="Search posts..."
            value={search}
            onChange={e => setSearch(e.target.value)}
            className="bg-black/20 border border-white/5 rounded-lg px-3 py-1.5 text-xs outline-none focus:border-blue-500/40 text-slate-300 placeholder:text-slate-600 w-44"
          />
          {(['all', 'not applied', 'applied', 'interview'] as const).map(f => (
            <button
              key={f}
              onClick={() => setFilter(f)}
              className={`text-[9px] uppercase tracking-wider px-2.5 py-1.5 rounded-lg font-bold transition-all
                ${filter === f
                  ? 'bg-blue-500/15 text-blue-400'
                  : 'text-slate-500 hover:text-slate-300 hover:bg-white/5'
                }`}
            >
              {f === 'all' ? 'All' : STATUS_LABEL[f]}
            </button>
          ))}
        </div>
      </div>

      {/* Cards grid */}
      <AnimatePresence>
        {filtered.length > 0 ? (
          <div className="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-3 gap-4">
            {filtered.map(post => (
              <PostCard key={post.link} post={post} onRefresh={onRefresh} />
            ))}
          </div>
        ) : (
          <div className="text-center py-12 text-slate-600 text-xs uppercase tracking-widest glass rounded-2xl border border-white/5">
            No hiring posts match the current filter
          </div>
        )}
      </AnimatePresence>
    </div>
  );
}
