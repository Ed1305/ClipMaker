import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Sparkles, FileText, Save, AlertTriangle, ArrowLeft } from "lucide-react";
import { api, mediaUrl } from "../api";
import type { BrandKit, Probe, Recipe, Toggles, Settings } from "../types";
import { Button, Field, Select, Segmented, Toggle, inputCls, fmtDur, fmtBytes, useToast, cx, PromptDialog } from "../ui";

export const GENRES = ["Auto", "Podcast", "Church", "Motivational speech", "Q&A", "Commentary", "Marketing", "Webinar", "Academic", "Listicle", "Product reviews", "How-to", "Comedy", "Sports commentary", "News", "Vlog", "Gaming", "Others"];
export const LENGTHS: [string, string][] = [["auto", "Auto (0–3 min)"], ["<30s", "Under 30s"], ["30-60s", "30–60s"], ["60-90s", "60–90s"], ["90s-3m", "90s–3 min"]];
const LANGS: [string, string][] = [["auto", "Detect automatically"], ["en", "English"], ["fr", "French"], ["pt", "Portuguese"], ["es", "Spanish"], ["sw", "Swahili"], ["af", "Afrikaans"], ["zu", "Zulu"], ["ln", "Lingala"], ["de", "German"]];

const parseT = (s: string) => { const p = s.split(":").map(Number); return p.reduce((a, b) => a * 60 + (isNaN(b) ? 0 : b), 0); };
const fmtT = (sec: number) => fmtDur(sec * 1000);

