import { useState, DragEvent } from "react";
import { useNavigate } from "react-router-dom";
import { Upload, Film, Trash2, RotateCcw, AlertCircle, Loader2, Clapperboard } from "lucide-react";
import { api, mediaUrl } from "../api";
import type { Project } from "../types";
import { Button, Bar, Empty, PageHeader, cx, fmtDur, usePoll, useToast } from "../ui";

const STAGE_LABEL: Record<string, string> = {
  queued: "Queued", import: "Importing", transcribe: "Transcribing", curate: "Finding moments", refine: "Tracking speakers",
  render: "Rendering previews", complete: "Ready", failed: "Failed", cancelled: "Cancelled",
};

export default function Home() {
  const nav = useNavigate();
  const toast = useToast();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [drag, setDrag] = useState(false);
  const [checking, setChecking] = useState(false);

  usePoll(async () => setProjects(await api.projects()), 2000);

  async function startWith(path: string | null) {
    if (!path) return;
    setChecking(true);
    try {
      const probe = await api.probe(path);
      nav("/new", { state: { path, probe } });
    } catch (e: any) {
      toast(e.message, "err");
    } finally {
      setChecking(false);
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDrag(false);
    const f = e.dataTransfer.files[0];
    if (!f) return;
    const p = window.cm?.pathForFile(f);
    if (!p) return toast("Drag and drop works in the desktop app. Use the button instead.", "info");
    startWith(p);
  }

  return (
    <div className="mx-auto max-w-7xl px-10 py-8">
      <PageHeader title="Home" sub="Drop a long video. ClickMaker finds the moments, reframes them vertical and captions them." />
      <div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={onDrop}
        className={cx("relative mb-10 flex flex-col items-center justify-center rounded-3xl border-2 border-dashed px-6 py-14 transition-colors",
          drag ? "border-accent bg-accent/5" : "border-ink-700 bg-ink-900/50")}>
        <div className="mb-4 grid h-14 w-14 place-items-center rounded-2xl bg-ink-800 text-accent">
          {checking ? <Loader2 className="h-7 w-7 animate-spin" /> : <Upload className="h-7 w-7" />}
        </div>
        <h2 className="text-lg font-semibold text-white">{checking ? "Reading video…" : "Drop a video here"}</h2>
        <p className="mt-1 text-sm text-ink-400">MP4, MOV, MKV and more. Up to 10+ hours and 4K/UHD. Your file stays where it is; nothing is uploaded.</p>
        <Button variant="primary" size="lg" className="mt-6" disabled={checking} onClick={async () => startWith(window.cm ? await window.cm.pickVideo() : prompt("Full path to the video file:"))}>
          <Film className="h-5 w-5" />Choose video
        </Button>
      </div>

      <h2 className="mb-4 text-sm font-semibold uppercase tracking-wide text-ink-400">Projects</h2>
      {projects === null ? <div className="text-sm text-ink-500">Loading…</div> : projects.length === 0 ? (
        <Empty icon={<Clapperboard className="h-10 w-10" />} title="No projects yet" text="Your first video will show up here while it processes, with its clips once they're ready." />
      ) : (
        <div className="grid grid-cols-2 gap-5 lg:grid-cols-3 xl:grid-cols-4">
          {projects.map((p) => <ProjectCard key={p.id} p={p} onOpen={() => nav(`/project/${p.id}`)} onChange={async () => setProjects(await api.projects())} />)}
        </div>
      )}
    </div>
  );
}

function ProjectCard({ p, onOpen, onChange }: { p: Project; onOpen: () => void; onChange: () => void }) {
  const toast = useToast();
  const busy = !["complete", "failed", "cancelled"].includes(p.stage);
  return (
    <div className="group overflow-hidden rounded-2xl border border-ink-800 bg-ink-900 transition-colors hover:border-ink-600">
      <button onClick={onOpen} className="block w-full text-left">
        <div className="relative aspect-video bg-ink-850">
          {p.thumb_path ? <img src={mediaUrl(p.thumb_path)} className="h-full w-full object-cover" /> : <div className="grid h-full place-items-center text-ink-600"><Film className="h-8 w-8" /></div>}
          <span className="absolute bottom-2 right-2 rounded-md bg-black/70 px-1.5 py-0.5 text-[11px] text-white">{fmtDur(p.duration_ms)}</span>
          {Math.max(p.width, p.height) >= 3840 && <span className="absolute left-2 top-2 rounded-md bg-black/70 px-1.5 py-0.5 text-[10px] font-bold text-accent">4K</span>}
        </div>
        <div className="space-y-2 p-4">
          <div className="truncate text-sm font-semibold text-white">{p.title}</div>
          {busy ? (
            <>
              <div className="flex justify-between text-xs text-ink-400"><span>{STAGE_LABEL[p.stage]}</span><span>{Math.round(p.progress * 100)}%</span></div>
              <Bar value={p.progress} />
              <div className="truncate text-[11px] text-ink-500">{p.stage_detail}</div>
            </>
          ) : p.stage === "complete" ? (
            <div className="text-xs text-emerald-300">{p.clip_count} clips ready</div>
          ) : (
            <div className="flex items-center gap-1.5 text-xs text-red-300"><AlertCircle className="h-3.5 w-3.5" /><span className="truncate">{p.error || STAGE_LABEL[p.stage]}</span></div>
          )}
          {!p.source_exists && <div className="text-[11px] text-amber-300">Source file moved or deleted</div>}
        </div>
      </button>
      <div className="flex justify-end gap-1 border-t border-ink-800 px-3 py-2 opacity-60 group-hover:opacity-100">
        {(p.stage === "failed" || p.stage === "cancelled") && <Button size="sm" variant="ghost" onClick={async () => { await api.retryProject(p.id); onChange(); }}><RotateCcw className="h-3.5 w-3.5" />Retry</Button>}
        <Button size="sm" variant="ghost" onClick={async () => {
          if (!confirm(`Delete "${p.title}" and its clips? Your original video is not touched.`)) return;
          await api.deleteProject(p.id); toast("Project deleted"); onChange();
        }}><Trash2 className="h-3.5 w-3.5" /></Button>
      </div>
    </div>
  );
}
