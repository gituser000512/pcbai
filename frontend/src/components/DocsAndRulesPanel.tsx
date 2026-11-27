import React, { useEffect, useState } from "react";
import * as api from "../services/api";
import type { DeviceFindingItem, EngineeringDocumentItem, EngineeringRuleItem } from "../types";

interface Props {
  boardId: string;
}

export const DocsAndRulesPanel: React.FC<Props> = ({ boardId }) => {
  const [docs, setDocs] = useState<EngineeringDocumentItem[]>([]);
  const [rules, setRules] = useState<EngineeringRuleItem[]>([]);
  const [findings, setFindings] = useState<DeviceFindingItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadAll = async () => {
    setLoading(true);
    setError(null);
    try {
      const [dRes, rRes, uRes] = await Promise.all([
        api.fetchDocuments(boardId),
        api.fetchRules(boardId),
        api.fetchUPEM(boardId),
      ]);
      setDocs(dRes.documents ?? []);
      setRules(rRes.rules ?? []);
      setFindings(uRes.device_findings ?? []);
    } catch (e: any) {
      setError(e?.message || "Failed to load documents and rules");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [boardId]);

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setLoading(true);
    try {
      await api.uploadDocument(boardId, file);
      await loadAll();
    } catch (err: any) {
      setError(err?.message || "Upload failed");
    } finally {
      setLoading(false);
    }
  };

  const handleApprove = async (ruleId: string) => {
    await api.approveRule(boardId, ruleId, true);
    await loadAll();
  };

  const handleReject = async (ruleId: string) => {
    await api.rejectRule(boardId, ruleId);
    await loadAll();
  };

  return (
    <div className="flex-1 overflow-auto p-6 bg-[var(--bg-app)] text-[var(--text-primary)]">
      <div className="max-w-5xl mx-auto space-y-6">
        <div className="flex items-center justify-between bg-[var(--bg-panel)] p-4 rounded-xl border border-[var(--border-default)]">
          <div>
            <h2 className="text-base font-semibold">Engineering Documents &amp; Rules</h2>
            <p className="text-xs text-[var(--text-secondary)]">
              Optional datasheets, app notes, and design guides. Extracted rules require approval before enforcement.
            </p>
          </div>
          <label className="px-3 py-2 bg-[var(--brand-navy)] text-white text-xs font-medium rounded-lg cursor-pointer hover:bg-[#1D2939]">
            Upload Document
            <input type="file" accept=".pdf,.txt,.md,.csv,.json" className="hidden" onChange={handleUpload} />
          </label>
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-xs">{error}</div>
        )}
        {loading && <div className="text-xs text-[var(--text-secondary)]">Loading documents and rules...</div>}

        <div className="bg-[var(--bg-panel)] p-4 rounded-xl border border-[var(--border-default)]">
          <h3 className="text-sm font-semibold mb-2">Uploaded Documents ({docs.length})</h3>
          {docs.length === 0 ? (
            <p className="text-xs text-[var(--text-secondary)]">No supporting documents uploaded (Workflow A: PCB-only mode).</p>
          ) : (
            <div className="space-y-2">
              {docs.map((d) => (
                <div key={d.doc_id} className="flex items-center justify-between p-2.5 rounded-lg bg-[var(--bg-app)] border border-[var(--border-default)] text-xs">
                  <div>
                    <span className="font-medium">{d.filename}</span>
                    <span className="ml-2 px-1.5 py-0.5 rounded bg-slate-200 text-slate-700">{d.doc_type}</span>
                    <span className="ml-2 text-[var(--text-secondary)]">rev {d.revision} · {d.page_count} pages</span>
                  </div>
                  {d.ocr_needed_pages.length > 0 && (
                    <span className="text-amber-700">OCR needed: {d.ocr_needed_pages.length} page(s)</span>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="bg-[var(--bg-panel)] p-4 rounded-xl border border-[var(--border-default)]">
          <h3 className="text-sm font-semibold mb-2">Extracted Engineering Rules ({rules.length})</h3>
          {rules.length === 0 ? (
            <p className="text-xs text-[var(--text-secondary)]">No document-derived rules extracted yet.</p>
          ) : (
            <div className="space-y-2">
              {rules.map((r) => (
                <div key={r.rule_id} className="p-3 rounded-lg bg-[var(--bg-app)] border border-[var(--border-default)] text-xs flex items-start justify-between gap-4">
                  <div>
                    <div className="font-medium">
                      {r.rule_id} · {r.category} ·{" "}
                      <span className="px-1.5 py-0.5 rounded bg-slate-200">{r.approval_status}</span>{" "}
                      <span className="px-1.5 py-0.5 rounded bg-blue-100 text-blue-800">{r.enforcement_status}</span>
                    </div>
                    <div className="text-[var(--text-primary)] mt-1">{r.description}</div>
                    {r.source_document && (
                      <div className="text-[var(--text-secondary)] mt-1">
                        Source: {r.source_document} (p.{r.page_number ?? "?"}) — &ldquo;{r.supporting_evidence}&rdquo;
                      </div>
                    )}
                  </div>
                  <div className="flex gap-2 shrink-0">
                    <button
                      onClick={() => handleApprove(r.rule_id)}
                      className="px-2.5 py-1 rounded bg-emerald-600 text-white hover:bg-emerald-700"
                    >
                      Approve
                    </button>
                    <button
                      onClick={() => handleReject(r.rule_id)}
                      className="px-2.5 py-1 rounded bg-rose-600 text-white hover:bg-rose-700"
                    >
                      Reject
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="bg-[var(--bg-panel)] p-4 rounded-xl border border-[var(--border-default)]">
          <h3 className="text-sm font-semibold mb-2">Device Profile Validation ({findings.length})</h3>
          {findings.length === 0 ? (
            <p className="text-xs text-[var(--text-secondary)]">No device profiles matched on this board.</p>
          ) : (
            <div className="space-y-2">
              {findings.map((f, idx) => (
                <div key={idx} className="p-2.5 rounded-lg bg-[var(--bg-app)] border border-[var(--border-default)] text-xs">
                  <span className="font-medium">{f.rule_id}</span> ({f.manufacturer} {f.device_family} · {f.target}) —{" "}
                  <span className="font-semibold">{f.status}</span>: {f.message}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
