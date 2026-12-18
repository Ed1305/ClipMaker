import { useState } from "react";
import { Link } from "react-router-dom";
import { Plus, Trash2, Loader2 } from "lucide-react";
import { api } from "../api";
import type { Account } from "../types";
import { Button, PageHeader, cx, usePoll, useToast, PLATFORM_COLOR, PLATFORM_LABEL } from "../ui";

const PLATFORMS: { key: string; label: string; note: string }[] = [
  { key: "youtube", label: "YouTube", note: "Posts vertical clips as Shorts. Needs your Google OAuth desktop client in Settings." },
  { key: "tiktok", label: "TikTok", note: "Content Posting API. Until TikTok audits your app, posts are private (only you can see them)." },
  { key: "meta", label: "Instagram + Facebook", note: "One Meta sign-in connects your Facebook Pages and the Instagram Professional accounts linked to them." },
];

export default function Accounts() {
  const toast = useToast();
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [busy, setBusy] = useState("");
  usePoll(async () => setAccounts(await api.accounts()), 5000);

  async function connect(key: string) {
    setBusy(key);
    try {
      if (key === "meta") {
        const s = await api.settings();
        if (!s.meta_app_id) throw new Error("Add your Meta App ID in Settings > Posting apps first.");
        if (!window.cm) throw new Error("Meta sign-in needs the desktop app.");
        const token = await window.cm.metaLogin(s.meta_app_id, s.meta_graph_version);
        const r = await api.connectMeta(token);
        toast(`Connected ${r.accounts.length} Facebook/Instagram account(s)`);
      } else {
        const { state, auth_url } = await api.connect(key);
        window.cm ? await window.cm.openExternal(auth_url) : window.open(auth_url);
        toast("Finish signing in in your browser…", "info");
        for (let i = 0; i < 300; i++) {
          await new Promise((r) => setTimeout(r, 1000));
          const st = await api.connectStatus(state);
          if (st.status === "done") { toast(`${PLATFORM_LABEL[key]} connected`); break; }
          if (st.status === "error") throw new Error(st.error);
        }
      }
      setAccounts(await api.accounts());
    } catch (e: any) { toast(e.message, "err"); } finally { setBusy(""); }
  }

  return (
    <div className="mx-auto max-w-5xl px-10 py-8">
      <PageHeader title="Accounts" sub="Connect the places you post to. Tokens are stored in Windows Credential Manager." />
      <div className="grid grid-cols-3 gap-4">
        {PLATFORMS.map((p) => (
          <div key={p.key} className="flex flex-col rounded-2xl border border-ink-800 bg-ink-900 p-5">
            <div className="mb-2 flex items-center gap-2 font-semibold text-white">
              {p.key === "meta" ? <><span className="h-3 w-3 rounded-full bg-pink-500" /><span className="h-3 w-3 rounded-full bg-blue-500" /></> : <span className={cx("h-3 w-3 rounded-full", PLATFORM_COLOR[p.key])} />}{p.label}
            </div>
            <p className="mb-4 flex-1 text-xs leading-relaxed text-ink-400">{p.note}</p>
            <Button onClick={() => connect(p.key)} disabled={!!busy}>{busy === p.key ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}Connect</Button>
          </div>
        ))}
      </div>
      <p className="mt-3 text-xs text-ink-500">Each platform needs a developer app of your own (free). The README walks through it, and the keys go in <Link to="/settings" className="text-accent hover:underline">Settings → Posting apps</Link>.</p>

      <h2 className="mb-3 mt-10 text-sm font-semibold uppercase tracking-wide text-ink-400">Connected</h2>
      {accounts.length === 0 ? <div className="rounded-2xl border border-dashed border-ink-700 p-8 text-center text-sm text-ink-500">Nothing connected yet.</div> : (
        <div className="divide-y divide-ink-800 rounded-2xl border border-ink-800 bg-ink-900">
          {accounts.map((a) => (
            <div key={a.id} className="flex items-center gap-4 px-5 py-3">
              {a.avatar ? <img src={a.avatar} className="h-9 w-9 rounded-full" /> : <div className={cx("h-9 w-9 rounded-full", PLATFORM_COLOR[a.platform])} />}
              <div className="flex-1"><div className="text-sm font-medium text-white">{a.name}</div><div className="text-xs text-ink-400">{PLATFORM_LABEL[a.platform]}</div></div>
              <span className={cx("text-xs", a.status === "connected" ? "text-emerald-300" : "text-amber-300")}>{a.status === "connected" ? "Connected" : "Reconnect needed"}</span>
              <Button size="sm" variant="ghost" onClick={async () => { if (confirm(`Disconnect ${a.name}?`)) { await api.disconnect(a.id); setAccounts(await api.accounts()); } }}><Trash2 className="h-4 w-4" /></Button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
