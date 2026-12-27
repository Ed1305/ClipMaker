import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Radio, Plug, Mic, FolderOpen, Share2, Flag, FlagOff, CheckCircle2, AlertTriangle, Loader2, Circle } from "lucide-react";
import { api } from "../api";
import type { Account, BrandKit, ObsSession, ObsStatus, Recipe, Settings } from "../types";
import { Button, Field, PageHeader, Select, Toggle, inputCls, useToast, usePoll, fmtDur, cx, PLATFORM_LABEL } from "../ui";

const LANGS: [string, string][] = [["auto", "Detect automatically"], ["fr", "French"], ["en", "English"], ["ln", "Lingala"], ["sw", "Swahili"], ["pt", "Portuguese"]];

function Section({ icon, title, children }: { icon: React.ReactNode; title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-ink-800 bg-ink-900 p-6">
      <h2 className="mb-5 flex items-center gap-2 font-semibold text-white">{icon}{title}</h2>
      <div className="space-y-4">{children}</div>
    </section>
  );
}

function SessionCard({ s, live }: { s: ObsSession; live?: boolean }) {
  const nav = useNavigate();
  const toast = useToast();
  const recording = s.state === "recording";
  const mark = async (kind: "start" | "end") => {
    try { const m = await api.obsMark(kind); toast(`Sermon ${kind} marked at ${fmtDur(m.t_ms)}`); } catch (e: any) { toast(e.message, "err"); }
  };
  const starts = s.marks.filter((m) => m.kind === "start"), ends = s.marks.filter((m) => m.kind === "end");
  return (
    <div className="rounded-xl border border-ink-800 bg-ink-850 p-4">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 text-sm font-semibold text-white">
          {recording ? <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-red-500" />
            : s.state === "done" ? <CheckCircle2 className="h-4 w-4 text-emerald-400" />
            : s.state === "failed" ? <AlertTriangle className="h-4 w-4 text-red-400" />
            : <Loader2 className="h-4 w-4 animate-spin text-accent" />}
          {s.message}
        </div>
        {recording && s.elapsed_ms != null && <span className="font-mono text-sm text-ink-300">{fmtDur(s.elapsed_ms)}</span>}
      </div>
      <div className="mt-2 space-y-1 text-xs text-ink-400">
        {s.path && <div className="truncate">File: {s.path}</div>}
        {s.words > 0 && <div>{s.translating ? "Translated to English" : "Transcribed"}: {fmtDur(s.transcribed_ms)} so far ({s.words} words)</div>}
        {(starts.length > 0 || ends.length > 0) && <div>Sermon: {starts.length ? fmtDur(starts[0].t_ms) : "start of recording"} → {ends.length ? fmtDur(ends[ends.length - 1].t_ms) : "end of recording"}</div>}
        {s.export_dir && <div className="truncate">Saved to: {s.export_dir}</div>}
        {s.posts > 0 && <div>{s.posts} posts scheduled. Check or delete them in Calendar before they go out.</div>}
      </div>
      {live && recording && (
        <div className="mt-3 flex gap-2">
          <Button size="sm" onClick={() => mark("start")}><Flag className="h-4 w-4" />Sermon starts now</Button>
          <Button size="sm" onClick={() => mark("end")}><FlagOff className="h-4 w-4" />Sermon ends now</Button>
          <span className="self-center text-[11px] text-ink-500">or Ctrl+Alt+S / Ctrl+Alt+E, even while OBS is in front</span>
        </div>
      )}
      <div className="mt-3 flex gap-2">
        {s.project_id && <Button size="sm" variant="ghost" onClick={() => nav(`/project/${s.project_id}`)}>Open clips</Button>}
        {s.export_dir && <Button size="sm" variant="ghost" onClick={() => window.cm?.openPath(s.export_dir!)}><FolderOpen className="h-4 w-4" />Open folder</Button>}
      </div>
    </div>
  );
}

