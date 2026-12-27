import { useEffect, useState } from "react";
import { Bot, Mic, Cpu, Share2, Monitor, FolderOpen } from "lucide-react";
import { api } from "../api";
import type { Settings, SystemInfo } from "../types";
import { Button, Field, PageHeader, Segmented, Select, Toggle, inputCls, useToast } from "../ui";

function Section({ icon, title, children }: { icon: React.ReactNode; title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-ink-800 bg-ink-900 p-6">
      <h2 className="mb-5 flex items-center gap-2 font-semibold text-white">{icon}{title}</h2>
      <div className="space-y-4">{children}</div>
    </section>
  );
}

function Secret({ label, value, onChange, hint }: { label: string; value: string; onChange: (v: string) => void; hint?: string }) {
  return <Field label={label} hint={hint}><input type="password" value={value} onChange={(e) => onChange(e.target.value)} placeholder="Not set" className={inputCls} autoComplete="off" /></Field>;
}

export default function SettingsPage() {
  const toast = useToast();
  const [s, setS] = useState<Settings | null>(null);
  const [sys, setSys] = useState<SystemInfo | null>(null);
  const [aiResult, setAiResult] = useState("");
  const [login, setLogin] = useState(false);
  const [dirty, setDirty] = useState(false);
  useEffect(() => {
    api.settings().then(setS);
    api.system().then(setSys).catch(() => {});
    window.cm?.loginItem().then(setLogin);
  }, []);
  if (!s) return <div className="p-10 text-ink-500">Loading…</div>;
  const set = (k: string) => (v: any) => { setS({ ...s, [k]: v }); setDirty(true); };
  const save = async () => { setS(await api.saveSettings(s)); setDirty(false); toast("Settings saved"); };

  return (
    <div className="mx-auto max-w-4xl space-y-6 px-10 py-8 pb-24">
      <PageHeader title="Settings" right={<Button variant="primary" disabled={!dirty} onClick={save}>Save changes</Button>} />

      <Section icon={<Bot className="h-5 w-5 text-accent" />} title="Clip AI">
        <Field label="Provider" hint="Picks moments, scores virality and writes titles, hooks and hashtags. Offline uses built-in rules and needs no internet.">
          <Segmented value={s.ai_provider} onChange={set("ai_provider")} options={[["anthropic", "Claude"], ["openai", "OpenAI"], ["ollama", "Ollama (local)"], ["offline", "Offline"]]} />
        </Field>
        {s.ai_provider === "anthropic" && <div className="grid grid-cols-2 gap-4">
          <Secret label="Claude API key" value={s.anthropic_api_key} onChange={set("anthropic_api_key")} hint="console.anthropic.com → API keys" />
          <Field label="Model"><input value={s.anthropic_model} onChange={(e) => set("anthropic_model")(e.target.value)} className={inputCls} /></Field>
        </div>}
        {s.ai_provider === "openai" && <div className="grid grid-cols-2 gap-4">
          <Secret label="OpenAI API key" value={s.openai_api_key} onChange={set("openai_api_key")} />
          <Field label="Model"><input value={s.openai_model} onChange={(e) => set("openai_model")(e.target.value)} className={inputCls} /></Field>
        </div>}
        {s.ai_provider === "ollama" && <div className="grid grid-cols-2 gap-4">
          <Field label="Ollama URL"><input value={s.ollama_url} onChange={(e) => set("ollama_url")(e.target.value)} className={inputCls} /></Field>
          <Field label="Model" hint="e.g. llama3.1:8b, qwen2.5:14b"><input value={s.ollama_model} onChange={(e) => set("ollama_model")(e.target.value)} className={inputCls} /></Field>
        </div>}
        {s.ai_provider !== "offline" && <div className="flex items-center gap-3">
          <Button size="sm" onClick={async () => { if (dirty) await save(); setAiResult("Testing…"); setAiResult((await api.testAI()).result); }}>Test connection</Button>
          <span className="text-sm text-ink-400">{aiResult}</span>
        </div>}
      </Section>

      <Section icon={<Mic className="h-5 w-5 text-accent" />} title="Transcription">
        <Field label="Engine"><Segmented value={s.transcriber} onChange={set("transcriber")} options={[["local", "On this PC (Whisper)"], ["openai", "OpenAI cloud"]]} /></Field>
        <Field label="Transcript language" hint="Clips have no subtitles; the transcript is only used to pick the best moments and write titles. English: speech in French or any other language is translated to English. You can still change this per video.">
          <Segmented value={s.subtitle_language} onChange={set("subtitle_language")} options={[["en", "English"], ["spoken", "Same as spoken"]]} />
        </Field>
        {s.transcriber === "local" ? <div className="grid grid-cols-2 gap-4">
          <Field label="Whisper model" hint="Runs on the CPU with AMD cards. 'small' is a good balance; 'medium' translates French to English noticeably better and is about 2–3× slower. Downloaded once on first use.">
            <Select value={s.whisper_model} onChange={set("whisper_model")} options={[["tiny", "tiny (fastest)"], ["base", "base"], ["small", "small (recommended)"], ["medium", "medium (better translation)"], ["distil-large-v3", "distil-large-v3 (English speech only)"], ["large-v3", "large-v3 (best, slowest)"]]} />
          </Field>
          <Field label="Device"><Select value={s.whisper_device} onChange={set("whisper_device")} options={[["auto", "Auto"], ["cpu", "CPU"], ["cuda", "NVIDIA GPU (CUDA)"]]} /></Field>
          <Field label="Speed" hint="Faster skips Whisper's search for the best wording (about 1.4× quicker, slightly less accurate).">
            <Select value={String(s.whisper_beam)} onChange={(v) => set("whisper_beam")(Number(v))} options={[["5", "Accurate"], ["1", "Faster"]]} />
          </Field>
        </div> : <>
          <Secret label="OpenAI API key" value={s.openai_api_key} onChange={set("openai_api_key")} hint="Uses whisper-1 with word timestamps. Audio is uploaded in 10-minute chunks." />
        </>}
      </Section>

      <Section icon={<Cpu className="h-5 w-5 text-accent" />} title="Video export">
        <div className="grid grid-cols-2 gap-4">
          <Field label="Encoder" hint={sys ? `Detected: ${Object.entries(sys.encoders).filter(([, v]) => v).map(([k]) => k.toUpperCase()).join(", ") || "none"} · UHD uses ${sys.uhd_encoder}` : ""}>
            <Select value={s.encoder} onChange={set("encoder")} options={[["auto", "Auto (GPU first)"], ["amf", "AMD AMF"], ["nvenc", "NVIDIA NVENC"], ["qsv", "Intel Quick Sync"], ["cpu", "CPU (x264/x265)"]]} />
          </Field>
          <Field label="Codec" hint="H.264 plays everywhere. HEVC is half the size at UHD; ClickMaker switches to HEVC automatically if your GPU can't do 4K H.264.">
            <Select value={s.codec} onChange={set("codec")} options={[["h264", "H.264"], ["hevc", "HEVC (H.265)"]]} />
          </Field>
          <Field label="Default export quality"><Select value={s.export_quality} onChange={set("export_quality")} options={[["uhd", "4K UHD (2160×3840)"], ["1080", "1080p (1080×1920)"], ["native", "Native crop"]]} /></Field>
          <Field label="Export folder">
            <div className="flex gap-2"><input value={s.export_dir} onChange={(e) => set("export_dir")(e.target.value)} className={inputCls} />
              <Button onClick={async () => { const d = await window.cm?.pickFolder(); if (d) set("export_dir")(d); }}><FolderOpen className="h-4 w-4" /></Button></div>
          </Field>
        </div>
        <Toggle checked={s.loudnorm} onChange={set("loudnorm")} label="Normalise loudness to -14 LUFS" hint="The level TikTok, Reels and Shorts expect" />
      </Section>

      <Section icon={<Share2 className="h-5 w-5 text-accent" />} title="Posting apps">
        <p className="text-xs leading-relaxed text-ink-400">Your own developer credentials for each platform. See README → “Posting setup” for the step-by-step.</p>
        <div className="grid grid-cols-2 gap-4">
          <Field label="Google OAuth client ID" hint="Desktop app type, YouTube Data API v3 enabled"><input value={s.google_client_id} onChange={(e) => set("google_client_id")(e.target.value)} className={inputCls} /></Field>
          <Secret label="Google client secret" value={s.google_client_secret} onChange={set("google_client_secret")} />
          <Field label="TikTok client key" hint="Redirect URI: http://127.0.0.1:*/callback/"><input value={s.tiktok_client_key} onChange={(e) => set("tiktok_client_key")(e.target.value)} className={inputCls} /></Field>
          <Secret label="TikTok client secret" value={s.tiktok_client_secret} onChange={set("tiktok_client_secret")} />
          <Field label="Meta App ID" hint="Facebook Login, redirect …/connect/login_success.html"><input value={s.meta_app_id} onChange={(e) => set("meta_app_id")(e.target.value)} className={inputCls} /></Field>
          <Secret label="Meta App secret" value={s.meta_app_secret} onChange={set("meta_app_secret")} hint="Lets ClickMaker swap for never-expiring Page tokens" />
          <Field label="Graph API version"><input value={s.meta_graph_version} onChange={(e) => set("meta_graph_version")(e.target.value)} className={inputCls} /></Field>
          <Field label="Default visibility"><Select value={s.default_privacy} onChange={set("default_privacy")} options={[["public", "Public"], ["unlisted", "Unlisted"], ["private", "Private"]]} /></Field>
        </div>
      </Section>

      <Section icon={<Monitor className="h-5 w-5 text-accent" />} title="App">
        <Toggle checked={login} onChange={async (v) => setLogin(await window.cm!.loginItem(v))} label="Start with Windows (in the tray)" hint="Needed for scheduled posts to go out on time" />
        {sys && <div className="rounded-lg bg-ink-850 p-3 font-mono text-[11px] leading-relaxed text-ink-400">
          <div>{sys.ffmpeg}</div><div>Data: {sys.data_dir}</div><div>CPU threads: {sys.cpu_count}</div>
        </div>}
      </Section>
    </div>
  );
}
