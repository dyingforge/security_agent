const BASE = "http://localhost:8642";

export async function uploadFiles(
  files: File[],
  relativePaths?: Map<File, string>
): Promise<{ session_id: string; files: string[]; sol_files: string[] }> {
  const form = new FormData();
  files.forEach((f) => {
    const relPath =
      relativePaths?.get(f) ||
      (f as any).webkitRelativePath ||
      f.name;
    const blob = new File([f], relPath, { type: f.type });
    form.append("files", blob);
  });
  const res = await fetch(`${BASE}/api/upload`, { method: "POST", body: form });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function startAudit(
  sessionId: string,
  focusFiles: string[]
): Promise<{ audit_id: string; status: string }> {
  const res = await fetch(`${BASE}/api/audit/${sessionId}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ focus_files: focusFiles }),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export type ExploitStatus =
  | "pending"
  | "running"
  | "verified"
  | "failed"
  | "error"
  | "skipped"
  | "no_forge";

export interface Finding {
  id: string;
  title: string;
  severity: string;
  file_path: string;
  line: number | null;
  description: string;
  exploit_status?: ExploitStatus;
  exploit_rounds?: number;
}

export interface AuditResult {
  status: "running" | "detected" | "done" | "error";
  phase?: "detecting" | "detected" | "exploiting" | "done" | "error";
  findings: Finding[];
  latency?: number;
  cost?: number;
  model?: string;
  n_primary?: number;
  n_context?: number;
  error?: string;
  started_at?: string;
  finished_at?: string;
  has_forge?: boolean;
}

export async function getAudit(auditId: string): Promise<AuditResult> {
  const res = await fetch(`${BASE}/api/audit/${auditId}`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function startVerify(
  auditId: string,
  findingIndices: number[]
): Promise<{ audit_id: string; status: string; verifying: number }> {
  const res = await fetch(`${BASE}/api/verify/${auditId}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ finding_indices: findingIndices }),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}
