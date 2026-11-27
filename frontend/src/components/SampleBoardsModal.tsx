import { useEffect } from "react";
import { X, ArrowRight, Layers, Cpu } from "lucide-react";
import type { SampleBoard } from "../types";

interface SampleBoardsModalProps {
  isOpen: boolean;
  onClose: () => void;
  samples: SampleBoard[];
  onSelectSample: (sampleName: string) => void;
}

export function SampleBoardsModal({
  isOpen,
  onClose,
  samples,
  onSelectSample,
}: SampleBoardsModalProps) {
  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-labelledby="sample-boards-modal-title"
    >
      <div
        className="w-full max-w-3xl bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-xl shadow-2xl overflow-hidden flex flex-col max-h-[85vh]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-6 py-4 border-b border-[var(--bg-hover)] flex items-center justify-between">
          <div>
            <h2
              id="sample-boards-modal-title"
              className="text-[18px] font-semibold text-[var(--text-primary)]"
            >
              Sample Board Library
            </h2>
            <p className="text-[14px] text-[var(--text-secondary)] mt-0.5">
              Select a reference KiCad design to inspect, route, and validate.
            </p>
          </div>
          <button
            onClick={onClose}
            className="p-2 rounded-[10px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)]/60 transition-colors"
            aria-label="Close sample board library"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Body */}
        <div className="p-6 overflow-y-auto">
          {samples.length === 0 ? (
            <div className="py-12 text-center text-[14px] text-[var(--text-secondary)]">
              Loading sample boards...
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {samples.map((s) => (
                <button
                  key={s.name}
                  onClick={() => {
                    onClose();
                    onSelectSample(s.name);
                  }}
                  className="text-left bg-[var(--bg-app)] hover:bg-[#162032] border border-[var(--bg-hover)] hover:border-[var(--accent-primary)]/60 rounded-[10px] p-4 flex flex-col justify-between transition-all group"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2 mb-2.5">
                      <div className="w-8 h-8 rounded-lg bg-[var(--bg-panel)] border border-[var(--bg-hover)] flex items-center justify-center text-[var(--accent-secondary)]">
                        <Cpu className="w-4 h-4" />
                      </div>
                      <span className="text-[11px] font-mono-tech uppercase tracking-wider text-[var(--text-secondary)] bg-[var(--bg-panel)] px-2 py-0.5 rounded-md border border-[var(--bg-hover)]">
                        KiCad PCB
                      </span>
                    </div>

                    <div className="text-[15px] font-semibold text-[var(--text-primary)] truncate">
                      {s.title || s.name}
                    </div>
                    <p className="text-[14px] text-[var(--text-secondary)] mt-1 line-clamp-2 leading-relaxed">
                      {s.description ||
                        "Reference KiCad layout for testing connectivity analysis, routing, and DRC."}
                    </p>
                  </div>

                  <div className="mt-4 pt-3 border-t border-[var(--bg-hover)] flex items-center justify-between text-[13px]">
                    <span className="text-[var(--text-secondary)] inline-flex items-center gap-1.5 font-mono-tech">
                      <Layers className="w-3.5 h-3.5 text-[var(--accent-secondary)]" />
                      {s.components > 0
                        ? `${s.components} parts · ${s.nets} nets`
                        : "Ready to inspect"}
                    </span>
                    <span className="text-[var(--accent-primary)] font-medium inline-flex items-center gap-1 group-hover:translate-x-0.5 transition-transform">
                      Load <ArrowRight className="w-3.5 h-3.5" />
                    </span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
