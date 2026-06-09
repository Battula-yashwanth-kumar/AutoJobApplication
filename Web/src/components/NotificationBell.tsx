import { useState, useEffect, useRef } from 'react';
import { Bell, X, CheckCheck } from 'lucide-react';
import axios from 'axios';

interface Notification {
  id: string;
  type: string;
  title: string;
  body: string;
  metadata: Record<string, unknown>;
  is_read: boolean;
  created_at: string;
}

export default function NotificationBell() {
  const [open, setOpen]                     = useState(false);
  const [notifications, setNotifications]   = useState<Notification[]>([]);
  const [unreadCount, setUnreadCount]       = useState(0);
  const dropdownRef                         = useRef<HTMLDivElement>(null);

  // ── SSE live stream ─────────────────────────────────────────────────────────
  useEffect(() => {
    const es = new EventSource('http://localhost:8000/api/notifications/stream');

    es.addEventListener('init', (e: MessageEvent) => {
      const data = JSON.parse(e.data);
      setUnreadCount(data.unread_count ?? 0);
    });

    es.addEventListener('notification', (e: MessageEvent) => {
      const n: Notification = JSON.parse(e.data);
      setNotifications(prev => [n, ...prev.slice(0, 49)]);
      if (!n.is_read) setUnreadCount(c => c + 1);
    });

    return () => es.close();
  }, []);

  // ── Initial load ─────────────────────────────────────────────────────────────
  useEffect(() => {
    axios.get<Notification[]>('http://localhost:8000/api/notifications?limit=20')
      .then(r => {
        setNotifications(r.data);
        setUnreadCount(r.data.filter(n => !n.is_read).length);
      })
      .catch(() => {});
  }, []);

  // ── Close on outside click ───────────────────────────────────────────────────
  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  // ── Actions ───────────────────────────────────────────────────────────────────
  const markAllRead = () => {
    axios.post('http://localhost:8000/api/notifications/read-all').then(() => {
      setNotifications(prev => prev.map(n => ({ ...n, is_read: true })));
      setUnreadCount(0);
    });
  };

  const markOne = (id: string) => {
    axios.post(`http://localhost:8000/api/notifications/${id}/read`).then(() => {
      setNotifications(prev => prev.map(n => n.id === id ? { ...n, is_read: true } : n));
      setUnreadCount(c => Math.max(0, c - 1));
    });
  };

  // ── Helpers ───────────────────────────────────────────────────────────────────
  const isFailure = (type: string) => /failed|error|script/.test(type);

  const typeColor = (type: string) => {
    if (/applied|submitted/.test(type))   return 'text-green-400';
    if (/matched/.test(type))             return 'text-cyan-400';
    if (isFailure(type))                  return 'text-red-400';
    if (/referral|connection/.test(type)) return 'text-purple-400';
    return 'text-slate-400';
  };

  const failureCount = notifications.filter(n => !n.is_read && isFailure(n.type)).length;

  const relTime = (iso: string) => {
    const mins = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
    if (mins < 1)  return 'just now';
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24)  return `${hrs}h ago`;
    return `${Math.floor(hrs / 24)}d ago`;
  };

  return (
    <div className="relative" ref={dropdownRef}>
      {/* Bell button */}
      <button
        onClick={() => setOpen(o => !o)}
        title="Notifications"
        className="relative w-10 h-10 flex items-center justify-center rounded-xl text-slate-500 hover:text-slate-300 hover:bg-white/5 transition-all"
      >
        <Bell size={18} />
        {unreadCount > 0 && (
          <span className={`absolute top-1.5 right-1.5 min-w-[16px] h-4 rounded-full text-[9px] font-bold text-black flex items-center justify-center px-1 animate-pulse
            ${failureCount > 0 ? 'bg-red-500' : 'bg-cyan-500'}`}>
            {unreadCount > 99 ? '99+' : unreadCount}
          </span>
        )}
      </button>

      {/* Dropdown */}
      {open && (
        <div className="absolute left-12 top-0 w-80 glass-dark border border-white/10 rounded-2xl shadow-2xl z-50 overflow-hidden">
          {/* Header */}
          <div className="flex items-center justify-between px-4 py-3 border-b border-white/5">
            <span className="text-[10px] font-bold text-slate-300 uppercase tracking-widest">
              Notifications
            </span>
            <div className="flex items-center gap-2">
              {unreadCount > 0 && (
                <button
                  onClick={markAllRead}
                  title="Mark all read"
                  className="text-slate-500 hover:text-cyan-400 transition-colors"
                >
                  <CheckCheck size={14} />
                </button>
              )}
              <button
                onClick={() => setOpen(false)}
                className="text-slate-500 hover:text-slate-300 transition-colors"
              >
                <X size={14} />
              </button>
            </div>
          </div>

          {/* List */}
          <div className="max-h-80 overflow-y-auto">
            {notifications.length === 0 ? (
              <p className="text-center text-slate-500 text-xs py-10">No notifications yet</p>
            ) : (
              <>
                {/* ── Action needed (failures) ──────────────────────────────── */}
                {notifications.some(n => isFailure(n.type)) && (
                  <>
                    <div className="px-4 py-1.5 bg-red-500/10 border-b border-red-500/20 flex items-center gap-1.5">
                      <span className="w-1.5 h-1.5 rounded-full bg-red-400 animate-pulse" />
                      <span className="text-[9px] font-bold uppercase tracking-widest text-red-400">
                        Action needed — fix script
                      </span>
                    </div>
                    {notifications.filter(n => isFailure(n.type)).map(n => (
                      <div
                        key={n.id}
                        onClick={() => !n.is_read && markOne(n.id)}
                        className={`px-4 py-3 border-b border-red-500/10 cursor-pointer hover:bg-red-500/5 transition-colors ${
                          !n.is_read ? 'bg-red-500/5' : ''
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex-1 min-w-0">
                            <p className="text-[11px] font-semibold truncate text-red-400">
                              {n.title || n.type.replace(/_/g, ' ')}
                            </p>
                            <p className="text-[11px] text-slate-400 mt-0.5 line-clamp-2">{n.body}</p>
                            {n.metadata?.log_file && (
                              <p className="text-[9px] text-slate-600 mt-0.5 font-mono truncate">
                                Log: {String(n.metadata.log_file)}
                              </p>
                            )}
                          </div>
                          <div className="flex flex-col items-end gap-1 shrink-0">
                            <span className="text-[10px] text-slate-600">{relTime(n.created_at)}</span>
                            {!n.is_read && <span className="w-1.5 h-1.5 rounded-full bg-red-400" />}
                          </div>
                        </div>
                      </div>
                    ))}
                    <div className="px-4 py-1.5 bg-white/[0.02] border-b border-white/5">
                      <span className="text-[9px] font-bold uppercase tracking-widest text-slate-500">
                        Activity
                      </span>
                    </div>
                  </>
                )}

                {/* ── Regular notifications ─────────────────────────────────── */}
                {notifications.filter(n => !isFailure(n.type)).map(n => (
                  <div
                    key={n.id}
                    onClick={() => !n.is_read && markOne(n.id)}
                    className={`px-4 py-3 border-b border-white/5 cursor-pointer hover:bg-white/5 transition-colors ${
                      !n.is_read ? 'bg-cyan-500/5' : ''
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex-1 min-w-0">
                        <p className={`text-[11px] font-semibold truncate ${typeColor(n.type)}`}>
                          {n.title || n.type.replace(/_/g, ' ')}
                        </p>
                        <p className="text-[11px] text-slate-400 mt-0.5 line-clamp-2">{n.body}</p>
                      </div>
                      <div className="flex flex-col items-end gap-1 shrink-0">
                        <span className="text-[10px] text-slate-600">{relTime(n.created_at)}</span>
                        {!n.is_read && <span className="w-1.5 h-1.5 rounded-full bg-cyan-400" />}
                      </div>
                    </div>
                  </div>
                ))}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