export default function NewProject() {
  const nav = useNavigate();
  const toast = useToast();
  const { state } = useLocation() as { state?: { path: string; probe: Probe } };
  const [recipes, setRecipes] = useState<Recipe[]>([]);
  const [kits, setKits] = useState<BrandKit[]>([]);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [recipeId, setRecipeId] = useState("");
  const [kitId, setKitId] = useState("");
  const [title, setTitle] = useState("");
  const [model, setModel] = useState("smart");
  const [prompt, setPrompt] = useState("");
  const [genre, setGenre] = useState("Auto");
  const [length, setLength] = useState("auto");
  const [aspect, setAspect] = useState("9:16");
  const [layout, setLayout] = useState("auto");
  const [lang, setLang] = useState("auto");
  const [subs, setSubs] = useState("en");
  const [maxClips, setMaxClips] = useState(0);
  const [keywords, setKeywords] = useState("");
  const [useRange, setUseRange] = useState(false);
  const [range, setRange] = useState<[number, number]>([0, 0]);
  const [toggles, setToggles] = useState<Toggles>({ captions: true, hook: true, filler_removal: false, silence_removal: false, reframe: true, music: false });
  const [srt, setSrt] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [naming, setNaming] = useState(false);

  const probe = state?.probe;
  const durS = Math.floor((probe?.duration_ms || 0) / 1000);

  useEffect(() => {
    if (!state) { nav("/"); return; }
    setTitle(state.path.split(/[\\/]/).pop()!.replace(/\.[^.]+$/, ""));
    setRange([0, Math.floor(state.probe.duration_ms / 1000)]);
    Promise.all([api.recipes(), api.brandKits(), api.settings()]).then(([r, k, s]) => {
      setRecipes(r); setKits(k); setSettings(s);
      setSubs(s.subtitle_language === "spoken" ? "spoken" : "en");
      const def = r.find((x) => x.is_default) || r[0];
      if (def) applyRecipe(def);
      setKitId((k.find((x) => x.is_default) || k[0])?.id || "");
    });
  }, []);

  function applyRecipe(r: Recipe) {
    setRecipeId(r.id);
    const c = r.recipe.clipping || {};
    setModel(c.model || "smart"); setGenre(c.genre || "Auto"); setLength(c.clip_length || "auto"); setPrompt(c.prompt || "");
    setAspect(r.recipe.aspect || "9:16");
    setToggles((t) => ({ ...t, ...(r.recipe.toggles || {}) }));
  }

  const aiNote = useMemo(() => {
    if (!settings) return "";
    if (settings.ai_provider === "offline") return "No AI provider set: the built-in offline picker will be used. Add Claude, OpenAI or Ollama in Settings for much better picks.";
    return "";
  }, [settings]);

  const body = () => ({
    path: state!.path, title, language: lang, recipe_id: recipeId, brand_kit_id: kitId, srt_path: srt,
    curation: { subtitles: subs, model, genre, clip_length: length, prompt, max_clips: maxClips, range: useRange ? range : null,
      topic_keywords: keywords.split(",").map((s) => s.trim()).filter(Boolean) },
    render: { aspect, layout, toggles },
  });

  async function submit() {
    setBusy(true);
    try {
      const p = await api.createProject(body());
      nav(`/project/${p.id}`);
    } catch (e: any) { toast(e.message, "err"); setBusy(false); }
  }

  async function saveRecipe(name: string) {
    await api.createRecipe({ name, recipe: { clipping: { model, genre, clip_length: length, prompt }, toggles, aspect } });
    setRecipes(await api.recipes());
    toast("Recipe saved");
  }

  if (!probe) return null;
  const set = (k: keyof Toggles) => (v: boolean) => setToggles((t) => ({ ...t, [k]: v }));

  return (
    <div className="mx-auto max-w-6xl px-10 py-8">
      <button onClick={() => nav("/")} className="mb-4 flex items-center gap-1.5 text-sm text-ink-400 hover:text-white"><ArrowLeft className="h-4 w-4" />Back</button>
      <div className="grid grid-cols-[1fr_380px] gap-8">
        <div className="space-y-6">
          <div>
            <input value={title} onChange={(e) => setTitle(e.target.value)} className="w-full bg-transparent text-2xl font-bold text-white focus:outline-none" />
            <div className="mt-1 text-sm text-ink-400">{probe.width}×{probe.height} · {probe.fps} fps · {fmtDur(probe.duration_ms)} · {fmtBytes(probe.size_bytes)} · {probe.vcodec}{probe.is_uhd && <span className="ml-2 rounded bg-accent/15 px-1.5 py-0.5 text-[11px] font-bold text-accent">UHD</span>}</div>
            {probe.warnings.map((w) => <div key={w} className="mt-2 flex items-center gap-2 text-xs text-amber-300"><AlertTriangle className="h-3.5 w-3.5" />{w}</div>)}
          </div>

          <section className="rounded-2xl border border-ink-800 bg-ink-900 p-5">
            <h3 className="mb-3 text-sm font-semibold text-white">Recipe</h3>
            <div className="flex flex-wrap gap-2">
              {recipes.map((r) => (
                <button key={r.id} onClick={() => applyRecipe(r)}
                  className={cx("rounded-xl border px-3.5 py-2 text-sm transition-colors", recipeId === r.id ? "border-accent bg-accent/10 text-white" : "border-ink-700 text-ink-300 hover:border-ink-500")}>
                  {r.name}{!r.is_builtin && <span className="ml-1.5 text-[10px] text-ink-500">custom</span>}
                </button>
              ))}
            </div>
          </section>

          <section className="space-y-4 rounded-2xl border border-ink-800 bg-ink-900 p-5">
            <div className="flex items-center justify-between"><h3 className="text-sm font-semibold text-white">Clipping</h3>
              <Segmented value={model} onChange={setModel} options={[["smart", "AI picks"], ["basic", "Offline picker"]]} /></div>
            {aiNote && model === "smart" && <div className="rounded-lg border border-amber-500/25 bg-amber-500/5 px-3 py-2 text-xs text-amber-200">{aiNote}</div>}
            <Field label="Prompt (optional)" hint="Describe moments to find, e.g. “every time he talks about faith and fear”. Leave empty for the most viral moments.">
              <textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} rows={2} className={inputCls} placeholder="Find the moments where…" />
            </Field>
            <div className="grid grid-cols-3 gap-4">
              <Field label="Genre"><Select value={genre} onChange={setGenre} options={GENRES} /></Field>
              <Field label="Clip length"><Select value={length} onChange={setLength} options={LENGTHS} /></Field>
              <Field label="Number of clips"><Select value={String(maxClips)} onChange={(v) => setMaxClips(Number(v))} options={[["0", "Auto"], ...[3, 5, 8, 10, 15, 20, 30].map((n) => [String(n), String(n)] as [string, string])]} /></Field>
            </div>
            <Field label="Topic keywords (optional, comma separated)"><input value={keywords} onChange={(e) => setKeywords(e.target.value)} className={inputCls} placeholder="grace, healing, money" /></Field>
            <div>
              <Toggle checked={useRange} onChange={setUseRange} label="Only clip part of the video" hint="Set a start and end time" />
              {useRange && (
                <div className="mt-2 grid grid-cols-2 gap-4">
                  <Field label="From"><input defaultValue={fmtT(range[0])} onBlur={(e) => setRange([Math.min(parseT(e.target.value), range[1] - 10), range[1]])} className={inputCls} /></Field>
                  <Field label="To"><input defaultValue={fmtT(range[1])} onBlur={(e) => setRange([range[0], Math.min(durS, Math.max(parseT(e.target.value), range[0] + 10))])} className={inputCls} /></Field>
                </div>
              )}
            </div>
          </section>
        </div>

        <aside className="space-y-5">
          <div className="overflow-hidden rounded-2xl border border-ink-800 bg-black">
            <video src={mediaUrl(state!.path)} controls preload="metadata" className="aspect-video w-full" />
          </div>
          <section className="space-y-4 rounded-2xl border border-ink-800 bg-ink-900 p-5">
            <Field label="Aspect ratio"><Segmented value={aspect} onChange={setAspect} options={[["9:16", "9:16 Vertical"], ["1:1", "1:1"], ["16:9", "16:9"]]} /></Field>
            <Field label="Layout"><Select value={layout} onChange={setLayout} options={[["auto", "Auto (AI chooses per clip)"], ["fill", "Fill (follow speaker)"], ["split", "Split (two speakers)"], ["fit", "Fit (blurred background)"]]} /></Field>
            <Field label="Brand kit"><Select value={kitId} onChange={setKitId} options={kits.map((k) => [k.id, k.name] as [string, string])} /></Field>
            <Field label="Spoken language"><Select value={lang} onChange={setLang} options={LANGS} /></Field>
            <Field label="Subtitles" hint={subs === "en" ? "Speech in another language is translated to English by Whisper. A mix (preacher and interpreter) works too." : undefined}>
              <Select value={subs} onChange={setSubs} options={[["en", "English (translated if needed)"], ["spoken", "Same as the spoken language"]]} />
            </Field>
            <div className="divide-y divide-ink-800">
              <Toggle checked={toggles.captions} onChange={set("captions")} label="Animated captions" />
              <Toggle checked={toggles.hook} onChange={set("hook")} label="Hook title (first 3s)" />
              <Toggle checked={toggles.reframe} onChange={set("reframe")} label="Auto reframe" hint="Follows the speaker" />
              <Toggle checked={toggles.filler_removal} onChange={set("filler_removal")} label="Remove filler words" hint="um, uh, erm" />
              <Toggle checked={toggles.silence_removal} onChange={set("silence_removal")} label="Remove pauses" hint="Jump-cut gaps over 0.6s" />
              <Toggle checked={toggles.music} onChange={set("music")} label="Background music" hint="From your brand kit" />
            </div>
            <div className="flex items-center justify-between rounded-lg bg-ink-850 px-3 py-2 text-xs text-ink-400">
              <span className="flex items-center gap-2"><FileText className="h-4 w-4" />{srt ? srt.split(/[\\/]/).pop() : "Have subtitles? Use your SRT"}</span>
              <button className="text-accent hover:underline" onClick={async () => setSrt(srt ? null : (await window.cm?.pickFile([{ name: "Subtitles", extensions: ["srt"] }])) || null)}>{srt ? "Remove" : "Choose"}</button>
            </div>
          </section>
          <Button variant="primary" size="lg" className="w-full" loading={busy} onClick={submit}><Sparkles className="h-5 w-5" />Get clips</Button>
          <Button variant="ghost" size="sm" className="w-full" onClick={() => setNaming(true)}><Save className="h-4 w-4" />Save these settings as a recipe</Button>
        </aside>
      </div>
      <PromptDialog open={naming} title="Save recipe" label="Recipe name" initial="My recipe" onSubmit={saveRecipe} onClose={() => setNaming(false)} />
    </div>
  );
}