export default function ObsPage() {
  const toast = useToast();
  const [s, setS] = useState<Settings | null>(null);
  const [st, setSt] = useState<ObsStatus | null>(null);
  const [recipes, setRecipes] = useState<Recipe[]>([]);
  const [kits, setKits] = useState<BrandKit[]>([]);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [dirty, setDirty] = useState(false);
  useEffect(() => {
    api.settings().then(setS);
    api.recipes().then(setRecipes);
    api.brandKits().then(setKits);
    api.accounts().then(setAccounts).catch(() => {});
  }, []);
  usePoll(async () => setSt(await api.obsStatus()), 1500);
  if (!s) return <div className="p-10 text-ink-500">Loading…</div>;
  const set = (k: string) => (v: any) => { setS({ ...s, [k]: v }); setDirty(true); };
  const save = async () => { setS(await api.saveSettings(s)); setDirty(false); toast("OBS settings saved"); };
  const picked: string[] = s.obs_post_accounts || [];
  const togglePick = (id: string) => set("obs_post_accounts")(picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id]);

  const conn = !st ? null : !st.enabled ? ["Off", "text-ink-400"] : st.state === "connected" ? [`Connected · ${st.obs_version}`, "text-emerald-300"]
    : st.state === "error" ? [st.error, "text-red-300"] : ["Connecting to OBS…", "text-ink-300"];
  const liveLine = st?.state === "connected" && st.streaming ? (st.recording ? (st.auto_recording ? "Live · recording alongside the stream for clips" : "Live · recording") : "Live · not recording") : "";

  return (
    <div className="mx-auto max-w-4xl space-y-6 px-10 py-8 pb-24">
      <PageHeader title="OBS live" sub="Clip the live service straight from OBS: no upload, nothing extra to press. Clips are saved on this PC and can post after the service."
        right={<Button variant="primary" disabled={!dirty} onClick={save}>Save changes</Button>} />

      <Section icon={<Plug className="h-5 w-5 text-accent" />} title="Connection">
        <Toggle checked={!!s.obs_enabled} onChange={set("obs_enabled")} label="Connect to OBS" hint="In OBS: Tools → WebSocket Server Settings → tick Enable WebSocket server. Port and password are on the same screen." />
        <div className="grid grid-cols-3 gap-4">
          <Field label="Address"><input value={s.obs_host} onChange={(e) => set("obs_host")(e.target.value)} className={inputCls} /></Field>
          <Field label="Port"><input value={s.obs_port} onChange={(e) => set("obs_port")(Number(e.target.value) || 4455)} className={inputCls} /></Field>
          <Field label="Password"><input type="password" value={s.obs_password} onChange={(e) => set("obs_password")(e.target.value)} placeholder="Not set" className={inputCls} autoComplete="off" /></Field>
        </div>
        {conn && <div className="flex items-center gap-3 text-sm"><Circle className={cx("h-2.5 w-2.5 fill-current", conn[1])} /><span className={conn[1]}>{conn[0]}</span>
          {st?.enabled && <Button size="sm" variant="ghost" onClick={async () => { if (dirty) await save(); await api.obsReconnect(); }}>Reconnect</Button>}</div>}
        {liveLine && <div className="flex items-center gap-2 text-sm text-red-300"><span className="h-2.5 w-2.5 animate-pulse rounded-full bg-red-500" />{liveLine}</div>}
      </Section>

      {st?.session && <Section icon={<Radio className="h-5 w-5 text-red-400" />} title="This recording"><SessionCard s={st.session} live /></Section>}

      <Section icon={<Mic className="h-5 w-5 text-accent" />} title="During the service">
        <Toggle checked={!!s.obs_follow_stream} onChange={set("obs_follow_stream")} label="Follow the live stream" hint="When you click Start Streaming in OBS, ClipMaker asks OBS to record alongside the stream (the stream itself doesn't change). When you stop streaming, it stops that recording and makes the clips. Recordings go to OBS's recording folder." />
        <Toggle checked={!!s.obs_auto} onChange={set("obs_auto")} label="Make clips from every recording" hint="Also clip recordings you start yourself with Start Recording." />
        <Toggle checked={!!s.obs_live} onChange={set("obs_live")} label="Transcribe during the service" hint="So the clips are ready a few minutes after the stream ends. Needs OBS's Recording Format set to MKV or Hybrid MP4 (plain MP4 can only be read once it's finished). ClipMaker runs below OBS in priority; turn this off if OBS still drops frames." />
        <div className="grid grid-cols-3 gap-4">
          <Field label="Spoken language"><Select value={s.obs_language} onChange={set("obs_language")} options={LANGS} /></Field>
          <Field label="Recipe" hint="How clips are picked and styled"><Select value={s.obs_recipe_id} onChange={set("obs_recipe_id")} options={[["", "Default recipe (Church)"], ...recipes.map((r) => [r.id, r.name] as [string, string])]} /></Field>
          <Field label="Brand kit"><Select value={s.obs_brand_kit_id} onChange={set("obs_brand_kit_id")} options={[["", "Default brand kit"], ...kits.map((k) => [k.id, k.name] as [string, string])]} /></Field>
        </div>
        <p className="text-xs text-ink-400">The transcript follows Settings → Transcription ({s.subtitle_language === "en" ? "English, translated if needed" : "same as spoken"}). Mark the sermon with the buttons above or Ctrl+Alt+S / Ctrl+Alt+E so worship and announcements aren't clipped.</p>
      </Section>

      <Section icon={<FolderOpen className="h-5 w-5 text-accent" />} title="When the clips are ready">
        <Toggle checked={!!s.obs_save} onChange={set("obs_save")} label="Save the clips on this PC" />
        {s.obs_save && <div className="grid grid-cols-3 gap-4">
          <Field label="Folder" hint="A dated folder is made inside it for each service">
            <div className="flex gap-2"><input value={s.obs_save_dir} onChange={(e) => set("obs_save_dir")(e.target.value)} placeholder={`${s.export_dir}\\OBS`} className={inputCls} />
              <Button onClick={async () => { const d = await window.cm?.pickFolder(); if (d) set("obs_save_dir")(d); }}><FolderOpen className="h-4 w-4" /></Button></div>
          </Field>
          <Field label="Quality"><Select value={s.obs_save_quality} onChange={set("obs_save_quality")} options={[["1080", "1080p"], ["uhd", "4K UHD"], ["native", "Native crop"]]} /></Field>
          <Field label="How many"><Select value={String(s.obs_export_count)} onChange={(v) => set("obs_export_count")(Number(v))} options={[["0", "All clips"], ...[3, 5, 8, 10].map((n) => [String(n), `Best ${n}`] as [string, string])]} /></Field>
        </div>}
      </Section>

      <Section icon={<Share2 className="h-5 w-5 text-accent" />} title="Post after the service">
        <Toggle checked={!!s.obs_post} onChange={set("obs_post")} label="Schedule the best clips to post" hint="They're added to Calendar as scheduled posts, so you can still change or delete them before they go out." />
        {s.obs_post && <>
          {accounts.length === 0 ? <p className="text-xs text-amber-200">Connect an account on the Accounts page first.</p> :
            <div className="flex flex-wrap gap-2">{accounts.map((a) => (
              <button key={a.id} onClick={() => togglePick(a.id)} className={cx("rounded-xl border px-3 py-1.5 text-sm", picked.includes(a.id) ? "border-accent bg-accent/10 text-white" : "border-ink-700 text-ink-300")}>
                {a.name} <span className="text-[11px] text-ink-500">{PLATFORM_LABEL[a.platform]}</span>
              </button>))}</div>}
          <div className="grid grid-cols-3 gap-4">
            <Field label="How many clips"><Select value={String(s.obs_post_count)} onChange={(v) => set("obs_post_count")(Number(v))} options={[1, 2, 3, 4, 5].map((n) => [String(n), String(n)] as [string, string])} /></Field>
            <Field label="First post" hint="After the clips are ready"><Select value={String(s.obs_post_delay_min)} onChange={(v) => set("obs_post_delay_min")(Number(v))} options={[["15", "15 minutes later"], ["30", "30 minutes later"], ["60", "1 hour later"], ["120", "2 hours later"], ["240", "4 hours later"]]} /></Field>
            <Field label="Then one every"><Select value={String(s.obs_post_gap_min)} onChange={(v) => set("obs_post_gap_min")(Number(v))} options={[["60", "hour"], ["120", "2 hours"], ["240", "4 hours"], ["720", "12 hours"], ["1440", "day"]]} /></Field>
          </div>
          <p className="text-xs text-ink-400">Visibility uses your default in Settings → Posting apps ({s.default_privacy}). Keep the app open or in the tray so the posts go out.</p>
        </>}
      </Section>

      {st && st.history.length > 0 && <Section icon={<CheckCircle2 className="h-5 w-5 text-accent" />} title="Recent recordings">
        {st.history.map((h) => <SessionCard key={h.id} s={h} />)}
      </Section>}
    </div>
  );
}
