import { useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ThumbsUp, ThumbsDown, Pencil, Download, SlidersHorizontal, Send, ArrowLeft, LayoutGrid, List, CheckSquare, Wand2, X, Copy, FolderPlus, Loader2, RotateCcw, Ban, FileText, Check } from "lucide-react";
import { api, mediaUrl } from "../api";
import type { Clip, Project, Collection } from "../types";
import { Bar, Button, Empty, Field, Modal, ScoreBadge, Segmented, Select, inputCls, cx, fmtDur, usePoll, useToast } from "../ui";
import ExportDialog from "../components/ExportDialog";
import { downloadClips } from "../download";
import PostDialog from "../components/PostDialog";
import { LENGTHS } from "./NewProject";

const STAGES = [["import", "Import"], ["transcribe", "Transcribe"], ["curate", "Find moments"], ["refine", "Track speakers"], ["render", "Previews"]] as const;

export default function ProjectPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const toast = useToast();
  const [p, setP] = useState<Project | null>(null);
  const [clips, setClips] = useState<Clip[]>([]);
  const [sort, setSort] = useState("score");
  const [view, setView] = useState("grid");
  const [filter, setFilter] = useState("all");
  const [selecting, setSelecting] = useState(false);
  const [sel, setSel] = useState<string[]>([]);
  const [open, setOpen] = useState<Clip | null>(null);
  const [exportIds, setExportIds] = useState<string[] | null>(null);
  const [postClip, setPostClip] = useState<Clip | null>(null);
  const [reprompt, setReprompt] = useState(false);
  const [showTranscript, setShowTranscript] = useState(false);
  const [collectFor, setCollectFor] = useState<string[] | null>(null);

  const busy = p && !["complete", "failed", "cancelled"].includes(p.stage);
  usePoll(async () => {
    const pp = await api.project(id!);
    setP(pp);
    setClips(await api.clips(id!, sort));
  }, busy || clips.some((c) => ["pending", "queued", "rendering"].includes(c.preview_status)) ? 1500 : 6000, [id, sort, busy]);

  const shown = useMemo(() => clips.filter((c) => filter === "liked" ? c.reaction === "liked" : filter === "all" ? c.reaction !== "disliked" : true), [clips, filter]);
  const update = (c: Clip) => { setClips((cs) => cs.map((x) => x.id === c.id ? c : x)); if (open?.id === c.id) setOpen(c); };
  const react = async (c: Clip, r: "liked" | "disliked") => update(await api.patchClip(c.id, { reaction: c.reaction === r ? "none" : r }));

  if (!p) return <div className="p-10 text-ink-500">Loading…</div>;
  const stageIdx = STAGES.findIndex(([s]) => s === p.stage);

  return (
    <div className="mx-auto max-w-[1500px] px-10 py-8">
      <button onClick={() => nav("/")} className="mb-4 flex items-center gap-1.5 text-sm text-ink-400 hover:text-white"><ArrowLeft className="h-4 w-4" />Projects</button>
      <div className="mb-6 flex items-start justify-between gap-6">
        <div className="min-w-0">
          <h1 className="truncate text-2xl font-bold text-white">{p.title}</h1>
          <div className="mt-1 text-sm text-ink-400">{fmtDur(p.duration_ms)} · {p.width}×{p.height} · {p.curation.genre || "Auto"}{p.prompt && <> · prompt: <span className="text-ink-200">“{p.prompt}”</span></>}</div>
        </div>
        {p.stage === "complete" && (
          <div className="flex shrink-0 gap-2">
            <Button onClick={() => setShowTranscript(true)}><FileText className="h-4 w-4" />Transcript</Button>
            <Button onClick={() => setReprompt(true)}><Wand2 className="h-4 w-4" />Re-prompt</Button>
          </div>
        )}
      </div>

      {(busy || p.stage === "failed" || p.stage === "cancelled") && (
        <div className="mb-8 rounded-2xl border border-ink-800 bg-ink-900 p-6">
          <div className="mb-5 flex items-center justify-between">
            <div className="flex items-center gap-3">
              {busy ? <Loader2 className="h-5 w-5 animate-spin text-accent" /> : <Ban className="h-5 w-5 text-red-400" />}
              <div><div className="font-semibold text-white">{busy ? p.stage_detail || "Working…" : p.stage === "failed" ? "Processing failed" : "Cancelled"}</div>
                {p.error && <div className="mt-0.5 max-w-3xl whitespace-pre-wrap text-sm text-red-300">{p.error}</div>}</div>
            </div>
            {busy ? <Button variant="danger" size="sm" onClick={() => api.cancelProject(p.id)}>Cancel</Button>
              : <Button variant="primary" size="sm" onClick={async () => { await api.retryProject(p.id); toast("Retrying from where it stopped", "info"); }}><RotateCcw className="h-4 w-4" />Retry</Button>}
          </div>
          {busy && <>
            <Bar value={p.progress} className="mb-4 h-2" />
            <div className="grid grid-cols-5 gap-2">
              {STAGES.map(([s, label], i) => (
                <div key={s} className={cx("flex items-center gap-2 rounded-lg px-3 py-2 text-xs", i < stageIdx ? "text-emerald-300" : i === stageIdx ? "bg-ink-800 text-white" : "text-ink-500")}>
                  {i < stageIdx ? <Check className="h-3.5 w-3.5" /> : <span className="grid h-4 w-4 place-items-center rounded-full border border-current text-[9px]">{i + 1}</span>}{label}
                </div>
              ))}
            </div>
          </>}
        </div>
      )}

      {p.stage === "complete" && p.stage_detail && p.stage_detail.includes("offline") && (
        <div className="mb-6 rounded-xl border border-amber-500/25 bg-amber-500/5 px-4 py-3 text-sm text-amber-200">{p.stage_detail}</div>
      )}

      {clips.length > 0 && (
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <Segmented value={view} onChange={setView} options={[["grid", "Grid"], ["list", "List"]]} />
            <Segmented value={sort} onChange={setSort} options={[["score", "Best first"], ["time", "Timeline order"]]} />
            <Segmented value={filter} onChange={setFilter} options={[["all", "All"], ["liked", "Liked"], ["everything", "Show disliked"]]} />
          </div>
          <div className="flex items-center gap-2">
            {selecting ? <>
              <span className="text-sm text-ink-400">{sel.length} selected</span>
              <Button size="sm" onClick={() => setSel(shown.map((c) => c.id))}>Select all</Button>
              <Button size="sm" disabled={!sel.length} onClick={() => setCollectFor(sel)}><FolderPlus className="h-4 w-4" />Collection</Button>
              <Button size="sm" variant="primary" disabled={!sel.length} onClick={() => downloadClips(sel, toast)}><Download className="h-4 w-4" />Download HD</Button>
              <Button size="sm" disabled={!sel.length} onClick={() => setExportIds(sel)}><SlidersHorizontal className="h-4 w-4" />Export options</Button>
              <Button size="sm" variant="ghost" onClick={() => { setSelecting(false); setSel([]); }}><X className="h-4 w-4" /></Button>
            </> : <Button size="sm" onClick={() => setSelecting(true)}><CheckSquare className="h-4 w-4" />Select</Button>}
          </div>
        </div>
      )}

      {p.stage === "complete" && clips.length === 0 && (
        <Empty icon={<Wand2 className="h-10 w-10" />} title="No clips found" text="Try a broader prompt or a different clip length." action={<Button variant="primary" onClick={() => setReprompt(true)}>Re-prompt</Button>} />
      )}

      <div className={view === "grid" ? "grid grid-cols-2 gap-5 md:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5" : "space-y-3"}>
        {shown.map((c, i) => (
          <ClipCard key={c.id} c={c} n={i + 1} list={view === "list"} selecting={selecting} selected={sel.includes(c.id)}
            onSelect={() => setSel((s) => s.includes(c.id) ? s.filter((x) => x !== c.id) : [...s, c.id])}
            onOpen={() => selecting ? setSel((s) => s.includes(c.id) ? s.filter((x) => x !== c.id) : [...s, c.id]) : setOpen(c)}
            onReact={(r) => react(c, r)} onEdit={() => nav(`/edit/${c.id}`)} onExport={() => setExportIds([c.id])} onDownload={() => downloadClips([c.id], toast)} onPost={() => setPostClip(c)} />
        ))}
      </div>

      <ClipDrawer clip={open} onClose={() => setOpen(null)} onUpdate={update} onEdit={(c) => nav(`/edit/${c.id}`)} onExport={(c) => setExportIds([c.id])} onDownload={(c) => downloadClips([c.id], toast)}
        onPost={(c) => setPostClip(c)} onCollect={(c) => setCollectFor([c.id])} onNav={(d) => {
          const i = shown.findIndex((c) => c.id === open?.id);
          const n = shown[i + d]; if (n) setOpen(n);
        }} />
      <ExportDialog clipIds={exportIds || []} open={!!exportIds} onClose={() => setExportIds(null)} />
      <PostDialog clip={postClip} open={!!postClip} onClose={() => setPostClip(null)} />
      <RepromptDialog p={p} open={reprompt} onClose={() => setReprompt(false)} />
      <TranscriptDialog p={p} open={showTranscript} onClose={() => setShowTranscript(false)} />
      <CollectDialog ids={collectFor} onClose={() => setCollectFor(null)} />
    </div>
  );
}

