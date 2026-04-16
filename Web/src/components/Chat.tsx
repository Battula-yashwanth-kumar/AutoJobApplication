import { useState, useRef, useEffect } from 'react';
import axios from 'axios';
import { Send, Bot, Loader2, ChevronDown, ExternalLink, Paperclip } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';

interface MatchedJob {
  title: string;
  company: string;
  score: number;
  link: string;
  summary?: string;
}

interface ChatMessage {
  role: 'user' | 'bot';
  text: string;
  jobs?: MatchedJob[];
  plan?: { agent_id: string; task: string }[];
  stepsExecuted?: number;
}

interface Props {
  onJobsMatched: () => void;
}

export default function Chat({ onJobsMatched }: Props) {
  const [msg, setMsg] = useState('');
  const [history, setHistory] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const [expandedPlan, setExpandedPlan] = useState<number | null>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' });
  }, [history, loading]);

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setLoading(true);
    setHistory(p => [...p, { role: 'user', text: `Uploaded resume: ${file.name}` }]);

    const formData = new FormData();
    formData.append('file', file);

    try {
      await axios.post('http://localhost:8000/upload', formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      });
      setHistory(p => [...p, { role: 'bot', text: `✅ Successfully processed ${file.name}. Old resume wiped, new vectors stored!` }]);
    } catch {
      setHistory(p => [...p, { role: 'bot', text: '❌ Failed to upload resume.' }]);
    }
    setLoading(false);
  };


  const send = async () => {
    if (!msg.trim()) return;
    const userMsg = msg;
    setMsg('');
    setLoading(true);
    setHistory(p => [...p, { role: 'user', text: userMsg }]);

    try {
      const res = await axios.post('http://localhost:8000/chat', { message: userMsg });
      const data = res.data;

      const botMsg: ChatMessage = {
        role: 'bot',
        text: data.message || 'Task completed.',
        jobs: data.matched_jobs?.length > 0 ? data.matched_jobs : undefined,
        plan: data.plan,
        stepsExecuted: data.steps_executed,
      };

      setHistory(p => [...p, botMsg]);

      // If jobs were matched, trigger dashboard refresh
      if (data.matched_jobs?.length > 0) {
        onJobsMatched();
      }
    } catch {
      setHistory(p => [...p, { role: 'bot', text: 'Connection error. Is the backend running on port 8000?' }]);
    }

    setLoading(false);
  };

  return (
    <div className="h-full w-[420px] glass-dark border-l border-white/5 flex flex-col">
      {/* Header */}
      <div className="px-6 py-4 border-b border-white/5 flex justify-between items-center">
        <div className="flex items-center gap-3">
          <Bot size={16} className="text-cyan-400" />
          <span className="text-xs font-bold uppercase tracking-widest text-slate-400">AI Assistant</span>
        </div>
        <div className="w-2 h-2 rounded-full bg-cyan-500 animate-pulse shadow-[0_0_10px_#06b6d4]" />
      </div>

      {/* Messages */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto p-6 space-y-4">
        {history.length === 0 && (
          <div className="text-center pt-16">
            <Bot size={32} className="text-slate-600 mx-auto mb-3" />
            <p className="text-xs text-slate-500">Ask me to find jobs, match your resume, or check status...</p>
          </div>
        )}

        <AnimatePresence>
          {history.map((h, i) => (
            <motion.div
              key={i}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              className={`flex ${h.role === 'user' ? 'justify-end' : 'justify-start'}`}
            >
              <div className={`max-w-[95%] ${h.role === 'user' ? '' : 'w-full'}`}>
                {/* Message Bubble */}
                <div className={`px-4 py-3 rounded-2xl text-xs leading-relaxed
                  ${h.role === 'user'
                    ? 'bg-cyan-500 text-black font-semibold rounded-br-md'
                    : 'bg-white/5 text-slate-300 border border-white/5 rounded-bl-md'
                  }`}>
                  {h.text}
                </div>

                {/* Execution Plan (collapsible) */}
                {h.plan && h.plan.length > 0 && (
                  <div className="mt-2">
                    <button
                      onClick={() => setExpandedPlan(expandedPlan === i ? null : i)}
                      className="flex items-center gap-1 text-[10px] text-slate-500 hover:text-slate-300 transition-colors"
                    >
                      <ChevronDown size={10} className={`transition-transform ${expandedPlan === i ? 'rotate-180' : ''}`} />
                      {h.stepsExecuted} steps executed
                    </button>
                    {expandedPlan === i && (
                      <motion.div initial={{ height: 0 }} animate={{ height: 'auto' }} className="mt-1 space-y-1 overflow-hidden">
                        {h.plan.map((step, si) => (
                          <div key={si} className="flex items-center gap-2 text-[10px] text-slate-500 pl-3">
                            <span className="w-4 h-4 rounded-full bg-cyan-500/15 text-cyan-400 flex items-center justify-center text-[8px] font-bold">{si + 1}</span>
                            <span className="truncate">{step.task}</span>
                          </div>
                        ))}
                      </motion.div>
                    )}
                  </div>
                )}

                {/* Matched Jobs Inline Cards */}
                {h.jobs && h.jobs.length > 0 && (
                  <div className="mt-3 space-y-2">
                    <div className="text-[10px] uppercase tracking-widest text-cyan-400 font-bold px-1">
                      {h.jobs.length} Matched Jobs
                    </div>
                    {h.jobs.slice(0, 5).map((job, ji) => (
                      <div key={ji} className="glass rounded-xl p-3 flex items-center justify-between gap-3 hover:bg-white/[0.04] transition-all">
                        <div className="flex items-center gap-3 min-w-0">
                          {/* Mini Score */}
                          <div className={`w-8 h-8 rounded-lg flex items-center justify-center text-[10px] font-black
                            ${job.score >= 85 ? 'bg-cyan-500/15 text-cyan-400' : 'bg-blue-500/15 text-blue-400'}`}>
                            {job.score}
                          </div>
                          <div className="min-w-0">
                            <div className="text-xs font-semibold text-white/90 truncate">{job.title}</div>
                            <div className="text-[10px] text-slate-500 truncate">{job.company}</div>
                          </div>
                        </div>
                        <a
                          href={job.link}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-cyan-400 hover:text-white transition-colors flex-shrink-0"
                        >
                          <ExternalLink size={12} />
                        </a>
                      </div>
                    ))}
                    {h.jobs.length > 5 && (
                      <div className="text-[10px] text-slate-500 text-center">+{h.jobs.length - 5} more</div>
                    )}
                  </div>
                )}
              </div>
            </motion.div>
          ))}
        </AnimatePresence>

        {loading && (
          <div className="flex items-center gap-2 text-slate-500 text-xs">
            <Loader2 size={14} className="animate-spin text-cyan-400" />
            Processing your request...
          </div>
        )}
      </div>

      {/* Input */}
      {/* Input */}
      <div className="p-4 border-t border-white/5 flex gap-2 items-center">
        {/* Hidden File Input */}
        <input type="file" id="resume-upload" className="hidden" accept=".pdf,.doc,.docx" onChange={handleUpload} />

        {/* Attachment Button */}
        <button
          onClick={() => document.getElementById('resume-upload')?.click()}
          className="p-3 bg-white/5 text-slate-400 rounded-xl hover:bg-white/10 hover:text-cyan-400 transition-all flex-shrink-0"
          title="Upload Resume"
        >
          <Paperclip size={18} />
        </button>

        <input
          value={msg}
          onChange={e => setMsg(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && !e.shiftKey && send()}
          placeholder="Ask me anything..."
          className="flex-1 bg-white/5 border border-white/10 rounded-xl px-4 py-3 text-xs outline-none focus:border-cyan-500/50 transition-all placeholder:text-slate-600"
        />
        <button
          onClick={send}
          disabled={loading}
          className="px-4 py-3 bg-gradient-to-r from-cyan-500 to-blue-500 text-black rounded-xl hover:opacity-90 transition-all disabled:opacity-50 flex-shrink-0 flex items-center justify-center"
        >
          <Send size={16} />
        </button>
      </div>

    </div>
  );
}
