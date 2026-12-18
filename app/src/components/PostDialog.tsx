import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Send, CalendarClock } from "lucide-react";
import { api } from "../api";
import type { Account, Clip } from "../types";
import { Button, Field, Modal, Segmented, Select, inputCls, cx, useToast, PLATFORM_LABEL, PLATFORM_COLOR } from "../ui";

function localInput(d: Date) {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

export default function PostDialog({ clip, open, onClose, defaultWhen }: { clip: Clip | null; open: boolean; onClose: () => void; defaultWhen?: Date }) {
  const toast = useToast();
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [sel, setSel] = useState<string[]>([]);
  const [title, setTitle] = useState("");
  const [desc, setDesc] = useState("");
  const [privacy, setPrivacy] = useState("public");
  const [mode, setMode] = useState("now");
  const [when, setWhen] = useState(localInput(new Date(Date.now() + 3600_000)));
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open || !clip) return;
    api.accounts().then(setAccounts);
    setTitle(clip.title);
    setDesc([clip.description, (clip.hashtags || []).join(" ")].filter(Boolean).join("\n\n"));
    if (defaultWhen) { setMode("later"); setWhen(localInput(defaultWhen)); } else setMode("now");
    api.settings().then((s) => setPrivacy(s.default_privacy || "public"));
  }, [open, clip]);

  async function submit() {
    if (!clip) return;
    const ts = mode === "now" ? null : new Date(when).getTime() / 1000;
    if (ts && ts < Date.now() / 1000) return toast("Pick a time in the future", "err");
    setBusy(true);
    try {
      await api.createPosts({ clip_id: clip.id, account_ids: sel, title, description: desc, privacy, publish_at: ts });
      toast(mode === "now" ? "Posting started. Track it in Calendar." : "Scheduled. ClickMaker must be open or in the tray at that time.");
      onClose();
    } catch (e: any) { toast(e.message, "err"); } finally { setBusy(false); }
  }

  return (
    <Modal open={open} onClose={onClose} title="Post clip" wide
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button variant="primary" disabled={!sel.length} loading={busy} onClick={submit}>{mode === "now" ? <><Send className="h-4 w-4" />Post now</> : <><CalendarClock className="h-4 w-4" />Schedule</>}</Button></>}>
      {accounts.length === 0 ? (
        <div className="py-6 text-center text-sm text-ink-400">No social accounts connected yet. <Link to="/accounts" onClick={onClose} className="text-accent hover:underline">Connect YouTube, TikTok, Instagram or Facebook</Link></div>
      ) : (
        <div className="grid grid-cols-[1fr_1.3fr] gap-6">
          <div className="space-y-2">
            <div className="text-xs font-medium uppercase tracking-wide text-ink-400">Post to</div>
            {accounts.map((a) => (
              <button key={a.id} onClick={() => setSel((s) => s.includes(a.id) ? s.filter((x) => x !== a.id) : [...s, a.id])}
                className={cx("flex w-full items-center gap-3 rounded-xl border px-3 py-2.5 text-left transition-colors", sel.includes(a.id) ? "border-accent bg-accent/10" : "border-ink-700 hover:border-ink-500")}>
                {a.avatar ? <img src={a.avatar} className="h-8 w-8 rounded-full" /> : <div className={cx("h-8 w-8 rounded-full", PLATFORM_COLOR[a.platform])} />}
                <div className="min-w-0"><div className="truncate text-sm text-white">{a.name}</div><div className="text-[11px] text-ink-400">{PLATFORM_LABEL[a.platform]}{a.status !== "connected" && <span className="ml-1 text-amber-300">· reconnect needed</span>}</div></div>
              </button>
            ))}
            <p className="pt-2 text-[11px] leading-relaxed text-ink-500">YouTube and TikTok get the UHD render, Instagram and Facebook get 1080p (they downscale anything bigger).</p>
          </div>
          <div className="space-y-4">
            <Field label="Title"><input value={title} maxLength={100} onChange={(e) => setTitle(e.target.value)} className={inputCls} /></Field>
            <Field label="Description & hashtags"><textarea value={desc} rows={6} onChange={(e) => setDesc(e.target.value)} className={inputCls} /></Field>
            <Field label="Visibility" hint="TikTok apps that haven't passed TikTok's audit can only post privately."><Select value={privacy} onChange={setPrivacy} options={[["public", "Public"], ["unlisted", "Unlisted (YouTube) / Followers (TikTok)"], ["private", "Private"]]} /></Field>
            <Field label="When">
              <div className="flex items-center gap-3"><Segmented value={mode} onChange={setMode} options={[["now", "Now"], ["later", "Schedule"]]} />
                {mode === "later" && <input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} className={cx(inputCls, "w-auto")} />}</div>
            </Field>
          </div>
        </div>
      )}
    </Modal>
  );
}
