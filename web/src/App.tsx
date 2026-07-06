import { useState, useCallback, useEffect, useRef } from "react";
import { uploadFiles, startAudit, getAudit, startVerify, type Finding, type AuditResult, type ExploitStatus } from "./api";

type Phase = "upload" | "focus" | "detecting" | "review" | "verifying" | "report";

const SEVERITY_COLOR: Record<string, string> = {
  critical: "#dc2626",
  high: "#dc2626",
  medium: "#f59e0b",
  low: "#3b82f6",
  informational: "#6b7280",
};

function SeverityBadge({ severity }: { severity: string }) {
  const color = SEVERITY_COLOR[severity.toLowerCase()] || "#6b7280";
  return (
    <span style={{ background: color, color: "#fff", padding: "2px 10px", borderRadius: 4, fontSize: 12, fontWeight: 600, textTransform: "uppercase" }}>
      {severity}
    </span>
  );
}

const EXPLOIT_BADGE: Record<ExploitStatus, { label: string; bg: string; color: string }> = {
  verified: { label: "✓ Verified", bg: "#065f46", color: "#6ee7b7" },
  failed: { label: "✗ Unverified", bg: "#3b1818", color: "#fca5a5" },
  running: { label: "Verifying…", bg: "#1e1b4b", color: "#a5b4fc" },
  pending: { label: "Pending", bg: "#1e1e2e", color: "#888" },
  error: { label: "Error", bg: "#3b1818", color: "#fca5a5" },
  skipped: { label: "—", bg: "transparent", color: "#555" },
  no_forge: { label: "No Forge", bg: "#1e1e2e", color: "#888" },
};

function ExploitBadge({ status, rounds }: { status?: ExploitStatus; rounds?: number }) {
  if (!status || status === "skipped") return null;
  const cfg = EXPLOIT_BADGE[status] || EXPLOIT_BADGE.pending;
  return (
    <span style={{ background: cfg.bg, color: cfg.color, padding: "2px 8px", borderRadius: 4, fontSize: 11, fontWeight: 600, whiteSpace: "nowrap" }}>
      {cfg.label}{rounds ? ` (${rounds}r)` : ""}
    </span>
  );
}

function FindingCard({ f, open, toggle, checkbox }: { f: Finding; open: boolean; toggle: () => void; checkbox?: React.ReactNode }) {
  return (
    <div style={{ border: "1px solid #2a2a3a", borderRadius: 8, marginBottom: 12, background: "#16161e", overflow: "hidden" }}>
      <div
        onClick={toggle}
        style={{ padding: "14px 18px", cursor: "pointer", display: "flex", alignItems: "center", gap: 12, borderBottom: open ? "1px solid #2a2a3a" : "none" }}
      >
        {checkbox}
        <SeverityBadge severity={f.severity} />
        <span style={{ fontWeight: 600, flex: 1 }}>{f.id} — {f.title}</span>
        <ExploitBadge status={f.exploit_status} rounds={f.exploit_rounds} />
        <span style={{ color: "#888", fontSize: 13 }}>{f.file_path}{f.line ? `:${f.line}` : ""}</span>
        <span style={{ color: "#666" }}>{open ? "▲" : "▼"}</span>
      </div>
      {open && (
        <div style={{ padding: "16px 18px", color: "#ccc", lineHeight: 1.7, whiteSpace: "pre-wrap", fontSize: 14 }}>
          {f.description || "No description."}
        </div>
      )}
    </div>
  );
}

function sevRank(s: string) {
  return { critical: 0, high: 0, medium: 1, low: 2, informational: 3 }[s.toLowerCase()] ?? 4;
}

