import { api, waitJob } from "./api";

type Toast = (text: string, kind?: "ok" | "err" | "info") => void;

/** One-click save of finished clips as HD 1080x1920 MP4s into the export folder (Settings → Export),
 *  then shows the file in Explorer. An unchanged clip is copied from the HD file made while processing. */
export async function downloadClips(ids: string[], toast: Toast): Promise<string[]> {
  if (!ids.length) return [];
  const n = ids.length;
  toast(`Saving ${n} clip${n > 1 ? "s" : ""} in HD…`, "info");
  try {
    const s = await api.settings();
    const { job_id } = await api.export({ clip_ids: ids, quality: "1080", out_dir: s.export_dir, srt: false, xml: false });
    const j = await waitJob(job_id);
    if (j.status !== "done") {
      toast(j.status === "cancelled" ? "Saving was cancelled" : `Couldn't save: ${j.error || "unknown error"}`, "err");
      return [];
    }
    const files: string[] = (j.result?.files || []).filter((f: string) => f.toLowerCase().endsWith(".mp4"));
    toast(n === 1 && files[0] ? `Saved to ${files[0]}` : `Saved ${files.length} clips to ${j.result?.dir || s.export_dir}`);
    if (files[0]) window.cm?.showItem(files[0]);
    return files;
  } catch (e: any) {
    toast(`Couldn't save: ${e.message}`, "err");
    return [];
  }
}
