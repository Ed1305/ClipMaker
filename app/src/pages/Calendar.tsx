import { useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, ExternalLink, RotateCcw, Trash2 } from "lucide-react";
import { api, mediaUrl } from "../api";
import type { Post } from "../types";
import { Button, Modal, PageHeader, cx, fmtWhen, usePoll, useToast, PLATFORM_COLOR, PLATFORM_LABEL } from "../ui";

const STATUS: Record<string, string> = { scheduled: "text-sky-300", queued: "text-accent", publishing: "text-accent", published: "text-emerald-300", failed: "text-red-300" };

export default function Calendar() {
  const toast = useToast();
  const [month, setMonth] = useState(() => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), 1); });
  const [posts, setPosts] = useState<Post[]>([]);
  const [open, setOpen] = useState<Post | null>(null);
  const from = new Date(month.getFullYear(), month.getMonth(), 1 - month.getDay());
  const to = new Date(from.getTime() + 42 * 86400_000);
  usePoll(async () => setPosts(await api.posts(from.getTime() / 1000, to.getTime() / 1000)), 4000, [month.getTime()]);

  const days = useMemo(() => Array.from({ length: 42 }, (_, i) => new Date(from.getFullYear(), from.getMonth(), from.getDate() + i)), [month.getTime()]);
  const byDay = (d: Date) => posts.filter((p) => new Date(p.publish_at * 1000).toDateString() === d.toDateString());
  const today = new Date().toDateString();

  return (
    <div className="mx-auto max-w-7xl px-10 py-8">
      <PageHeader title="Calendar" sub="Scheduled and published posts. Schedule from any clip with the Post button."
        right={<div className="flex items-center gap-2">
          <Button size="sm" variant="ghost" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() - 1, 1))}><ChevronLeft className="h-4 w-4" /></Button>
          <div className="w-40 text-center font-semibold text-white">{month.toLocaleString([], { month: "long", year: "numeric" })}</div>
          <Button size="sm" variant="ghost" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() + 1, 1))}><ChevronRight className="h-4 w-4" /></Button>
        </div>} />
      <div className="mb-4 rounded-xl border border-ink-800 bg-ink-900 px-4 py-3 text-xs text-ink-400">Scheduled posts go out while ClickMaker is open or minimised to the tray. If the PC was off, they post as soon as ClickMaker starts again. Turn on “Start with Windows” in Settings.</div>
      <div className="grid grid-cols-7 overflow-hidden rounded-2xl border border-ink-800">
        {["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((d) => <div key={d} className="border-b border-ink-800 bg-ink-900 px-3 py-2 text-xs font-medium text-ink-400">{d}</div>)}
        {days.map((d) => (
          <div key={d.toISOString()} className={cx("min-h-[120px] border-b border-r border-ink-800 p-2", d.getMonth() !== month.getMonth() && "bg-ink-950/60 opacity-50")}>
            <div className={cx("mb-1 text-xs", d.toDateString() === today ? "inline-grid h-6 w-6 place-items-center rounded-full bg-accent font-bold text-ink-950" : "text-ink-400")}>{d.getDate()}</div>
            <div className="space-y-1">{byDay(d).map((p) => (
              <button key={p.id} onClick={() => setOpen(p)} className="flex w-full items-center gap-1.5 truncate rounded-md bg-ink-800 px-1.5 py-1 text-left text-[11px] hover:bg-ink-700">
                <span className={cx("h-2 w-2 shrink-0 rounded-full", PLATFORM_COLOR[p.platform])} />
                <span className="text-ink-400">{new Date(p.publish_at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
                <span className={cx("truncate", STATUS[p.status])}>{p.title || p.clip_title}</span>
              </button>
            ))}</div>
          </div>
        ))}
      </div>
      <Modal open={!!open} onClose={() => setOpen(null)} title="Post"
        footer={open && <>
          {open.status === "failed" && <Button onClick={async () => { await api.retryPost(open.id); toast("Retrying", "info"); setOpen(null); }}><RotateCcw className="h-4 w-4" />Retry</Button>}
          {open.ext_url && open.ext_url.startsWith("http") && <Button onClick={() => window.cm?.openExternal(open.ext_url!.split(" ")[0])}><ExternalLink className="h-4 w-4" />Open</Button>}
          {open.status !== "published" && <Button variant="danger" onClick={async () => { await api.deletePost(open.id); toast("Removed"); setOpen(null); }}><Trash2 className="h-4 w-4" />{open.status === "scheduled" ? "Unschedule" : "Remove"}</Button>}
        </>}>
        {open && <div className="flex gap-4">
          {open.thumb_path && <img src={mediaUrl(open.thumb_path)} className="h-40 rounded-lg" />}
          <div className="min-w-0 space-y-1.5 text-sm">
            <div className="font-semibold text-white">{open.title || open.clip_title}</div>
            <div className="text-ink-400">{PLATFORM_LABEL[open.platform]} · {open.account_name}</div>
            <div className="text-ink-400">{fmtWhen(open.publish_at)}</div>
            <div className={cx("font-medium capitalize", STATUS[open.status])}>{open.status}</div>
            {open.error && <div className="whitespace-pre-wrap rounded-lg bg-red-950/40 p-2 text-xs text-red-300">{open.error}</div>}
            {open.ext_url && <div className="truncate text-xs text-ink-400">{open.ext_url}</div>}
          </div>
        </div>}
      </Modal>
    </div>
  );
}
