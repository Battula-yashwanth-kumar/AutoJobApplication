import { useState, useEffect } from 'react';
import axios from 'axios';
import {
  KeyRound, CheckCircle2, Circle, Pencil, Trash2,
  Eye, EyeOff, Plus, RefreshCw, Save, X,
} from 'lucide-react';

// ── Platform catalogue ────────────────────────────────────────────────────────

interface PlatformDef {
  key: string;
  label: string;
  type: 'portal' | 'ats' | 'scraper' | 'api';
  note?: string;
  emailLabel?: string;    // custom label for the "email" field
  passwordLabel?: string; // custom label for the "password" field
}

const PLATFORMS: PlatformDef[] = [
  // Portal platforms — login required to auto-apply
  { key: 'linkedin',        label: 'LinkedIn',         type: 'portal' },
  { key: 'naukri',          label: 'Naukri',           type: 'portal' },
  { key: 'indeed',          label: 'Indeed',           type: 'portal' },
  { key: 'internshala',     label: 'Internshala',      type: 'portal' },
  { key: 'wellfound',       label: 'Wellfound',        type: 'portal' },
  { key: 'foundit',         label: 'Foundit',          type: 'portal', note: 'formerly Monster India' },
  { key: 'shine',           label: 'Shine',            type: 'portal' },
  { key: 'timesjobs',       label: 'TimesJobs',        type: 'portal' },
  { key: 'hirist',          label: 'Hirist',           type: 'portal', note: 'hirist.tech' },
  // ATS platforms — optional, used for company-specific portals
  { key: 'workday',         label: 'Workday',          type: 'ats',    note: 'company-specific login' },
  { key: 'greenhouse',      label: 'Greenhouse',       type: 'ats',    note: 'usually no login needed' },
  { key: 'lever',           label: 'Lever',            type: 'ats',    note: 'usually no login needed' },
  { key: 'icims',           label: 'iCIMS',            type: 'ats',    note: 'company-specific login' },
  { key: 'taleo',           label: 'Taleo',            type: 'ats',    note: 'company-specific login' },
  { key: 'smartrecruiters', label: 'SmartRecruiters',  type: 'ats',    note: 'usually no login needed' },
  { key: 'ashby',           label: 'Ashby',            type: 'ats',    note: 'usually no login needed' },
  // Scraper accounts — dedicated dummy accounts used for scraping only
  {
    key: 'linkedin_scraper',
    label: 'LinkedIn (Scraper)',
    type: 'scraper',
    note: 'Separate dummy account — DO NOT use your main LinkedIn. Used to scrape job listings via Playwright.',
  },
  // API keys — stored as email=key_id, password=secret_key
  {
    key: 'adzuna',
    label: 'Adzuna API',
    type: 'api',
    note: 'Free — 100 calls/day. Register at developer.adzuna.com',
    emailLabel:    'App ID',
    passwordLabel: 'App Key',
  },
];

// ── Types ─────────────────────────────────────────────────────────────────────

interface StoredAccount {
  platform: string;
  email: string;
  extra_data_keys: string[];
  updated_at: string | null;
}

interface FormState {
  platform: string;
  email: string;
  password: string;
  showPass: boolean;
}

const API = 'http://localhost:8000';

// ── Component ─────────────────────────────────────────────────────────────────