function ClipCard({ c, n, list, selecting, selected, onSelect, onOpen, onReact, onEdit, onExport, onDownload, onPost }: {
  c: Clip; n: number; list: boolean; selecting: boolean; selected: boolean; onSelect: () => void; onOpen: () => void;
  onReact: (r: "liked" | "disliked") => void; onEdit: () => void; onExport: () => void; onDownload: () => void; onPost: () => void;
}) {
  const vid = useRef<HTMLVideoElement>(null);
  const ready = c.preview_status === "done" || c.preview_status === "stale";
  const thumb = (
    <div className={cx("relative overflow-hidden bg-ink-850", list ? "h-40 w-[90px] shrink-0 rounded-lg" : "aspect-[9/16]")}
      onMouseEnter={() => vid.current?.play().catch(() => {})} onMouseLeave={() => { if (vid.current) { vid.current.pause(); vid.current.currentTime = 0; } }}>
      {ready && c.preview_path ? <video ref={vid} src={mediaUrl(c.preview_path)} poster={mediaUrl(c.thumb_path)} muted loop playsInline preload="none" className="h-full w-full object-cover" />
        : <div className="grid h-full place-items-center text-xs text-ink-500">{c.preview_status === "failed" ? "Preview failed" : <Loader2 className="h-5 w-5 animate-spin" />}</div>}
      <span className="absolute left-2 top-2"><ScoreBadge score={c.score} /></span>
      <span className="absolute bottom-2 right-2 rounded bg-black/70 px-1.5 py-0.5 text-[11px] text-white">{fmtDur(c.duration_ms)}</span>
      {c.preview_status === "stale" && <span className="absolute right-2 top-2 rounded bg-amber-500/90 px-1.5 py-0.5 text-[10px] font-semibold text-black">edited</span>}
      {selecting && <span className={cx("absolute right-2 top-2 grid h-6 w-6 place-items-center rounded-md border-2", selected ? "border-accent bg-accent text-ink-950" : "border-white/70 bg-black/40")}>{selected && <Check className="h-4 w-4" />}</span>}
    </div>
  );
  const actions = (
    <div className="flex items-center gap-0.5">
      <IconBtn on={c.reaction === "liked"} onClick={() => onReact("liked")} title="Like"><ThumbsUp className="h-4 w-4" /></IconBtn>
      <IconBtn on={c.reaction === "disliked"} onClick={() => onReact("disliked")} title="Dislike (hides it)"><ThumbsDown className="h-4 w-4" /></IconBtn>
      <span className="flex-1" />
      <IconBtn onClick={onEdit} title="Edit"><Pencil className="h-4 w-4" /></IconBtn>
      <IconBtn onClick={onDownload} title="Download HD (1080×1920)"><Download className="h-4 w-4" /></IconBtn>
      <IconBtn onClick={onExport} title="Export options (4K, folder, XML)"><SlidersHorizontal className="h-4 w-4" /></IconBtn>
      <IconBtn onClick={onPost} title="Post"><Send className="h-4 w-4" /></IconBtn>
    </div>
  );
  if (list) return (
    <div className={cx("flex gap-4 rounded-2xl border bg-ink-900 p-3", selected ? "border-accent" : "border-ink-800")}>
      <button onClick={onOpen}>{thumb}</button>
      <div className="flex min-w-0 flex-1 flex-col">
        <button onClick={onOpen} className="text-left"><div className="text-xs text-ink-500">#{n}</div><div className="font-semibold text-white">{c.title}</div>
          <p className="mt-1 line-clamp-2 text-sm text-ink-400">{c.description}</p></button>
        <div className="mt-2 flex gap-4 text-xs text-ink-400"><span>Hook {c.score_hook}</span><span>Flow {c.score_flow}</span><span>Value {c.score_value}</span><span>Trend {c.score_trend}</span></div>
        <div className="mt-auto pt-2">{actions}</div>
      </div>
    </div>
  );
  return (
    <div className={cx("group overflow-hidden rounded-2xl border bg-ink-900 transition-colors", selected ? "border-accent" : "border-ink-800 hover:border-ink-600")}>
      <button onClick={onOpen} className="block w-full text-left">{thumb}
        <div className="px-3 pt-3"><div className="line-clamp-2 text-sm font-semibold leading-snug text-white">{c.title}</div></div>
      </button>
      <div className="px-2 pb-2 pt-1">{actions}</div>
    </div>
  );
}

