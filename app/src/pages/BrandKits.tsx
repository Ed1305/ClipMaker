import { useEffect, useState } from "react";
import { Plus, Star, Trash2, Image as ImageIcon, Music } from "lucide-react";
import { api } from "../api";
import type { BrandKit, Kit } from "../types";
import { Button, Field, PageHeader, Select, Toggle, inputCls, cx, useToast, PromptDialog } from "../ui";

export default function BrandKits() {
  const toast = useToast();
  const [kits, setKits] = useState<BrandKit[]>([]);
  const [cur, setCur] = useState<BrandKit | null>(null);
  const [naming, setNaming] = useState(false);
  const load = async (pick?: string) => { const k = await api.brandKits(); setKits(k); setCur(k.find((x) => x.id === (pick || cur?.id)) || k[0]); };
  useEffect(() => { load(); }, []);
  if (!cur) return <div className="p-10 text-ink-500">Loading…</div>;
  const kit = cur.kit;
  const set = (patch: Partial<Kit>) => setCur({ ...cur, kit: { ...kit, ...patch } });
  const cap = (p: Partial<Kit["caption"]>) => set({ caption: { ...kit.caption, ...p } });
  const hook = (p: Partial<Kit["hook"]>) => set({ hook: { ...kit.hook, ...p } });
  const save = async () => { await api.updateKit(cur.id, { name: cur.name, kit, is_default: !!cur.is_default }); toast("Brand kit saved"); load(cur.id); };
  const pick = async (kind: "logo" | "music") => {
    const f = await window.cm?.pickFile(kind === "logo" ? [{ name: "Image", extensions: ["png", "jpg", "jpeg", "webp"] }] : [{ name: "Audio", extensions: ["mp3", "wav", "m4a", "aac", "flac", "ogg"] }]);
    if (!f) return;
    const { path } = await api.importAsset(f, kind);
    kind === "logo" ? set({ logo: { ...kit.logo, path } }) : set({ music: { ...kit.music, path } });
  };

  return (
    <div className="mx-auto max-w-6xl px-10 py-8">
      <PageHeader title="Brand kits" sub="Caption style, hook banner, logo and music applied to every clip." right={<Button onClick={() => setNaming(true)}><Plus className="h-4 w-4" />New kit</Button>} />
      <div className="grid grid-cols-[220px_1fr_300px] gap-6">
        <div className="space-y-1">{kits.map((k) => (
          <button key={k.id} onClick={() => setCur(k)} className={cx("flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm", cur.id === k.id ? "bg-ink-800 text-white" : "text-ink-400 hover:bg-ink-850")}>
            {k.name}{!!k.is_default && <Star className="h-3.5 w-3.5 fill-accent text-accent" />}
          </button>))}</div>

        <div className="space-y-6">
          <section className="space-y-4 rounded-2xl border border-ink-800 bg-ink-900 p-5">
            <div className="flex gap-3"><Field label="Name"><input value={cur.name} onChange={(e) => setCur({ ...cur, name: e.target.value })} className={inputCls} /></Field></div>
            <h3 className="pt-2 text-sm font-semibold text-white">Captions</h3>
            <Toggle checked={kit.caption.enabled} onChange={(v) => cap({ enabled: v })} label="Captions on by default" />
            <div className="grid grid-cols-2 gap-4">
              <Field label="Font" hint="Any font installed on Windows"><input value={kit.caption.font} onChange={(e) => cap({ font: e.target.value })} className={inputCls} /></Field>
              <Field label={`Size ${kit.caption.size}`}><input type="range" min={40} max={130} value={kit.caption.size} onChange={(e) => cap({ size: Number(e.target.value) })} className="mt-3 w-full" /></Field>
            </div>
            <div className="grid grid-cols-4 gap-4">
              <Field label="Text"><input type="color" value={kit.caption.color} onChange={(e) => cap({ color: e.target.value })} /></Field>
              <Field label="Highlight"><input type="color" value={kit.caption.highlight} onChange={(e) => cap({ highlight: e.target.value })} /></Field>
              <Field label="Outline"><input type="color" value={kit.caption.outline_color} onChange={(e) => cap({ outline_color: e.target.value })} /></Field>
              <Field label={`Outline ${kit.caption.outline}px`}><input type="range" min={0} max={14} value={kit.caption.outline} onChange={(e) => cap({ outline: Number(e.target.value) })} className="mt-3 w-full" /></Field>
            </div>
            <div className="grid grid-cols-3 gap-4">
              <Field label="Words per line"><Select value={String(kit.caption.words_per_line)} onChange={(v) => cap({ words_per_line: Number(v) })} options={["1", "2", "3", "4", "5", "6"]} /></Field>
              <Field label="Animation"><Select value={kit.caption.highlight_mode} onChange={(v) => cap({ highlight_mode: v })} options={[["word", "Word highlight"], ["none", "Static"]]} /></Field>
              <Field label={`Position ${Math.round(kit.caption.position * 100)}%`}><input type="range" min={20} max={90} value={Math.round(kit.caption.position * 100)} onChange={(e) => cap({ position: Number(e.target.value) / 100 })} className="mt-3 w-full" /></Field>
            </div>
            <Toggle checked={kit.caption.uppercase} onChange={(v) => cap({ uppercase: v })} label="UPPERCASE" />
          </section>

          <section className="space-y-4 rounded-2xl border border-ink-800 bg-ink-900 p-5">
            <h3 className="text-sm font-semibold text-white">Hook banner</h3>
            <Toggle checked={kit.hook.enabled} onChange={(v) => hook({ enabled: v })} label="Show the AI hook title at the start" />
            <div className="grid grid-cols-3 gap-4">
              <Field label="Text"><input type="color" value={kit.hook.text_color} onChange={(e) => hook({ text_color: e.target.value })} /></Field>
              <Field label="Box"><input type="color" value={kit.hook.bg} onChange={(e) => hook({ bg: e.target.value })} /></Field>
              <Field label="Seconds"><Select value={String(kit.hook.seconds)} onChange={(v) => hook({ seconds: Number(v) })} options={["2", "3", "4", "5"]} /></Field>
            </div>
          </section>

          <section className="space-y-4 rounded-2xl border border-ink-800 bg-ink-900 p-5">
            <h3 className="text-sm font-semibold text-white">Logo, layout & music</h3>
            <div className="flex items-center gap-3">
              <Button onClick={() => pick("logo")}><ImageIcon className="h-4 w-4" />{kit.logo.path ? "Change logo" : "Add logo"}</Button>
              {kit.logo.path && <><span className="truncate text-xs text-ink-400">{kit.logo.path.split(/[\\/]/).pop()}</span><Button size="sm" variant="ghost" onClick={() => set({ logo: { ...kit.logo, path: "" } })}>Remove</Button></>}
            </div>
            {kit.logo.path && <div className="grid grid-cols-3 gap-4">
              <Field label="Corner"><Select value={kit.logo.position} onChange={(v) => set({ logo: { ...kit.logo, position: v } })} options={["top-left", "top-right", "bottom-left", "bottom-right"]} /></Field>
              <Field label={`Size ${Math.round(kit.logo.scale * 100)}%`}><input type="range" min={6} max={40} value={Math.round(kit.logo.scale * 100)} onChange={(e) => set({ logo: { ...kit.logo, scale: Number(e.target.value) / 100 } })} className="mt-3 w-full" /></Field>
              <Field label={`Opacity ${Math.round(kit.logo.opacity * 100)}%`}><input type="range" min={20} max={100} value={Math.round(kit.logo.opacity * 100)} onChange={(e) => set({ logo: { ...kit.logo, opacity: Number(e.target.value) / 100 } })} className="mt-3 w-full" /></Field>
            </div>}
            <Field label="Default layout"><Select value={kit.layout} onChange={(v) => set({ layout: v })} options={[["auto", "Auto"], ["fill", "Fill"], ["split", "Split"], ["fit", "Fit"]]} /></Field>
            <div className="flex items-center gap-3">
              <Button onClick={() => pick("music")}><Music className="h-4 w-4" />{kit.music.path ? "Change music" : "Add background music"}</Button>
              {kit.music.path && <span className="truncate text-xs text-ink-400">{kit.music.path.split(/[\\/]/).pop()}</span>}
            </div>
            {kit.music.path && <Field label={`Music volume ${Math.round(kit.music.volume * 100)}%`}><input type="range" min={2} max={50} value={Math.round(kit.music.volume * 100)} onChange={(e) => set({ music: { ...kit.music, volume: Number(e.target.value) / 100 } })} className="w-full" /></Field>}
            <p className="text-xs text-ink-500">Only use music you own or have a licence for; platforms mute or block unlicensed tracks.</p>
          </section>
          <div className="flex gap-2">
            <Button variant="primary" onClick={save}>Save kit</Button>
            {!cur.is_default && <Button onClick={async () => { await api.updateKit(cur.id, { name: cur.name, kit, is_default: true }); load(cur.id); toast("Set as default"); }}><Star className="h-4 w-4" />Make default</Button>}
            {kits.length > 1 && <Button variant="danger" onClick={async () => { if (confirm(`Delete ${cur.name}?`)) { await api.deleteKit(cur.id); setCur(null); load(); } }}><Trash2 className="h-4 w-4" /></Button>}
          </div>
        </div>

        <div>
          <div className="sticky top-6">
            <div className="text-xs font-medium uppercase tracking-wide text-ink-400">Preview</div>
            <div className="relative mt-2 aspect-[9/16] overflow-hidden rounded-2xl bg-gradient-to-b from-ink-700 to-ink-850">
              {kit.hook.enabled && <div className="absolute left-1/2 top-[12%] -translate-x-1/2 rounded px-2 py-1 text-center text-[15px] font-black" style={{ background: kit.hook.bg, color: kit.hook.text_color, fontFamily: kit.hook.font }}>The truth about<br />starting over</div>}
              {kit.caption.enabled && <div className="absolute left-0 right-0 text-center font-black" style={{ top: `${kit.caption.position * 100}%`, transform: "translateY(-50%)", fontFamily: kit.caption.font, fontSize: kit.caption.size / 3.6, color: kit.caption.color, WebkitTextStroke: `${kit.caption.outline / 2}px ${kit.caption.outline_color}`, paintOrder: "stroke fill" }}>
                {(kit.caption.uppercase ? ["THIS", "CHANGED", "EVERYTHING"] : ["This", "changed", "everything"]).slice(0, kit.caption.words_per_line).map((w, i) => <span key={i} style={{ color: i === 1 && kit.caption.highlight_mode === "word" ? kit.caption.highlight : undefined }}>{w} </span>)}
              </div>}
              {kit.logo.path && <div className={cx("absolute rounded bg-white/80 px-1 text-[9px] text-black", kit.logo.position.includes("top") ? "top-3" : "bottom-3", kit.logo.position.includes("left") ? "left-3" : "right-3")}>LOGO</div>}
            </div>
          </div>
        </div>
      </div>
      <PromptDialog open={naming} title="New brand kit" label="Name" initial="My brand" onClose={() => setNaming(false)}
        onSubmit={async (name) => { const r = await api.createKit({ name, kit: cur.kit, is_default: false }); load(r.id); }} />
    </div>
  );
}