export default function AccountManager() {
  const [accounts, setAccounts]   = useState<StoredAccount[]>([]);
  const [loading, setLoading]     = useState(false);
  const [saving, setSaving]       = useState(false);
  const [deleting, setDeleting]   = useState<string | null>(null);
  const [form, setForm]           = useState<FormState | null>(null);
  const [toast, setToast]         = useState<{ msg: string; ok: boolean } | null>(null);

  const fetchAccounts = () => {
    setLoading(true);
    axios.get<{ accounts: StoredAccount[] }>(`${API}/api/accounts`)
      .then(r => setAccounts(r.data.accounts))
      .catch(() => {})
      .finally(() => setLoading(false));
  };

  useEffect(() => { fetchAccounts(); }, []);

  const showToast = (msg: string, ok = true) => {
    setToast({ msg, ok });
    setTimeout(() => setToast(null), 3000);
  };

  const storedFor = (key: string) =>
    accounts.find(a => a.platform === key) ?? null;

  const openForm = (key: string) => {
    const stored = storedFor(key);
    setForm({ platform: key, email: stored?.email ?? '', password: '', showPass: false });
  };

  const handleSave = () => {
    if (!form) return;
    if (!form.email.trim()) {
      const def = PLATFORMS.find(p => p.key === form.platform);
      showToast(`${def?.emailLabel ?? 'Email'} is required`, false);
      return;
    }
    if (!form.password.trim()) {
      const def = PLATFORMS.find(p => p.key === form.platform);
      showToast(`${def?.passwordLabel ?? 'Password'} is required`, false);
      return;
    }
    setSaving(true);
    axios.post(`${API}/api/accounts`, {
      platform: form.platform,
      email:    form.email.trim(),
      password: form.password,
    })
      .then(() => {
        showToast(`Saved credentials for ${form.platform}`);
        setForm(null);
        fetchAccounts();
      })
      .catch(e => showToast(e.response?.data?.detail ?? 'Save failed', false))
      .finally(() => setSaving(false));
  };

  const handleDelete = (key: string) => {
    if (!confirm(`Remove stored credentials for "${key}"?`)) return;
    setDeleting(key);
    axios.delete(`${API}/api/accounts/${key}`)
      .then(() => {
        showToast(`Removed ${key}`);
        fetchAccounts();
      })
      .catch(e => showToast(e.response?.data?.detail ?? 'Delete failed', false))
      .finally(() => setDeleting(null));
  };

  const relTime = (iso: string | null) => {
    if (!iso) return '';
    const mins = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h ago`;
    return `${Math.floor(hrs / 24)}d ago`;
  };

  // Active platform def for the open form (for custom labels)
  const activeDef = form ? PLATFORMS.find(p => p.key === form.platform) : null;

  const portalPlatforms  = PLATFORMS.filter(p => p.type === 'portal');
  const atsPlatforms     = PLATFORMS.filter(p => p.type === 'ats');
  const scraperPlatforms = PLATFORMS.filter(p => p.type === 'scraper');
  const apiPlatforms     = PLATFORMS.filter(p => p.type === 'api');

  return (
    <div className="p-8 pb-20 max-w-4xl mx-auto">

      {/* Toast */}
      {toast && (
        <div className={`fixed top-6 right-6 z-50 px-4 py-3 rounded-xl text-sm font-semibold shadow-xl
          ${toast.ok ? 'bg-green-500/20 border border-green-500/30 text-green-400'
                     : 'bg-red-500/20 border border-red-500/30 text-red-400'}`}>
          {toast.msg}
        </div>
      )}

      {/* Header */}
      <header className="mb-8 flex justify-between items-end">
        <div>
          <h1 className="text-4xl font-black tracking-tighter text-white mb-1">
            ACCOUNT<span className="text-cyan-400">MANAGER</span>
          </h1>
          <p className="text-slate-500 font-mono text-[10px]">PLATFORM CREDENTIALS — ENCRYPTED IN DB</p>
        </div>
        <button
          onClick={fetchAccounts}
          className={`flex items-center gap-2 text-[10px] uppercase tracking-widest font-bold px-4 py-2 rounded-xl transition-all
            ${loading ? 'text-slate-500' : 'text-cyan-400 hover:bg-cyan-500/10'}`}
        >
          <RefreshCw size={12} className={loading ? 'animate-spin' : ''} />
          {loading ? 'Loading…' : 'Refresh'}
        </button>
      </header>

      {/* Naming convention callout */}
      <div className="glass-dark border border-cyan-500/20 rounded-2xl p-4 mb-8">
        <div className="flex items-start gap-3">
          <KeyRound size={14} className="text-cyan-400 mt-0.5 shrink-0" />
          <div>
            <p className="text-[11px] font-bold text-cyan-400 uppercase tracking-widest mb-1">Naming Convention</p>
            <p className="text-[12px] text-slate-400 leading-relaxed">
              Platform keys are all <span className="text-white font-mono">lowercase</span> with no spaces
              (e.g. <span className="font-mono text-cyan-300">linkedin</span>,{' '}
              <span className="font-mono text-cyan-300">naukri</span>,{' '}
              <span className="font-mono text-cyan-300">linkedin_scraper</span>).
              Passwords are encrypted with Fernet before storage — they are never stored in plain text.
            </p>
          </div>
        </div>
      </div>

      {/* Inline edit form */}
      {form && (
        <div className="glass-dark border border-cyan-500/30 rounded-2xl p-6 mb-6">
          <div className="flex items-center justify-between mb-4">
            <p className="text-[11px] font-bold text-cyan-400 uppercase tracking-widest">
              {storedFor(form.platform) ? 'Edit' : 'Add'} — <span className="font-mono">{form.platform}</span>
            </p>
            <button onClick={() => setForm(null)} className="text-slate-500 hover:text-slate-300">
              <X size={14} />
            </button>
          </div>

          {/* Warning banner for scraper accounts */}
          {activeDef?.type === 'scraper' && (
            <div className="mb-4 px-3 py-2 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-400 text-[11px]">
              Use a <strong>dedicated dummy account</strong> — NOT your main account.
              LinkedIn blocks accounts used for automated scraping.
            </div>
          )}

          {/* Info banner for API key platforms */}
          {activeDef?.type === 'api' && activeDef.key === 'adzuna' && (
            <div className="mb-4 px-3 py-2 rounded-xl bg-blue-500/10 border border-blue-500/20 text-blue-400 text-[11px]">
              Get free keys at{' '}
              <span className="font-mono text-blue-300">developer.adzuna.com</span>
              {' '}→ Register → My Apps → Create App.
              Free tier: 100 API calls/day.
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div className="col-span-2 sm:col-span-1">
              <label className="block text-[10px] uppercase tracking-widest text-slate-500 mb-1">
                {activeDef?.emailLabel ?? 'Email / Username'}
              </label>
              <input
                type={activeDef?.type === 'api' ? 'text' : 'email'}
                value={form.email}
                onChange={e => setForm(f => f && ({ ...f, email: e.target.value }))}
                placeholder={activeDef?.emailLabel ? `Enter ${activeDef.emailLabel}` : 'you@example.com'}
                className="w-full bg-white/5 border border-white/10 rounded-xl px-3 py-2 text-sm text-white
                  placeholder:text-slate-600 focus:outline-none focus:border-cyan-500/50"
              />
            </div>
            <div className="col-span-2 sm:col-span-1">
              <label className="block text-[10px] uppercase tracking-widest text-slate-500 mb-1">
                {activeDef?.passwordLabel ?? 'Password'}
              </label>
              <div className="relative">
                <input
                  type={form.showPass ? 'text' : 'password'}
                  value={form.password}
                  onChange={e => setForm(f => f && ({ ...f, password: e.target.value }))}
                  placeholder={
                    storedFor(form.platform)
                      ? `••••••• (leave blank to keep)`
                      : activeDef?.passwordLabel
                        ? `Enter ${activeDef.passwordLabel}`
                        : 'Enter password'
                  }
                  className="w-full bg-white/5 border border-white/10 rounded-xl px-3 py-2 pr-10 text-sm text-white
                    placeholder:text-slate-600 focus:outline-none focus:border-cyan-500/50"
                />
                <button
                  type="button"
                  onClick={() => setForm(f => f && ({ ...f, showPass: !f.showPass }))}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300"
                >
                  {form.showPass ? <EyeOff size={14} /> : <Eye size={14} />}
                </button>
              </div>
            </div>
          </div>
          <div className="flex gap-2 mt-4">
            <button
              onClick={handleSave}
              disabled={saving}
              className="flex items-center gap-2 text-[10px] uppercase tracking-widest font-bold px-4 py-2
                rounded-xl bg-cyan-500/15 border border-cyan-500/30 text-cyan-400 hover:bg-cyan-500/25 transition-all disabled:opacity-50"
            >
              <Save size={12} />
              {saving ? 'Saving…' : 'Save'}
            </button>
            <button
              onClick={() => setForm(null)}
              className="text-[10px] uppercase tracking-widest font-bold px-4 py-2
                rounded-xl text-slate-500 hover:text-slate-300 hover:bg-white/5 transition-all"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {/* Portal Platforms */}
      <Section
        title="Job Portal Platforms"
        subtitle="Login required — auto-apply navigates through these portals"
        platforms={portalPlatforms}
        accounts={accounts}
        form={form}
        deleting={deleting}
        onEdit={openForm}
        onDelete={handleDelete}
        relTime={relTime}
      />

      <div className="mt-8" />

      {/* Scraper Accounts */}
      <Section
        title="Scraper Accounts"
        subtitle="Dedicated dummy accounts used for job scraping — keep separate from your main accounts"
        platforms={scraperPlatforms}
        accounts={accounts}
        form={form}
        deleting={deleting}
        onEdit={openForm}
        onDelete={handleDelete}
        relTime={relTime}
        accentColor="amber"
      />

      <div className="mt-8" />

      {/* API Keys */}
      <Section
        title="API Keys"
        subtitle="Third-party service keys — email field = key ID, password field = secret key"
        platforms={apiPlatforms}
        accounts={accounts}
        form={form}
        deleting={deleting}
        onEdit={openForm}
        onDelete={handleDelete}
        relTime={relTime}
        accentColor="violet"
      />

      <div className="mt-8" />

      {/* ATS Platforms */}
      <Section
        title="ATS Platforms"
        subtitle="Optional — only needed if a company's ATS requires pre-login"
        platforms={atsPlatforms}
        accounts={accounts}
        form={form}
        deleting={deleting}
        onEdit={openForm}
        onDelete={handleDelete}
        relTime={relTime}
      />
    </div>
  );
}

// ── Section sub-component ─────────────────────────────────────────────────────

function Section({
  title, subtitle, platforms, accounts, form, deleting, onEdit, onDelete, relTime, accentColor = 'cyan',
}: {
  title: string;
  subtitle: string;
  platforms: PlatformDef[];
  accounts: StoredAccount[];
  form: FormState | null;
  deleting: string | null;
  onEdit: (key: string) => void;
  onDelete: (key: string) => void;
  relTime: (iso: string | null) => string;
  accentColor?: 'cyan' | 'amber' | 'violet';
}) {
  const accent = {
    cyan:   { label: 'text-cyan-300', bg: 'bg-cyan-500/10', btn: 'text-cyan-400 hover:bg-cyan-500/10 border-cyan-500/20' },
    amber:  { label: 'text-amber-300', bg: 'bg-amber-500/10', btn: 'text-amber-400 hover:bg-amber-500/10 border-amber-500/20' },
    violet: { label: 'text-violet-300', bg: 'bg-violet-500/10', btn: 'text-violet-400 hover:bg-violet-500/10 border-violet-500/20' },
  }[accentColor];

  // Resolve the column header label for each platform
  const emailColLabel = (p: PlatformDef) => p.emailLabel ?? 'Email / Username';

  return (
    <div>
      <div className="mb-3">
        <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">{title}</p>
        <p className="text-[10px] text-slate-600 mt-0.5">{subtitle}</p>
      </div>
      <div className="glass-dark rounded-2xl border border-white/5 overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-white/5">
              {['Platform', 'Key (DB name)', 'ID / Email', 'Last updated', ''].map(h => (
                <th key={h} className="text-left px-4 py-3 text-[10px] uppercase tracking-widest text-slate-500 font-bold">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {platforms.map(p => {
              const stored    = accounts.find(a => a.platform === p.key) ?? null;
              const isEditing = form?.platform === p.key;
              return (
                <tr
                  key={p.key}
                  className={`border-b border-white/5 transition-colors
                    ${isEditing ? 'bg-cyan-500/5' : 'hover:bg-white/5'}`}
                >
                  {/* Platform name */}
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      {stored
                        ? <CheckCircle2 size={13} className="text-green-400 shrink-0" />
                        : <Circle      size={13} className="text-slate-600 shrink-0" />}
                      <span className="font-semibold text-slate-200">{p.label}</span>
                    </div>
                    {p.note && (
                      <p className="text-[10px] text-slate-600 ml-5 mt-0.5">{p.note}</p>
                    )}
                  </td>

                  {/* Key */}
                  <td className="px-4 py-3">
                    <span className={`font-mono text-[11px] ${accent.label} ${accent.bg} px-2 py-0.5 rounded-md`}>
                      {p.key}
                    </span>
                  </td>

                  {/* Email / App ID */}
                  <td className="px-4 py-3 text-slate-400 text-[12px] max-w-[180px] truncate">
                    {stored
                      ? <span title={emailColLabel(p)}>{stored.email}</span>
                      : <span className="text-slate-600 italic">not configured</span>}
                  </td>

                  {/* Updated at */}
                  <td className="px-4 py-3 text-slate-600 text-[11px]">
                    {stored ? relTime(stored.updated_at) : '—'}
                  </td>

                  {/* Actions */}
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-1 justify-end">
                      <button
                        onClick={() => onEdit(p.key)}
                        title={stored ? 'Edit credentials' : 'Add credentials'}
                        className={`flex items-center gap-1 text-[10px] uppercase tracking-widest font-bold
                          px-3 py-1.5 rounded-lg transition-all
                          ${stored
                            ? 'text-slate-400 hover:text-white hover:bg-white/5'
                            : `${accent.btn} border`}`}
                      >
                        {stored ? <Pencil size={11} /> : <Plus size={11} />}
                        {stored ? 'Edit' : 'Add'}
                      </button>
                      {stored && (
                        <button
                          onClick={() => onDelete(p.key)}
                          disabled={deleting === p.key}
                          title="Remove credentials"
                          className="w-7 h-7 flex items-center justify-center rounded-lg
                            text-slate-600 hover:text-red-400 hover:bg-red-500/10 transition-all
                            disabled:opacity-40"
                        >
                          <Trash2 size={12} />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