function IconBtn({ children, onClick, title, on }: { children: React.ReactNode; onClick: () => void; title: string; on?: boolean }) {
  return <button title={title} onClick={(e) => { e.stopPropagation(); onClick(); }} className={cx("rounded-md p-2 transition-colors", on ? "text-accent" : "text-ink-400 hover:bg-ink-800 hover:text-white")}>{children}</button>;
}

function ClipDrawer({ clip, onClose, onUpdate, onEdit, onExport, onDownload, onPost, onCollect, onNav }: {
  clip: Clip | null; onClose: () => void; onUpdate: (c: Clip) => void; onEdit: (c: Clip) => void; onExport: (c: Clip) => void; onDownload: (c: Clip) => void;
  onPost: (c: Clip) => void; onCollect: (c: Clip) => void; onNav: (d: number) => void;
}) {
  const toast = useToast();
  const [title, setTitle] = useState("");
  const [desc, setDesc] = useState("");
  const [tags, setTags] = useState("");
  const [lastId, setLastId] = useState("");
  if (clip && clip.id !== lastId) { setLastId(clip.id); setTitle(clip.title); setDesc(clip.description); setTags(clip.hashtags.join(" ")); }
  if (!clip) return null;
  const dirty = title !== clip.title || desc !== clip.description || tags !== clip.hashtags.join(" ");
  const save = async () => { onUpdate(await api.patchClip(clip.id, { title, description: desc, hashtags: tags.split(/\s+/).filter(Boolean).map((t) => t.startsWith("#") ? t : "#" + t) })); toast("Saved"); };
  const copy = () => { navigator.clipboard.writeText(`${title}\n\n${desc}\n\n${tags}`); toast("Copied caption", "info"); };
  const scores: [string, number][] = [["Hook", clip.score_hook], ["Flow", clip.score_flow], ["Value", clip.score_value], ["Trend", clip.score_trend]];
  if (clip.score_relevance) scores.push(["Prompt match", clip.score_relevance]);
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/60" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="flex h-full w-[860px] max-w-full gap-6 overflow-y-auto border-l border-ink-700 bg-ink-900 p-6">
        <div className="w-[300px] shrink-0">
          <div className="aspect-[9/16] overflow-hidden rounded-2xl bg-black">
            {clip.preview_path && <video key={clip.preview_path} src={mediaUrl(clip.preview_path)} controls controlsList="nodownload" autoPlay className="h-full w-full object-contain" />}
          </div>
          <div className="mt-3 flex justify-between"><Button size="sm" variant="ghost" onClick={() => onNav(-1)}>← Prev</Button><Button size="sm" variant="ghost" onClick={() => onNav(1)}>Next →</Button></div>
        </div>
        <div className="min-w-0 flex-1 space-y-5">
          <div className="flex items-start justify-between">
            <div className="flex items-center gap-3"><ScoreBadge score={clip.score} big /><div className="text-xs text-ink-400">virality score<br />{fmtDur(clip.duration_ms)} · {clip.layout} layout</div></div>
            <button onClick={onClose} className="rounded-md p-1 text-ink-400 hover:bg-ink-800 hover:text-white"><X className="h-5 w-5" /></button>
          </div>
          <div className="space-y-2 rounded-xl bg-ink-850 p-4">
            {scores.map(([k, v]) => <div key={k} className="flex items-center gap-3 text-xs"><span className="w-24 text-ink-400">{k}</span><Bar value={v / 100} className="flex-1" /><span className="w-7 text-right tabular-nums text-ink-200">{v}</span></div>)}
            {clip.reason && <p className="pt-2 text-xs italic text-ink-400">{clip.reason}</p>}
          </div>
          <Field label="Title"><input value={title} onChange={(e) => setTitle(e.target.value)} className={inputCls} /></Field>
          <Field label="Description"><textarea value={desc} rows={3} onChange={(e) => setDesc(e.target.value)} className={inputCls} /></Field>
          <Field label="Hashtags"><input value={tags} onChange={(e) => setTags(e.target.value)} className={inputCls} /></Field>
          <div className="flex gap-2">{dirty && <Button variant="primary" size="sm" onClick={save}>Save</Button>}<Button size="sm" onClick={copy}><Copy className="h-4 w-4" />Copy caption</Button></div>
          <div className="grid grid-cols-2 gap-2 border-t border-ink-800 pt-5">
            <Button onClick={() => onEdit(clip)}><Pencil className="h-4 w-4" />Edit clip</Button>
            <Button onClick={() => onCollect(clip)}><FolderPlus className="h-4 w-4" />Add to collection</Button>
            <Button variant="primary" onClick={() => onDownload(clip)}><Download className="h-4 w-4" />Download HD</Button>
            <Button onClick={() => onPost(clip)}><Send className="h-4 w-4" />Post / schedule</Button>
            <Button onClick={() => onExport(clip)}><SlidersHorizontal className="h-4 w-4" />Export options</Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function RepromptDialog({ p, open, onClose }: { p: Project; open: boolean; onClose: () => void }) {
  const toast = useToast();
  const [prompt, setPrompt] = useState(p.prompt || "");
  const [len, setLen] = useState(p.curation.clip_length || "auto");
  return (
    <Modal open={open} onClose={onClose} title="Re-prompt this video"
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" onClick={async () => {
        await api.reprompt(p.id, { prompt, clip_length: len }); toast("Finding new clips (transcript is reused)", "info"); onClose();
      }}><Wand2 className="h-4 w-4" />Find clips</Button></>}>
      <div className="space-y-4">
        <p className="text-sm text-ink-400">The transcript is reused, so this is quick. Liked and edited clips are kept; the rest are replaced.</p>
        <Field label="Prompt"><textarea value={prompt} rows={3} onChange={(e) => setPrompt(e.target.value)} className={inputCls} placeholder="Leave empty for the most viral moments" /></Field>
        <Field label="Clip length"><Select value={len} onChange={setLen} options={LENGTHS} /></Field>
      </div>
    </Modal>
  );
}