export default function App() {
  const [phase, setPhase] = useState<Phase>("upload");
  const [sessionId, setSessionId] = useState("");
  const [fileList, setFileList] = useState<string[]>([]);
  const [focusSet, setFocusSet] = useState<Set<string>>(new Set());
  const [auditId, setAuditId] = useState("");
  const [result, setResult] = useState<AuditResult | null>(null);
  const [error, setError] = useState("");
  const [uploading, setUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [openIdx, setOpenIdx] = useState<number | null>(null);
  const [filterSev, setFilterSev] = useState("all");
  const [verifySet, setVerifySet] = useState<Set<number>>(new Set());
  const fileInputRef = useRef<HTMLInputElement>(null);
  const folderInputRef = useRef<HTMLInputElement>(null);

  const filtered = result?.findings.filter(
    (f) => filterSev === "all" || f.severity.toLowerCase() === filterSev
  ) ?? [];

  const doUpload = useCallback(async (files: File[], paths?: Map<File, string>) => {
    const EXCLUDED = ["node_modules/", "/.git/", "/out/", "/cache-forge/", "/artifacts/", "/.deps/"];
    const cleanFiles = files.filter((f) => {
      const name = paths?.get(f) || (f as any).webkitRelativePath || f.name;
      return !EXCLUDED.some((ex) => name.includes(ex));
    });
    if (!cleanFiles.length) {
      setError("No files found after excluding node_modules, .git, etc.");
      return;
    }
    setError("");
    setUploading(true);
    try {
      const res = await uploadFiles(cleanFiles, paths);
      setSessionId(res.session_id);
      setFileList(res.sol_files);
      setFocusSet(new Set(res.sol_files));
      if (!res.sol_files.length) {
        setError("No .sol files found in uploaded project");
        return;
      }
      setPhase("focus");
    } catch (e: any) {
      setError(e.message || "Upload failed");
    } finally {
      setUploading(false);
    }
  }, []);

  const readEntry = (entry: FileSystemEntry, basePath: string): Promise<{ file: File; path: string }[]> => {
    return new Promise((resolve) => {
      if (entry.isFile) {
        (entry as FileSystemFileEntry).file((f) => {
          resolve([{ file: f, path: basePath + entry.name }]);
        }, () => resolve([]));
      } else {
        const reader = (entry as FileSystemDirectoryEntry).createReader();
        reader.readEntries(async (entries) => {
          const all: { file: File; path: string }[] = [];
          for (const e of entries) {
            const sub = await readEntry(e, basePath + entry.name + "/");
            all.push(...sub);
          }
          resolve(all);
        }, () => resolve([]));
      }
    });
  };

  const handleDrop = useCallback(
    async (e: React.DragEvent) => {
      e.preventDefault();
      setDragOver(false);
      const items = e.dataTransfer.items;
      const entries: FileSystemEntry[] = [];
      for (let i = 0; i < items.length; i++) {
        const entry = items[i].webkitGetAsEntry?.();
        if (entry) entries.push(entry);
      }
      if (entries.length > 0) {
        const all: { file: File; path: string }[] = [];
        for (const entry of entries) {
          all.push(...(await readEntry(entry, "")));
        }
        const pathMap = new Map<File, string>();
        const files = all.map(({ file, path }) => {
          pathMap.set(file, path);
          return file;
        });
        doUpload(files, pathMap);
      } else {
        const files: File[] = [];
        for (let i = 0; i < items.length; i++) {
          const f = items[i].getAsFile();
          if (f) files.push(f);
        }
        doUpload(files);
      }
    },
    [doUpload]
  );

  const handleStartDetect = useCallback(async () => {
    setError("");
    try {
      const focused = [...focusSet];
      const res = await startAudit(sessionId, focused.length < fileList.length ? focused : []);
      setAuditId(res.audit_id);
      setPhase("detecting");
    } catch (e: any) {
      setError(e.message || "Failed to start");
    }
  }, [sessionId, focusSet, fileList]);

  const handleStartVerify = useCallback(async () => {
    if (!auditId) return;
    setError("");
    try {
      await startVerify(auditId, [...verifySet]);
      setPhase("verifying");
    } catch (e: any) {
      setError(e.message || "Failed to start verification");
    }
  }, [auditId, verifySet]);

  useEffect(() => {
    if ((phase !== "detecting" && phase !== "verifying") || !auditId) return;
    let active = true;
    const poll = async () => {
      while (active) {
        try {
          const r = await getAudit(auditId);
          setResult(r);
          if (phase === "detecting" && r.status === "detected") {
            const highMed = r.findings
              .map((f, i) => ({ f, i }))
              .filter(({ f }) => sevRank(f.severity) <= 1)
              .map(({ i }) => i);
            setVerifySet(new Set(highMed));
            setPhase("review");
            break;
          }
          if (r.status === "done" || r.status === "error") {
            setPhase("report");
            break;
          }
        } catch { /* retry */ }
        await new Promise((resolve) => setTimeout(resolve, 1500));
      }
    };
    poll();
    return () => { active = false; };
  }, [phase, auditId]);

  const toggleVerify = (i: number) => {
    setVerifySet((prev) => {
      const next = new Set(prev);
      next.has(i) ? next.delete(i) : next.add(i);
      return next;
    });
  };

  const toggleFocus = (f: string) => {
    setFocusSet((prev) => {
      const next = new Set(prev);
      next.has(f) ? next.delete(f) : next.add(f);
      return next;
    });
  };

  const reset = () => {
    setPhase("upload");
    setSessionId("");
    setFileList([]);
    setFocusSet(new Set());
    setAuditId("");
    setResult(null);
    setError("");
    setOpenIdx(null);
    setVerifySet(new Set());
  };

  return (
    <div style={{ minHeight: "100vh", background: "#0e0e14", color: "#e0e0e0", fontFamily: "'Inter', system-ui, sans-serif" }}>
      <header style={{ padding: "20px 32px", borderBottom: "1px solid #1e1e2e", display: "flex", alignItems: "center", gap: 14 }}>
        <span style={{ fontSize: 22, fontWeight: 700, color: "#a78bfa" }}>Securitas</span>
        <span style={{ color: "#666", fontSize: 14 }}>Smart Contract Audit Agent</span>
        {phase !== "upload" && (
          <button onClick={reset} style={{ marginLeft: "auto", background: "none", border: "1px solid #333", color: "#aaa", padding: "6px 14px", borderRadius: 6, cursor: "pointer" }}>
            New Audit
          </button>
        )}
      </header>

      <main style={{ maxWidth: 900, margin: "0 auto", padding: "40px 24px" }}>
        {error && (
          <div style={{ background: "#2d1215", border: "1px solid #dc2626", borderRadius: 8, padding: "12px 16px", marginBottom: 20, color: "#fca5a5" }}>
            {error}
          </div>
        )}

        {phase === "upload" && (
          <div
            onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={handleDrop}
            style={{
              border: `2px dashed ${dragOver ? "#a78bfa" : "#333"}`,
              borderRadius: 16, padding: "60px 40px", textAlign: "center",
              transition: "border-color 0.2s", background: dragOver ? "#1a1a2e" : "transparent",
            }}
          >
            <div style={{ fontSize: 48, marginBottom: 16 }}>📁</div>
            <div style={{ fontSize: 18, fontWeight: 600, marginBottom: 8 }}>
              {uploading ? "Uploading..." : "Drop project folder or .sol files here"}
            </div>
            <div style={{ color: "#888", fontSize: 14, marginBottom: 20 }}>
              Supports folder drag-drop — automatically scans for .sol files
            </div>
            <div style={{ display: "flex", gap: 12, justifyContent: "center" }}>
              <button onClick={(e) => { e.stopPropagation(); folderInputRef.current?.click(); }} style={btnPrimary}>
                Select Folder
              </button>
              <button onClick={(e) => { e.stopPropagation(); fileInputRef.current?.click(); }} style={{ ...btnPrimary, background: "#374151" }}>
                Select Files
              </button>
            </div>
            <input ref={folderInputRef} type="file"
              // @ts-expect-error webkitdirectory is non-standard
              webkitdirectory="" directory="" style={{ display: "none" }}
              onChange={(e) => { if (e.target.files) doUpload([...e.target.files]); }}
            />
            <input ref={fileInputRef} type="file" multiple accept=".sol" style={{ display: "none" }}
              onChange={(e) => { if (e.target.files) doUpload([...e.target.files]); }}
            />
          </div>
        )}

        {phase === "focus" && (
          <div>
            <h2 style={{ fontSize: 20, fontWeight: 700, marginBottom: 8 }}>Select Focus Files</h2>
            <p style={{ color: "#888", fontSize: 14, marginBottom: 20 }}>
              Checked files will be fully analyzed. Unchecked files provide context only (signatures).
            </p>
            <div style={{ display: "flex", gap: 8, marginBottom: 16 }}>
              <button onClick={() => setFocusSet(new Set(fileList))} style={btnSmall}>Select All</button>
              <button onClick={() => setFocusSet(new Set())} style={btnSmall}>Deselect All</button>
            </div>
            <div style={{ border: "1px solid #2a2a3a", borderRadius: 8, overflow: "hidden" }}>
              {fileList.map((f) => (
                <label key={f} style={{ display: "flex", alignItems: "center", gap: 10, padding: "10px 16px", borderBottom: "1px solid #1e1e2e", cursor: "pointer", background: focusSet.has(f) ? "#1a1a2e" : "transparent" }}>
                  <input type="checkbox" checked={focusSet.has(f)} onChange={() => toggleFocus(f)} />
                  <span style={{ fontFamily: "monospace", fontSize: 14 }}>{f}</span>
                  {focusSet.has(f)
                    ? <span style={{ marginLeft: "auto", color: "#a78bfa", fontSize: 11, fontWeight: 600 }}>PRIMARY</span>
                    : <span style={{ marginLeft: "auto", color: "#555", fontSize: 11 }}>context</span>
                  }
                </label>
              ))}
            </div>
            <button onClick={handleStartDetect} disabled={focusSet.size === 0} style={{ ...btnPrimary, marginTop: 20, width: "100%" }}>
              Start Audit ({focusSet.size} focus / {fileList.length - focusSet.size} context)
            </button>
          </div>
        )}

        {phase === "detecting" && (
          <div style={{ padding: "60px 0", textAlign: "center" }}>
            <div style={{ fontSize: 40, marginBottom: 16, animation: "spin 2s linear infinite" }}>⚙️</div>
            <div style={{ fontSize: 18, fontWeight: 600, marginBottom: 8 }}>Detecting vulnerabilities...</div>
            <div style={{ color: "#888", fontSize: 14 }}>LLM is analyzing your contracts</div>
            <style>{`@keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }`}</style>
          </div>
        )}

        {phase === "review" && result && (
          <div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 12, marginBottom: 28 }}>
              <StatCard label="Findings" value={String(result.findings.length)} />
              <StatCard label="Detection Time" value={`${result.latency ?? 0}s`} />
              <StatCard label="Cost" value={`$${result.cost ?? 0}`} />
              <StatCard label="Forge" value={result.has_forge ? "Available" : "N/A"} />
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 20 }}>
              <h2 style={{ fontSize: 20, fontWeight: 700, margin: 0 }}>
                Detected {result.findings.length} Finding{result.findings.length !== 1 ? "s" : ""}
              </h2>
              <span style={{ color: "#888", fontSize: 14 }}>— Select which to verify with Foundry exploit</span>
            </div>

            {result.findings.length === 0 ? (
              <div style={{ textAlign: "center", padding: 40, color: "#666", border: "1px solid #2a2a3a", borderRadius: 8 }}>
                No vulnerabilities detected.
              </div>
            ) : (
              <>
                <div style={{ display: "flex", gap: 8, marginBottom: 16 }}>
                  <button onClick={() => {
                    const hm = result.findings.map((f, i) => ({ f, i })).filter(({ f }) => sevRank(f.severity) <= 1).map(({ i }) => i);
                    setVerifySet(new Set(hm));
                  }} style={btnSmall}>Select High/Medium</button>
                  <button onClick={() => setVerifySet(new Set(result.findings.map((_, i) => i)))} style={btnSmall}>Select All</button>
                  <button onClick={() => setVerifySet(new Set())} style={btnSmall}>Deselect All</button>
                </div>

                {result.findings.map((f, i) => (
                  <FindingCard key={f.id + i} f={f} open={openIdx === i} toggle={() => setOpenIdx(openIdx === i ? null : i)}
                    checkbox={
                      result.has_forge ? (
                        <input type="checkbox" checked={verifySet.has(i)}
                          onChange={(e) => { e.stopPropagation(); toggleVerify(i); }}
                          onClick={(e) => e.stopPropagation()}
                          style={{ width: 16, height: 16, accentColor: "#7c3aed" }}
                        />
                      ) : undefined
                    }
                  />
                ))}

                {result.has_forge ? (
                  <button onClick={handleStartVerify} disabled={verifySet.size === 0}
                    style={{ ...btnPrimary, marginTop: 16, width: "100%", background: verifySet.size === 0 ? "#333" : "#059669" }}>
                    Verify {verifySet.size} Finding{verifySet.size !== 1 ? "s" : ""} with Exploit
                  </button>
                ) : (
                  <div style={{ textAlign: "center", padding: 16, color: "#888", fontSize: 14, marginTop: 16, border: "1px solid #2a2a3a", borderRadius: 8 }}>
                    No Foundry project detected — exploit verification unavailable
                  </div>
                )}

                <button onClick={() => setPhase("report")} style={{ ...btnSmall, marginTop: 12, width: "100%", textAlign: "center" }}>
                  Skip Verification → View Report
                </button>
              </>
            )}
          </div>
        )}

        {phase === "verifying" && result && (
          <div style={{ padding: "40px 0" }}>
            <div style={{ textAlign: "center", marginBottom: 32 }}>
              <div style={{ fontSize: 40, marginBottom: 16, animation: "spin 2s linear infinite" }}>🔬</div>
              <div style={{ fontSize: 18, fontWeight: 600, marginBottom: 8 }}>Verifying exploits...</div>
              <div style={{ color: "#888", fontSize: 14 }}>
                Testing {result.findings.filter((f) => f.exploit_status === "running" || f.exploit_status === "pending").length} finding(s) with Foundry
              </div>
              <style>{`@keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }`}</style>
            </div>
            <div style={{ border: "1px solid #2a2a3a", borderRadius: 8, overflow: "hidden" }}>
              {result.findings.map((f, i) => {
                if (!verifySet.has(i) && f.exploit_status !== "running" && f.exploit_status !== "verified" && f.exploit_status !== "failed") return null;
                return (
                  <div key={f.id + i} style={{ display: "flex", alignItems: "center", gap: 12, padding: "10px 16px", borderBottom: "1px solid #1e1e2e" }}>
                    <SeverityBadge severity={f.severity} />
                    <span style={{ flex: 1, fontSize: 14 }}>{f.id} — {f.title}</span>
                    <ExploitBadge status={f.exploit_status} rounds={f.exploit_rounds} />
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {phase === "report" && result && (
          <div>
            {result.status === "error" ? (
              <div style={{ background: "#2d1215", border: "1px solid #dc2626", borderRadius: 8, padding: 20, color: "#fca5a5" }}>
                <strong>Audit failed:</strong> {result.error}
              </div>
            ) : (
              <>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 12, marginBottom: 28 }}>
                  <StatCard label="Findings" value={String(result.findings.length)} />
                  <StatCard label="Latency" value={`${result.latency ?? 0}s`} />
                  <StatCard label="Cost" value={`$${result.cost ?? 0}`} />
                  <StatCard label="Model" value={result.model || "—"} />
                </div>

                <div style={{ display: "flex", gap: 8, marginBottom: 20, flexWrap: "wrap" }}>
                  {["all", "high", "medium", "low"].map((sev) => {
                    const count = sev === "all"
                      ? result.findings.length
                      : result.findings.filter((f) => f.severity.toLowerCase() === sev).length;
                    return (
                      <button key={sev} onClick={() => setFilterSev(sev)} style={{ ...btnSmall, borderColor: filterSev === sev ? "#a78bfa" : "#333" }}>
                        {sev === "all" ? "All" : sev.charAt(0).toUpperCase() + sev.slice(1)} ({count})
                      </button>
                    );
                  })}
                </div>

                {filtered.length === 0 ? (
                  <div style={{ textAlign: "center", padding: 40, color: "#666" }}>No findings in this category.</div>
                ) : (
                  filtered.map((f, i) => (
                    <FindingCard key={f.id + i} f={f} open={openIdx === i} toggle={() => setOpenIdx(openIdx === i ? null : i)} />
                  ))
                )}
              </>
            )}
          </div>
        )}
      </main>
    </div>
  );
}

function StatCard({ label, value }: { label: string; value: string }) {
  return (
    <div style={{ background: "#16161e", border: "1px solid #2a2a3a", borderRadius: 8, padding: "14px 16px", textAlign: "center" }}>
      <div style={{ fontSize: 22, fontWeight: 700, color: "#a78bfa" }}>{value}</div>
      <div style={{ fontSize: 12, color: "#888", marginTop: 4 }}>{label}</div>
    </div>
  );
}

const btnPrimary: React.CSSProperties = {
  background: "#7c3aed",
  color: "#fff",
  border: "none",
  padding: "12px 24px",
  borderRadius: 8,
  fontSize: 15,
  fontWeight: 600,
  cursor: "pointer",
};

const btnSmall: React.CSSProperties = {
  background: "none",
  border: "1px solid #333",
  color: "#ccc",
  padding: "6px 14px",
  borderRadius: 6,
  fontSize: 13,
  cursor: "pointer",
};
