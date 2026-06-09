import { useState, useRef, useEffect, useCallback } from 'react';
import axios from 'axios';
import { Send, Bot, Paperclip, ExternalLink } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import ReactMarkdown from 'react-markdown';
import StepTimeline, { type Step } from './StepTimeline';

const API = 'http://localhost:8000';

interface MatchedJob {
  title: string; company: string; score: number; link: string;
}

interface ChatMessage {
  role:           'user' | 'bot';
  text:           string;
  streaming?:     boolean;
  steps?:         Step[];
  intentSummary?: string;
  jobs?:          MatchedJob[];
}

interface Props { onJobsMatched: () => void; }

export default function Chat({ onJobsMatched }: Props) {
  const [msg, setMsg]         = useState('');
  const [history, setHistory] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(false);
  const scrollRef             = useRef<HTMLDivElement>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' });
  }, [history]);

  const updateLast = useCallback((patch: Partial<ChatMessage>) => {
    setHistory(prev => {
      const copy = [...prev];
      copy[copy.length - 1] = { ...copy[copy.length - 1], ...patch };
      return copy;
    });
  }, []);

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append('file', file);
    setHistory(p => [...p, { role: 'user', text: `Uploading ${file.name}...` }]);
    setHistory(p => [...p, { role: 'bot', text: '', streaming: true }]);
    try {
      await axios.post(`${API}/upload`, fd, { headers: { 'Content-Type': 'multipart/form-data' } });
      updateLast({ text: `Resume "${file.name}" processed and indexed!`, streaming: false });
    } catch {
      updateLast({ text: 'Failed to upload resume.', streaming: false });
    }
  };

  const send = async () => {
    if (!msg.trim() || loading) return;
    const userMsg = msg;
    setMsg('');
    setLoading(true);

    setHistory(p => [...p, { role: 'user', text: userMsg }]);
    setHistory(p => [...p, { role: 'bot', text: '', streaming: true, steps: [] }]);

    let streamText = '';
    let steps: Step[] = [];

    const processEvent = (eventType: string, dataStr: string) => {
      try {
        const data = JSON.parse(dataStr);
        switch (eventType) {

          case 'thinking':
            updateLast({ text: data.text });
            break;

          case 'plan_ready':
            steps = data.steps;
            // Mark all steps pending, show timeline immediately
            updateLast({ steps: [...steps], intentSummary: data.intent_summary, text: '' });
            break;

          case 'step_done':
            steps = steps.map(s =>
              s.index === data.index
                ? { ...s, status: data.status, achievement: data.achievement, count: data.count }
                : s
            );
            // Mark next step as running if it exists
            const nextIdx = data.index + 1;
            steps = steps.map(s =>
              s.index === nextIdx && s.status === 'pending'
                ? { ...s, status: 'running' }
                : s
            );
            updateLast({ steps: [...steps] });
            break;

          case 'token':
            streamText += data.text;
            updateLast({ text: streamText, streaming: true });
            break;

          case 'done':
            updateLast({
              text:      data.response || streamText,
              streaming: false,
              jobs:      data.matched_jobs?.length ? data.matched_jobs : undefined,
              steps:     steps  // final step state
            });
            if (data.matched_jobs?.length) onJobsMatched();
            setLoading(false);
            break;

          case 'error':
            updateLast({ text: `Error: ${data.message}`, streaming: false });
            setLoading(false);
            break;
        }
      } catch { /* ignore malformed SSE frames */ }
    };

    try {
      const resp = await fetch(`${API}/chat/stream`, {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({ message: userMsg })
      });

      if (!resp.body) throw new Error('No response body');

      const reader  = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer    = '';

      // Mark first step as running once plan arrives
      let planEmitted = false;

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const blocks = buffer.split('\n\n');
        buffer = blocks.pop() ?? '';

        for (const block of blocks) {
          if (!block.trim()) continue;
          let eventType = 'message';
          let dataStr   = '';
          for (const line of block.split('\n')) {
            if (line.startsWith('event: ')) eventType = line.slice(7).trim();
            if (line.startsWith('data: '))  dataStr   = line.slice(6).trim();
          }
          if (dataStr) {
            processEvent(eventType, dataStr);
            // Auto-mark step 0 as running after plan arrives
            if (eventType === 'plan_ready' && !planEmitted) {
              planEmitted = true;
              steps = steps.map(s => s.index === 0 ? { ...s, status: 'running' } : s);
              updateLast({ steps: [...steps] });
            }
          }
        }
      }
    } catch {
      updateLast({ text: 'Connection error. Is the backend running on port 8000?', streaming: false });
      setLoading(false);
    }
  };

  return (
    <div className="h-full w-[440px] glass-dark border-l border-white/5 flex flex-col">
      {/* Header */}
      <div className="px-6 py-4 border-b border-white/5 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Bot size={15} className="text-cyan-400" />
          <span className="text-[10px] font-bold uppercase tracking-widest text-slate-400">AI Assistant</span>
        </div>
        <div className="w-2 h-2 rounded-full bg-cyan-500 animate-pulse shadow-[0_0_8px_#06b6d4]" />
      </div>

      {/* Messages */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto p-5 space-y-5">
        {history.length === 0 && (
          <div className="text-center pt-20">
            <Bot size={36} className="text-slate-700 mx-auto mb-3" />
            <p className="text-[11px] text-slate-600">Find jobs, match your resume, track applications...</p>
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
              <div className={h.role === 'user' ? 'max-w-[80%]' : 'w-full'}>

                {/* Step timeline — appears as soon as plan is ready */}
                {h.role === 'bot' && h.steps && h.steps.length > 0 && (
                  <StepTimeline steps={h.steps} intentSummary={h.intentSummary} />
                )}

                {/* Message bubble */}
                {(h.text || h.streaming) && (
                  <div className={`mt-2 px-4 py-3 rounded-2xl text-xs leading-relaxed
                    ${h.role === 'user'
                      ? 'bg-cyan-500 text-black font-semibold rounded-br-sm'
                      : 'bg-white/5 text-slate-300 border border-white/5 rounded-bl-sm'
                    }`}>
                    {h.role === 'bot' ? (
                      h.text ? (
                        <div className="
                            [&>p]:mb-2 [&>p:last-child]:mb-0
                            [&>ul]:list-disc [&>ul]:pl-4 [&>ul]:mb-2
                            [&>ol]:list-decimal [&>ol]:pl-4 [&>ol]:mb-2
                            [&_li]:mb-0.5
                            [&>h1]:text-sm [&>h1]:font-bold [&>h1]:mb-1
                            [&>h2]:text-xs [&>h2]:font-bold [&>h2]:mb-1
                            [&>h3]:text-xs [&>h3]:font-semibold [&>h3]:mb-1
                            [&_strong]:text-white
                            [&>pre]:bg-black/30 [&>pre]:p-2 [&>pre]:rounded-lg [&>pre]:overflow-x-auto [&>pre]:text-[11px]
                            [&_code]:bg-black/30 [&_code]:px-1 [&_code]:rounded">
                          <ReactMarkdown>{h.text}</ReactMarkdown>
                        </div>
                      ) : (
                        <span className="text-slate-600 italic">Thinking...</span>
                      )
                    ) : (
                      h.text
                    )}
                    {/* Blinking cursor while streaming */}
                    {h.streaming && h.text && (
                      <span className="inline-block w-[2px] h-[13px] bg-cyan-400 ml-[2px] align-middle animate-pulse rounded-full" />
                    )}
                  </div>
                )}

                {/* Matched job cards */}
                {h.jobs && h.jobs.length > 0 && (
                  <div className="mt-3 space-y-2">
                    <p className="text-[9px] uppercase tracking-widest text-cyan-400 font-bold px-1">
                      {h.jobs.length} Matched Jobs
                    </p>
                    {h.jobs.slice(0, 5).map((job, ji) => (
                      <motion.div
                        key={ji}
                        initial={{ opacity: 0, y: 4 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{ delay: ji * 0.07 }}
                        className="glass rounded-xl p-3 flex items-center gap-3 hover:bg-white/[0.05] transition-all"
                      >
                        <div className={`w-9 h-9 rounded-xl flex items-center justify-center text-[11px] font-black flex-shrink-0
                          ${job.score >= 85 ? 'bg-cyan-500/15 text-cyan-400' : 'bg-blue-500/15 text-blue-400'}`}>
                          {job.score}
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="text-xs font-semibold text-white/90 truncate">{job.title}</div>
                          <div className="text-[10px] text-slate-500 truncate">{job.company}</div>
                        </div>
                        <a href={job.link} target="_blank" rel="noopener noreferrer"
                           className="text-cyan-400 hover:text-white transition-colors flex-shrink-0">
                          <ExternalLink size={12} />
                        </a>
                      </motion.div>
                    ))}
                    {h.jobs.length > 5 && (
                      <p className="text-[9px] text-slate-600 text-center">+{h.jobs.length - 5} more in dashboard</p>
                    )}
                  </div>
                )}
              </div>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>

      {/* Input */}
      <div className="p-4 border-t border-white/5 flex gap-2 items-center">
        <input type="file" id="resume-upload" className="hidden" accept=".pdf,.doc,.docx" onChange={handleUpload} />
        <button
          onClick={() => document.getElementById('resume-upload')?.click()}
          className="p-3 bg-white/5 text-slate-400 rounded-xl hover:bg-white/10 hover:text-cyan-400 transition-all"
        >
          <Paperclip size={16} />
        </button>
        <input
          value={msg}
          onChange={e => setMsg(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && !e.shiftKey && send()}
          placeholder="Ask me anything..."
          disabled={loading}
          className="flex-1 bg-white/5 border border-white/10 rounded-xl px-4 py-3 text-xs outline-none focus:border-cyan-500/50 transition-all placeholder:text-slate-600 disabled:opacity-40"
        />
        <button
          onClick={send}
          disabled={loading}
          className="px-4 py-3 bg-gradient-to-r from-cyan-500 to-blue-500 text-black rounded-xl hover:opacity-90 transition-all disabled:opacity-40"
        >
          <Send size={15} />
        </button>
      </div>
    </div>
  );
}
