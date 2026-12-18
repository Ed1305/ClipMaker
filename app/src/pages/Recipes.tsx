import { useEffect, useState } from "react";
import { Star, Trash2, Lock } from "lucide-react";
import { api } from "../api";
import type { Recipe, Toggles } from "../types";
import { Button, Field, PageHeader, Segmented, Select, Toggle, inputCls, cx, useToast } from "../ui";
import { GENRES, LENGTHS } from "./NewProject";

export default function Recipes() {
  const toast = useToast();
  const [list, setList] = useState<Recipe[]>([]);
  const [cur, setCur] = useState<Recipe | null>(null);
  const load = async (pick?: string) => { const r = await api.recipes(); setList(r); setCur(r.find((x) => x.id === (pick || cur?.id)) || r[0]); };
  useEffect(() => { load(); }, []);
  if (!cur) return <div className="p-10 text-ink-500">Loading…</div>;
  const ro = !!cur.is_builtin;
  const r = cur.recipe;
  const setR = (patch: Partial<Recipe["recipe"]>) => setCur({ ...cur, recipe: { ...r, ...patch } });
  const setT = (k: keyof Toggles) => (v: boolean) => setR({ toggles: { ...r.toggles, [k]: v } });

  return (
    <div className="mx-auto max-w-5xl px-10 py-8">
      <PageHeader title="Recipes" sub="Saved clipping + editing setups. Pick one on the submit screen." right={
        <Button onClick={async () => { const n = await api.createRecipe({ name: `${cur.name} (copy)`, recipe: r }); load(n.id); toast("Duplicated"); }}>Duplicate</Button>} />
      <div className="grid grid-cols-[240px_1fr] gap-6">
        <div className="space-y-1">{list.map((x) => (
          <button key={x.id} onClick={() => setCur(x)} className={cx("flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm", cur.id === x.id ? "bg-ink-800 text-white" : "text-ink-400 hover:bg-ink-850")}>
            <span className="truncate">{x.name}</span><span className="flex gap-1">{!!x.is_builtin && <Lock className="h-3 w-3 text-ink-500" />}{!!x.is_default && <Star className="h-3.5 w-3.5 fill-accent text-accent" />}</span>
          </button>))}</div>
        <div className="space-y-5 rounded-2xl border border-ink-800 bg-ink-900 p-6">
          {ro && <div className="rounded-lg bg-ink-850 px-3 py-2 text-xs text-ink-400">Built-in recipe. Duplicate it to change the settings.</div>}
          <fieldset disabled={ro} className="space-y-5 disabled:opacity-60">
            <Field label="Name"><input value={cur.name} onChange={(e) => setCur({ ...cur, name: e.target.value })} className={inputCls} /></Field>
            <div className="grid grid-cols-3 gap-4">
              <Field label="Picker"><Select value={r.clipping.model || "smart"} onChange={(v) => setR({ clipping: { ...r.clipping, model: v } })} options={[["smart", "AI"], ["basic", "Offline"]]} /></Field>
              <Field label="Genre"><Select value={r.clipping.genre || "Auto"} onChange={(v) => setR({ clipping: { ...r.clipping, genre: v } })} options={GENRES} /></Field>
              <Field label="Clip length"><Select value={r.clipping.clip_length || "auto"} onChange={(v) => setR({ clipping: { ...r.clipping, clip_length: v } })} options={LENGTHS} /></Field>
            </div>
            <Field label="Default prompt"><input value={r.clipping.prompt || ""} onChange={(e) => setR({ clipping: { ...r.clipping, prompt: e.target.value } })} className={inputCls} /></Field>
            <Field label="Aspect"><Segmented value={r.aspect} onChange={(v) => setR({ aspect: v })} options={[["9:16", "9:16"], ["1:1", "1:1"], ["16:9", "16:9"]]} /></Field>
            <div className="grid grid-cols-2 gap-x-8 divide-ink-800">
              <Toggle checked={r.toggles.captions} onChange={setT("captions")} label="Captions" />
              <Toggle checked={r.toggles.hook} onChange={setT("hook")} label="Hook title" />
              <Toggle checked={r.toggles.reframe} onChange={setT("reframe")} label="Auto reframe" />
              <Toggle checked={r.toggles.filler_removal} onChange={setT("filler_removal")} label="Remove filler words" />
              <Toggle checked={r.toggles.silence_removal} onChange={setT("silence_removal")} label="Remove pauses" />
              <Toggle checked={r.toggles.music} onChange={setT("music")} label="Background music" />
            </div>
          </fieldset>
          <div className="flex gap-2 border-t border-ink-800 pt-5">
            {!ro && <Button variant="primary" onClick={async () => { await api.updateRecipe(cur.id, { name: cur.name, recipe: r, is_default: !!cur.is_default }); toast("Saved"); load(cur.id); }}>Save</Button>}
            {!cur.is_default && <Button onClick={async () => { await api.updateRecipe(cur.id, { name: cur.name, recipe: r, is_default: true }); load(cur.id); toast("Default recipe set"); }}><Star className="h-4 w-4" />Make default</Button>}
            {!ro && <Button variant="danger" onClick={async () => { if (confirm(`Delete ${cur.name}?`)) { await api.deleteRecipe(cur.id); setCur(null); load(); } }}><Trash2 className="h-4 w-4" /></Button>}
          </div>
        </div>
      </div>
    </div>
  );
}
