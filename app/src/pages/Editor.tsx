import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Play, Save, RefreshCw, Download, SlidersHorizontal, Send, Undo2 } from "lucide-react";
import { downloadClips } from "../download";
import { api, mediaUrl, waitJob } from "../api";
import type { BrandKit, Clip, ClipEdit, Job, Project } from "../types";
import { Bar, Button, Field, Segmented, Select, Toggle, inputCls, cx, fmtDur, useToast } from "../ui";
import ExportDialog from "../components/ExportDialog";
import PostDialog from "../components/PostDialog";

type W = [number, number, string];
const MARGIN = 20000;

function rangesFromKept(words: W[], kept: Set<number>): [number, number][] {
  const out: [number, number][] = [];
  [...kept].sort((a, b) => a - b).forEach((i) => {
    const [s, e] = words[i];
    const last = out[out.length - 1];
    if (last && (kept.has(i - 1) || s - last[1] < 300)) last[1] = e;
    else out.push([s, e]);
  });
  return out.map(([s, e]) => [Math.max(0, s - 120), e + 200]);
}

export default function Editor() {
  const { id } = useParams();
  const nav = useNavigate();
  const toast = useToast();
  const [clip, setClip] = useState<Clip | null>(null);
  const [project, setProject] = useState<Project | null>(null);
  const [kit, setKit] = useState<BrandKit | null>(null);
  const [words, setWords] = useState<W[]>([]);
  const [kept, setKept] = useState<Set<number>>(new Set());
  const [history, setHistory] = useState<Set<number>[]>([]);
  const [edit, setEdit] = useState<ClipEdit>({});
  const [hook, setHook] = useState("");
  const [tab, setTab] = useState("hook");
  const [job, setJob] = useState<Job | null>(null);
  const [dirty, setDirty] = useState(false);
  const [exp, setExp] = useState(false);
  const [post, setPost] = useState(false);
  const video = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    (async () => {
      const c = await api.clip(id!);
      const p = await api.project(c.project_id);
      const [t, kits] = await Promise.all([api.transcript(p.id), api.brandKits()]);
      setClip(c); setProject(p); setEdit(c.edit || {}); setHook(c.edit?.hook_text ?? c.hook_text ?? "");
      setKit(kits.find((k) => k.id === p.brand_kit_id) || kits.find((k) => k.is_default) || kits[0]);
      setWords(t.words);
      const k = new Set<number>();
      t.words.forEach(([s, e], i) => { if (c.ranges.some(([a, b]) => s >= a - 50 && e <= b + 80)) k.add(i); });
      setKept(k);
    })().catch((e) => toast(e.message, "err"));
  }, [id]);

  const window_ = useMemo(() => {
    if (!clip) return [0, 0];
    return [clip.ranges[0][0] - MARGIN, clip.ranges[clip.ranges.length - 1][1] + MARGIN];
  }, [clip?.id]);
  const visible = useMemo(() => words.map((w, i) => [w, i] as const).filter(([w]) => w[0] >= window_[0] && w[1] <= window_[1]), [words, window_]);
  const newRanges = useMemo(() => words.length && kept.size ? rangesFromKept(words, kept) : clip?.ranges || [], [kept, words]);
  const newDur = newRanges.reduce((a, [s, e]) => a + e - s, 0);

  if (!clip || !project || !kit) return <div className="p-10 text-ink-500">Loading editor…</div>;
  const setE = (patch: Partial<ClipEdit>) => { setEdit((e) => ({ ...e, ...patch })); setDirty(true); };
  const toggles = { ...(project.render.toggles || {}), ...(edit.toggles || {}) } as Record<string, boolean>;

  function toggleWord(i: number, shift: boolean) {
    setHistory((h) => [...h.slice(-30), new Set(kept)]);
    const k = new Set(kept);
    if (shift && kept.size) {
      const sorted = [...kept].sort((a, b) => a - b);
      const [lo, hi] = [Math.min(i, sorted[0]), Math.max(i, sorted[sorted.length - 1])];
      for (let j = lo; j <= hi; j++) k.add(j);
    } else if (k.has(i)) k.delete(i); else k.add(i);
    setKept(k); setDirty(true);
  }

  // positive ms extends the clip at that edge, negative trims it (always word-aligned)
  function nudge(edge: "start" | "end", d: number) {
    const idx = [...kept].sort((x, y) => x - y);
    if (!idx.length) return;
    const first = idx[0], last = idx[idx.length - 1];
    const k = new Set(kept);
    if (edge === "start") {
      const t = words[first][0] - d;
      words.forEach(([s0], i) => { if (d > 0 && i < first && s0 >= t) k.add(i); if (d < 0 && k.has(i) && s0 < t) k.delete(i); });
    } else {
      const t = words[last][1] + d;
      words.forEach(([, e0], i) => { if (d > 0 && i > last && e0 <= t) k.add(i); if (d < 0 && k.has(i) && e0 > t) k.delete(i); });
    }
    if (!k.size || k.size === kept.size && [...k].every((i) => kept.has(i))) return;
    setHistory((h) => [...h.slice(-30), new Set(kept)]);
    setKept(k); setDirty(true);
  }

  async function saveAndRender() {
    try {
      const c = await api.patchClip(clip!.id, { ranges: newRanges, edit, hook_text: hook });
      setClip(c); setDirty(false);
      const { job_id } = await api.previewClip(c.id);
      const j = await waitJob(job_id, setJob);
      if (j.status === "failed") toast(j.error || "Render failed", "err");
      setClip(await api.clip(c.id)); setJob(null);
    } catch (e: any) { toast(e.message, "err"); }
  }

  const rendering = job && !["done", "failed", "cancelled"].includes(job.status);
  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center justify-between border-b border-ink-800 px-6 py-3">
        <div className="flex items-center gap-3 min-w-0">
          <button onClick={() => nav(`/project/${project.id}`)} className="rounded-md p-1.5 text-ink-400 hover:bg-ink-800 hover:text-white"><ArrowLeft className="h-5 w-5" /></button>
          <div className="min-w-0"><div className="truncate font-semibold text-white">{clip.title}</div><div className="text-xs text-ink-400">{fmtDur(newDur)} · {newRanges.length} segment{newRanges.length > 1 ? "s" : ""}</div></div>
        </div>
        <div className="flex gap-2">
          <Button disabled={!history.length} variant="ghost" onClick={() => { setKept(history[history.length - 1]); setHistory((h) => h.slice(0, -1)); }}><Undo2 className="h-4 w-4" />Undo</Button>
          <Button variant={dirty ? "primary" : "secondary"} loading={!!rendering} onClick={saveAndRender}>{dirty ? <><Save className="h-4 w-4" />Save & render preview</> : <><RefreshCw className="h-4 w-4" />Re-render</>}</Button>
          <Button onClick={() => downloadClips([clip.id], toast)} disabled={dirty}><Download className="h-4 w-4" />Download HD</Button>
          <Button onClick={() => setExp(true)} disabled={dirty} title="Export options (4K, folder, XML)"><SlidersHorizontal className="h-4 w-4" /></Button>
          <Button onClick={() => setPost(true)} disabled={dirty}><Send className="h-4 w-4" />Post</Button>
        </div>
      </header>
      <div className="grid min-h-0 flex-1 grid-cols-[340px_1fr_360px]">
        <div className="border-r border-ink-800 p-5">
          <div className="relative aspect-[9/16] overflow-hidden rounded-2xl bg-black">
            {clip.preview_path && <video ref={video} key={clip.preview_path} src={mediaUrl(clip.preview_path)} controls controlsList="nodownload" className="h-full w-full object-contain" />}
            {rendering && <div className="absolute inset-0 grid place-items-center bg-black/70 px-8"><div className="w-full text-center text-sm text-ink-200">Rendering preview…<Bar value={job!.progress} className="mt-3" /></div></div>}
          </div>
          {dirty && <p className="mt-3 text-center text-xs text-amber-300">Unsaved changes. The preview updates after you save.</p>}
        </div>

        <div className="min-h-0 overflow-y-auto p-6">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">Transcript editing</h3>
            <span className="text-xs text-ink-500">Click words to cut or keep them · Shift-click extends the clip to that word</span>
          </div>
          <div className="rounded-2xl border border-ink-800 bg-ink-900 p-5 text-[15px] leading-8">
            {visible.length === 0 ? <span className="text-sm text-ink-500">No speech was transcribed in this part of the video, so word editing is not available here.</span> :
              visible.map(([w, i]) => (
                <span key={i} onClick={(e) => toggleWord(i, e.shiftKey)}
                  className={cx("cursor-pointer rounded px-0.5 transition-colors", kept.has(i) ? "text-ink-100 hover:bg-red-500/20" : "text-ink-600 line-through decoration-ink-700 hover:bg-emerald-500/15 hover:text-ink-300")}>{w[2]} </span>
              ))}
          </div>
          <div className="mt-4 grid grid-cols-2 gap-4">
            {(["start", "end"] as const).map((edge) => (
              <div key={edge} className="space-y-2 rounded-xl border border-ink-800 bg-ink-900 px-4 py-3 text-sm">
                <span className="block text-ink-400">{edge === "start" ? "Start" : "End"} <span className="font-mono text-ink-200">{fmtDur(edge === "start" ? newRanges[0][0] : newRanges[newRanges.length - 1][1])}</span></span>
                <div className="flex flex-wrap gap-1">{[2000, 500, -500, -2000].map((d) => (
                  <Button key={d} size="sm" variant="ghost" className="!px-2" onClick={() => nudge(edge, d)}>{d > 0 ? "+" : "−"}{Math.abs(d) / 1000}s</Button>
                ))}</div>
              </div>
            ))}
          </div>
        </div>

        <div className="min-h-0 overflow-y-auto border-l border-ink-800 p-5">
          <Segmented value={tab} onChange={setTab} options={[["hook", "Hook"], ["layout", "Layout"]]} />
          <div className="mt-5 space-y-4">
            {tab === "hook" && <>
              <Toggle checked={toggles.hook !== false} onChange={(v) => setE({ toggles: { ...(edit.toggles || {}), hook: v } })} label="Show hook title" hint={`For the first ${kit.kit.hook.seconds}s`} />
              <Field label="Hook text"><textarea value={hook} rows={3} maxLength={80} onChange={(e) => { setHook(e.target.value); setDirty(true); }} className={inputCls} /></Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="Text"><input type="color" value={{ ...kit.kit.hook, ...(edit as any).hook }.text_color} onChange={(e) => setE({ ...(edit as any), hook: { ...((edit as any).hook || {}), text_color: e.target.value } } as any)} /></Field>
                <Field label="Box"><input type="color" value={{ ...kit.kit.hook, ...(edit as any).hook }.bg} onChange={(e) => setE({ ...(edit as any), hook: { ...((edit as any).hook || {}), bg: e.target.value } } as any)} /></Field>
              </div>
            </>}
            {tab === "layout" && <>
              <Field label="Layout"><Select value={edit.layout || "auto"} onChange={(v) => setE({ layout: v })} options={[["auto", "Auto"], ["fill", "Fill (follow speaker)"], ["split", "Split (two speakers)"], ["fit", "Fit (blurred background)"]]} /></Field>
              <Field label="Aspect ratio"><Segmented value={edit.aspect || project.render.aspect || "9:16"} onChange={(v) => setE({ aspect: v })} options={[["9:16", "9:16"], ["1:1", "1:1"], ["16:9", "16:9"]]} /></Field>
              <Toggle checked={toggles.reframe !== false} onChange={(v) => setE({ toggles: { ...(edit.toggles || {}), reframe: v } })} label="Auto reframe (subject tracking)" />
              <Toggle checked={!!edit.crop} onChange={(v) => setE({ crop: v ? { cx: 0.5, cy: 0.45 } : null })} label="Manual framing" hint="Fixed crop position instead of tracking (Fill layout)" />
              {edit.crop && <>
                <Field label="Horizontal position"><input type="range" min={0} max={100} value={Math.round(edit.crop.cx * 100)} onChange={(e) => setE({ crop: { ...edit.crop!, cx: Number(e.target.value) / 100 } })} className="w-full" /></Field>
                <Field label="Vertical position"><input type="range" min={0} max={100} value={Math.round(edit.crop.cy * 100)} onChange={(e) => setE({ crop: { ...edit.crop!, cy: Number(e.target.value) / 100 } })} className="w-full" /></Field>
              </>}
              <Toggle checked={!!toggles.music} onChange={(v) => setE({ toggles: { ...(edit.toggles || {}), music: v } })} label="Background music" hint="Uses the brand kit track" />
            </>}
          </div>
        </div>
      </div>
      <ExportDialog clipIds={[clip.id]} open={exp} onClose={() => setExp(false)} />
      <PostDialog clip={clip} open={post} onClose={() => setPost(false)} />
    </div>
  );
}

