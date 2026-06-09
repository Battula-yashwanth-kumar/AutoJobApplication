import { LayoutDashboard, MessageSquare, Briefcase, Settings, ClipboardList, Zap } from 'lucide-react';
import NotificationBell from './NotificationBell';

const NAV = [
  { icon: LayoutDashboard, label: 'Dashboard',    id: 'dashboard' },
  { icon: Briefcase,       label: 'Jobs',          id: 'jobs' },
  { icon: ClipboardList,   label: 'Applications',  id: 'applications' },
  { icon: Zap,             label: 'Apply Control', id: 'apply' },
  { icon: MessageSquare,   label: 'Chat',          id: 'chat' },
  { icon: Settings,        label: 'Settings',      id: 'settings' },
];

interface Props { active: string; onNav: (id: string) => void; }

export default function Sidebar({ active, onNav }: Props) {
  return (
    <aside className="h-full w-16 flex flex-col items-center py-6 gap-2 glass-dark border-r border-white/5">
      {/* Logo */}
      <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-cyan-400 to-blue-500 flex items-center justify-center text-black font-black text-sm mb-8 animate-glow">
        J
      </div>

      {NAV.map(({ icon: Icon, label, id }) => (
        <button
          key={id}
          onClick={() => onNav(id)}
          title={label}
          className={`w-10 h-10 rounded-xl flex items-center justify-center transition-all duration-300
            ${active === id
              ? 'bg-cyan-500/15 text-cyan-400 shadow-[0_0_12px_rgba(34,211,238,0.2)]'
              : 'text-slate-500 hover:text-slate-300 hover:bg-white/5'
            }`}
        >
          <Icon size={18} />
        </button>
      ))}

      {/* Bottom spacer + notification bell + avatar */}
      <div className="mt-auto flex flex-col items-center gap-3">
        <NotificationBell />
        <div className="w-8 h-8 rounded-full bg-gradient-to-br from-slate-600 to-slate-700 border border-white/10" />
      </div>
    </aside>
  );
}
