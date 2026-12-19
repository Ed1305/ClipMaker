// Engine client. In Electron the port/token come from the main process; in a plain browser
// (dev/testing) pass ?port=&token= in the URL once and they are remembered.
import type { Project, Clip, Job, Settings, BrandKit, Recipe, Collection, Account, Post, SystemInfo, Probe, ObsStatus } from "./types";

declare global {
  interface Window {
    cm?: {
      engineInfo: () => Promise<{ port: number; token: string } | null>;
      onEngine: (cb: (e: { type: string; info?: { port: number; token: string }; message?: string }) => void) => void;
      pickVideo: () => Promise<string | null>;
      pickFile: (filters?: { name: string; extensions: string[] }[]) => Promise<string | null>;
      pickFolder: () => Promise<string | null>;
      openPath: (p: string) => Promise<string>;
      showItem: (p: string) => Promise<void>;
      openExternal: (u: string) => Promise<void>;
      loginItem: (on?: boolean) => Promise<boolean>;
      version: () => Promise<string>;
      metaLogin: (appId: string, version: string) => Promise<string>;
      pathForFile: (f: File) => string;
    };
  }
}

let base = "";
let token = "";
const listeners = new Set<() => void>();
export const engineState = { ready: false, error: "" };

function notify() { listeners.forEach((l) => l()); }
export function onEngineChange(fn: () => void) { listeners.add(fn); return () => { listeners.delete(fn); }; }

function setInfo(info: { port: number; token: string }) {
  base = `http://127.0.0.1:${info.port}`;
  token = info.token;
  engineState.ready = true;
  engineState.error = "";
  notify();
}

