import { ApiError } from "./api";
import { MAX_UPLOAD_MB } from "./product";
/** Sends one file as it is and reports the share sent. fetch cannot report upload progress, so this uses XMLHttpRequest. */
export const upload = (path: string, file: File, onProgress: (percent: number) => void) => new Promise<void>((resolve, reject) => {
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024) { reject(new ApiError(413, "content_too_large", 0)); return; }
  const r = new XMLHttpRequest(); r.open("POST", `/api/v1${path}`);
  r.setRequestHeader("content-type", "application/octet-stream"); r.setRequestHeader("x-file-name", encodeURIComponent(file.name));
  r.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100)); };
  r.onerror = () => reject(new ApiError(0, "unavailable", 0));
  r.onload = () => {
    if (r.status < 300) { resolve(); return; }
    let code = "failed"; try { code = (JSON.parse(r.responseText) as { code?: string }).code ?? code; } catch { /* not JSON */ }
    reject(new ApiError(r.status, code, Number(r.getResponseHeader("retry-after")) || 0));
  };
  r.send(file);
});
