import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { FolderHeart, Plus, Trash2, Download, X } from "lucide-react";
import { api, mediaUrl } from "../api";
import type { Clip, Collection } from "../types";
import { Button, Empty, PageHeader, ScoreBadge, cx, fmtDur, PromptDialog } from "../ui";
import ExportDialog from "../components/ExportDialog";

export default function Collections() {
  const nav = useNavigate();
  const [cols, setCols] = useState<Collection[]>([]);
  const [cur, setCur] = useState<string>("");
  const [items, setItems] = useState<Clip[]>([]);
  const [naming, setNaming] = useState(false);
  const [exp, setExp] = useState(false);
  const load = async () => { const c = await api.collections(); setCols(c); if (!cur && c[0]) setCur(c[0].id); };
  useEffect(() => { load(); }, []);
  useEffect(() => { if (cur) api.collectionItems(cur).then(setItems); else setItems([]); }, [cur]);

  return (
    <div className="mx-auto max-w-7xl px-10 py-8">
      <PageHeader title="Collections" sub="Group your best clips across projects." right={<Button onClick={() => setNaming(true)}><Plus className="h-4 w-4" />New collection</Button>} />
      {cols.length === 0 ? <Empty icon={<FolderHeart className="h-10 w-10" />} title="No collections" text="Add clips from any project with “Add to collection”." /> : (
        <div className="grid grid-cols-[220px_1fr] gap-6">
          <div className="space-y-1">{cols.map((c) => (
            <button key={c.id} onClick={() => setCur(c.id)} className={cx("flex w-full justify-between rounded-lg px-3 py-2 text-left text-sm", cur === c.id ? "bg-ink-800 text-white" : "text-ink-400 hover:bg-ink-850")}><span className="truncate">{c.name}</span><span className="text-ink-500">{c.n}</span></button>
          ))}</div>
          <div>
            <div className="mb-4 flex gap-2">
              <Button size="sm" variant="primary" disabled={!items.length} onClick={() => setExp(true)}><Download className="h-4 w-4" />Export all</Button>
              <Button size="sm" variant="danger" onClick={async () => { if (confirm("Delete this collection? Clips are kept.")) { await api.deleteCollection(cur); setCur(""); load(); } }}><Trash2 className="h-4 w-4" />Delete collection</Button>
            </div>
            <div className="grid grid-cols-3 gap-4 xl:grid-cols-5">
              {items.map((c) => (
                <div key={c.id} className="group overflow-hidden rounded-xl border border-ink-800 bg-ink-900">
                  <button onClick={() => nav(`/edit/${c.id}`)} className="relative block aspect-[9/16] w-full bg-ink-850">
                    {c.thumb_path && <img src={mediaUrl(c.thumb_path)} className="h-full w-full object-cover" />}
                    <span className="absolute left-2 top-2"><ScoreBadge score={c.score} /></span>
                    <span className="absolute bottom-2 right-2 rounded bg-black/70 px-1.5 text-[11px] text-white">{fmtDur(c.duration_ms)}</span>
                  </button>
                  <div className="flex items-start justify-between gap-2 p-2.5"><span className="line-clamp-2 text-xs text-ink-200">{c.title}</span>
                    <button onClick={async () => { await api.removeFromCollection(cur, c.id); setItems(await api.collectionItems(cur)); load(); }} className="text-ink-500 hover:text-white"><X className="h-4 w-4" /></button></div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
      <PromptDialog open={naming} title="New collection" label="Name" onClose={() => setNaming(false)} onSubmit={async (n) => { const r = await api.createCollection(n); setCur(r.id); load(); }} />
      <ExportDialog clipIds={items.map((c) => c.id)} open={exp} onClose={() => setExp(false)} />
    </div>
  );
}