export async function initEngine() {
  if (window.cm) {
    window.cm.onEngine((e) => {
      if (e.type === "ready" && e.info) setInfo(e.info);
      if (e.type === "error") { engineState.error = e.message || "Engine failed"; notify(); }
    });
    const info = await window.cm.engineInfo();
    if (info) setInfo(info);
    return;
  }
  const u = new URLSearchParams(location.search);
  const port = u.get("port") || localStorage.getItem("cm_port");
  const tok = u.get("token") || localStorage.getItem("cm_token") || "";
  if (port) {
    localStorage.setItem("cm_port", port);
    localStorage.setItem("cm_token", tok);
    setInfo({ port: Number(port), token: tok });
  } else {
    engineState.error = "Open ClickMaker from the desktop app (no engine connection).";
    notify();
  }
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  if (!engineState.ready) throw new Error("Engine is starting…");
  const r = await fetch(base + path, {
    method,
    headers: { "Content-Type": "application/json", "X-CM-Token": token },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const txt = await r.text();
  const js = txt ? JSON.parse(txt) : null;
  if (!r.ok) throw new Error((js && js.detail) || `HTTP ${r.status}`);
  return js as T;
}

export const mediaUrl = (p?: string | null) => (p ? `${base}/media?path=${encodeURIComponent(p)}&t=${token}` : "");

export const api = {
  system: () => req<SystemInfo>("GET", "/system"),
  settings: () => req<Settings>("GET", "/settings"),
  saveSettings: (s: Partial<Settings>) => req<Settings>("PUT", "/settings", s),
  testAI: () => req<{ result: string }>("POST", "/settings/test-ai"),
  probe: (path: string) => req<Probe>("POST", "/probe", { path }),
  projects: () => req<Project[]>("GET", "/projects"),
  project: (id: string) => req<Project>("GET", `/projects/${id}`),
  createProject: (b: unknown) => req<Project>("POST", "/projects", b),
  deleteProject: (id: string) => req("DELETE", `/projects/${id}`),
  cancelProject: (id: string) => req("POST", `/projects/${id}/cancel`),
  retryProject: (id: string) => req("POST", `/projects/${id}/retry`),
  reprompt: (id: string, b: unknown) => req("POST", `/projects/${id}/reprompt`, b),
  transcript: (id: string) => req<{ words: [number, number, string][] }>("GET", `/projects/${id}/transcript`),
  clips: (id: string, sort = "score") => req<Clip[]>("GET", `/projects/${id}/clips?sort=${sort}`),
  clip: (id: string) => req<Clip>("GET", `/clips/${id}`),
  patchClip: (id: string, b: unknown) => req<Clip>("PATCH", `/clips/${id}`, b),
  previewClip: (id: string) => req<{ job_id: string }>("POST", `/clips/${id}/preview`),
  duplicateClip: (id: string) => req<Clip>("POST", `/clips/${id}/duplicate`),
  export: (b: unknown) => req<{ job_id: string }>("POST", "/exports", b),
  job: (id: string) => req<Job>("GET", `/jobs/${id}`),
  jobs: (active = 1) => req<Job[]>("GET", `/jobs?active=${active}`),
  cancelJob: (id: string) => req("POST", `/jobs/${id}/cancel`),
  brandKits: () => req<BrandKit[]>("GET", "/brand-kits"),
  createKit: (b: unknown) => req<{ id: string }>("POST", "/brand-kits", b),
  updateKit: (id: string, b: unknown) => req("PUT", `/brand-kits/${id}`, b),
  deleteKit: (id: string) => req("DELETE", `/brand-kits/${id}`),
  importAsset: (path: string, kind: string) => req<{ path: string }>("POST", "/assets", { path, kind }),
  fonts: () => req<string[]>("GET", "/fonts"),
  recipes: () => req<Recipe[]>("GET", "/recipes"),
  createRecipe: (b: unknown) => req<{ id: string }>("POST", "/recipes", b),
  updateRecipe: (id: string, b: unknown) => req("PUT", `/recipes/${id}`, b),
  deleteRecipe: (id: string) => req("DELETE", `/recipes/${id}`),
  collections: () => req<Collection[]>("GET", "/collections"),
  createCollection: (name: string) => req<{ id: string }>("POST", "/collections", { name }),
  deleteCollection: (id: string) => req("DELETE", `/collections/${id}`),
  collectionItems: (id: string) => req<Clip[]>("GET", `/collections/${id}/items`),
  addToCollection: (id: string, clip_id: string) => req("POST", `/collections/${id}/items`, { clip_id }),
  removeFromCollection: (id: string, clip_id: string) => req("DELETE", `/collections/${id}/items/${clip_id}`),
  accounts: () => req<Account[]>("GET", "/social/accounts"),
  connect: (platform: string) => req<{ state: string; auth_url: string }>("POST", `/social/connect/${platform}`),
  connectStatus: (state: string) => req<{ status: string; error?: string }>("GET", `/social/connect-status/${state}`),
  connectMeta: (user_token: string) => req<{ accounts: string[] }>("POST", "/social/meta", { user_token }),
  disconnect: (id: string) => req("DELETE", `/social/accounts/${id}`),
  posts: (frm = 0, to = 4102444800, clip_id?: string) =>
    req<Post[]>("GET", `/posts?frm=${frm}&to=${to}${clip_id ? `&clip_id=${clip_id}` : ""}`),
  createPosts: (b: unknown) => req<{ post_ids: string[] }>("POST", "/posts", b),
  patchPost: (id: string, b: unknown) => req("PATCH", `/posts/${id}`, b),
  deletePost: (id: string) => req("DELETE", `/posts/${id}`),
  retryPost: (id: string) => req("POST", `/posts/${id}/retry`),
  obsStatus: () => req<ObsStatus>("GET", "/obs/status"),
  obsReconnect: () => req("POST", "/obs/reconnect"),
  obsMark: (kind: "start" | "end") => req<{ kind: string; t_ms: number }>("POST", "/obs/mark", { kind }),
};

export async function waitJob(id: string, onTick?: (j: Job) => void): Promise<Job> {
  for (;;) {
    const j = await api.job(id);
    onTick?.(j);
    if (["done", "failed", "cancelled"].includes(j.status)) return j;
    await new Promise((r) => setTimeout(r, 800));
  }
}