function TranscriptDialog({ p, open, onClose }: { p: Project; open: boolean; onClose: () => void }) {
  const [words, setWords] = useState<[number, number, string][] | null>(null);
  const [q, setQ] = useState("");
  if (open && words === null) api.transcript(p.id).then((t) => setWords(t.words));
  const paras = useMemo(() => {
    const out: { t: number; text: string }[] = [];
    let cur: string[] = [], t0 = 0, last = 0;
    (words || []).forEach(([s, e, w]) => {
      if (cur.length && (s - last > 1500 || cur.length > 60)) { out.push({ t: t0, text: cur.join(" ") }); cur = []; }
      if (!cur.length) t0 = s;
      cur.push(w); last = e;
    });
    if (cur.length) out.push({ t: t0, text: cur.join(" ") });
    return out;
  }, [words]);
  const filtered = q ? paras.filter((x) => x.text.toLowerCase().includes(q.toLowerCase())) : paras;
  return (
    <Modal open={open} onClose={onClose} title="Transcript" wide>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search the transcript…" className={cx(inputCls, "mb-4")} />
      {words === null ? <div className="text-sm text-ink-500">Loading…</div> : words.length === 0 ? <div className="text-sm text-ink-500">No speech was found in this video.</div> :
        <div className="space-y-3">{filtered.map((x, i) => <p key={i} className="text-sm leading-relaxed text-ink-300"><span className="mr-2 font-mono text-xs text-accent">{fmtDur(x.t)}</span>{x.text}</p>)}</div>}
    </Modal>
  );
}

function CollectDialog({ ids, onClose }: { ids: string[] | null; onClose: () => void }) {
  const toast = useToast();
  const [cols, setCols] = useState<Collection[] | null>(null);
  const [name, setName] = useState("");
  if (ids && cols === null) api.collections().then(setCols);
  const add = async (cid: string) => { for (const id of ids || []) await api.addToCollection(cid, id); toast("Added to collection"); setCols(null); onClose(); };
  return (
    <Modal open={!!ids} onClose={() => { setCols(null); onClose(); }} title="Add to collection">
      <div className="space-y-2">
        {(cols || []).map((c) => <button key={c.id} onClick={() => add(c.id)} className="flex w-full justify-between rounded-lg border border-ink-700 px-3 py-2 text-left text-sm hover:border-accent"><span>{c.name}</span><span className="text-ink-500">{c.n}</span></button>)}
        <div className="flex gap-2 pt-2"><input value={name} onChange={(e) => setName(e.target.value)} placeholder="New collection name" className={inputCls} />
          <Button disabled={!name.trim()} onClick={async () => { const r = await api.createCollection(name.trim()); setName(""); add(r.id); }}>Create</Button></div>
      </div>
    </Modal>
  );
}
