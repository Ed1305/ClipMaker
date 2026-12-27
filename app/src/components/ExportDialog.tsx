import { useEffect, useState } from "react";
import { Download, FolderOpen } from "lucide-react";
import { api, waitJob } from "../api";
import type { Job } from "../types";
import { Bar, Button, Field, Modal, Segmented, Toggle, useToast } from "../ui";

export default function ExportDialog({ clipIds, open, onClose }: { clipIds: string[]; open: boolean; onClose: () => void }) {
  const toast = useToast();
  const [quality, setQuality] = useState("1080");
  const [dir, setDir] = useState("");
  const [srt, setSrt] = useState(false);
  const [xml, setXml] = useState(false);
  const [job, setJob] = useState<Job | null>(null);

  useEffect(() => {
    if (!open) return;
    setJob(null);
    api.settings().then((s) => { setDir(s.export_dir); setQuality(s.export_quality || "1080"); });
  }, [open]);

  async function go() {
    try {
      const { job_id } = await api.export({ clip_ids: clipIds, quality, out_dir: dir, srt, xml });
      const j = await waitJob(job_id, setJob);
      if (j.status === "done") {
        toast(`Exported ${clipIds.length} clip${clipIds.length > 1 ? "s" : ""}`);
      } else if (j.status === "failed") toast(j.error || "Export failed", "err");
    } catch (e: any) { toast(e.message, "err"); }
  }

  const running = job && !["done", "failed", "cancelled"].includes(job.status);
  return (
    <Modal open={open} onClose={() => { if (!running) onClose(); }} title={`Export ${clipIds.length} clip${clipIds.length === 1 ? "" : "s"}`}
      footer={job?.status === "done" ? (
        <><Button onClick={() => window.cm?.openPath(job.result.dir)}><FolderOpen className="h-4 w-4" />Open folder</Button><Button variant="primary" onClick={onClose}>Done</Button></>
      ) : running ? <Button variant="danger" onClick={() => api.cancelJob(job!.id)}>Cancel</Button> : (
        <><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" onClick={go}><Download className="h-4 w-4" />Export</Button></>
      )}>
      {job ? (
        <div className="space-y-3 py-2">
          <div className="text-sm text-ink-300">{job.status === "done" ? "All done." : job.status === "failed" ? job.error : job.detail || "Starting…"}</div>
          <Bar value={job.status === "done" ? 1 : job.progress} />
          {job.status === "done" && <div className="max-h-40 overflow-y-auto rounded-lg bg-ink-850 p-3 text-xs text-ink-400">{job.result.files.map((f: string) => <div key={f} className="truncate">{f}</div>)}</div>}
        </div>
      ) : (
        <div className="space-y-5">
          <Field label="Quality" hint={quality === "uhd" ? "2160×3840. Real UHD from vertical 4K sources or Fit layout; a vertical crop of 16:9 4K is upscaled from 1215×2160." : quality === "native" ? "Full resolution of the cropped source, no upscaling." : "1080×1920, the standard for all platforms."}>
            <Segmented value={quality} onChange={setQuality} options={[["1080", "1080p"], ["uhd", "4K UHD"], ["native", "Native"]]} />
          </Field>
          <Field label="Save to">
            <div className="flex gap-2">
              <div className="flex-1 truncate rounded-lg border border-ink-700 bg-ink-850 px-3 py-2 text-sm text-ink-300">{dir}</div>
              <Button onClick={async () => { const d = await window.cm?.pickFolder(); if (d) setDir(d); }}>Change</Button>
            </div>
          </Field>
          <div className="divide-y divide-ink-800">
            <Toggle checked={srt} onChange={setSrt} label="Also save subtitles (.srt)" />
            <Toggle checked={xml} onChange={setXml} label="Also save Premiere Pro / DaVinci XML" hint="Edit the cut on the original footage" />
          </div>
        </div>
      )}
    </Modal>
  );
}
