import React, { useState } from "react";
import { Check, HelpCircle, X } from "lucide-react";

export type WorkflowStepId = 1 | 2 | 3 | 4 | 5;

export interface WorkflowStepperProps {
  currentStep: WorkflowStepId;
  completedSteps: WorkflowStepId[];
  onSelectStep: (step: WorkflowStepId) => void;
  canNavigateTo: (step: WorkflowStepId) => boolean;
}

const STEPS: Array<{ id: WorkflowStepId; code: string; label: string }> = [
  { id: 1, code: "01", label: "Upload PCB" },
  { id: 2, code: "02", label: "Analyze Board" },
  { id: 3, code: "03", label: "Configure Constraints" },
  { id: 4, code: "04", label: "Optimize & Route" },
  { id: 5, code: "05", label: "Validate & Export" },
];

export const WorkflowStepper: React.FC<WorkflowStepperProps> = ({
  currentStep,
  completedSteps,
  onSelectStep,
  canNavigateTo,
}) => {
  return (
    <div className="bg-[var(--bg-app)] border-b border-[var(--bg-hover)] px-6 py-2.5 overflow-x-auto">
      <div className="flex items-center gap-2 min-w-max">
        {STEPS.map((step, idx) => {
          const isCompleted = completedSteps.includes(step.id);
          const isCurrent = currentStep === step.id;
          const allowed = canNavigateTo(step.id);

          return (
            <React.Fragment key={step.id}>
              <button
                onClick={() => allowed && onSelectStep(step.id)}
                disabled={!allowed}
                className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-[13px] font-medium transition-colors border ${
                  isCurrent
                    ? "bg-[var(--bg-panel)] border-[var(--accent-primary)]/60 text-[var(--text-primary)]"
                    : isCompleted
                    ? "bg-[var(--bg-panel)]/60 border-[var(--bg-hover)] text-[var(--accent-secondary)] hover:border-[var(--accent-secondary)]/50"
                    : allowed
                    ? "bg-[var(--bg-panel)]/40 border-[var(--bg-hover)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                    : "bg-transparent border-transparent text-[var(--text-secondary)]/40 cursor-not-allowed"
                }`}
              >
                <span
                  className={`w-5 h-5 rounded-md flex items-center justify-center text-[11px] font-mono-tech ${
                    isCurrent
                      ? "bg-[var(--accent-primary)] text-[var(--bg-app)] font-semibold"
                      : isCompleted
                      ? "bg-[var(--accent-secondary)]/15 text-[var(--accent-secondary)]"
                      : "bg-[#172233] text-[var(--text-secondary)]"
                  }`}
                >
                  {isCompleted && !isCurrent ? <Check className="w-3 h-3" /> : step.code}
                </span>
                <span>{step.label}</span>
              </button>
              {idx < STEPS.length - 1 && (
                <span className="text-[var(--bg-hover)] text-[12px]">/</span>
              )}
            </React.Fragment>
          );
        })}
      </div>
    </div>
  );
};

const GLOSSARY: Record<string, string> = {
  Nets: "Named electrical connections linking two or more component pads that must be wired together.",
  "Unconnected connections":
    "Electrical connections (ratsnest airwires) that still need copper routing.",
  Tracks: "Copper traces etched on a PCB layer to carry electrical signals between pads.",
  Vias: "Plated vertical holes that connect copper tracks between different PCB layers.",
  DRC: "Design Rule Check — automated verification for clearance, shorts, and unconnected nets.",
  "Routing layers":
    "Copper layers (such as F.Cu front and B.Cu back) available for placing signal tracks.",
  HPWL: "Half-Perimeter Wire Length — an estimate of total wire length based on component bounding boxes.",
};

export const TermTooltip: React.FC<{ term: keyof typeof GLOSSARY | string }> = ({ term }) => {
  const [open, setOpen] = useState(false);
  const text = GLOSSARY[term] || "";
  if (!text) return null;

  return (
    <span
      className="relative inline-flex items-center ml-1 align-middle"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={`Explain ${term}`}
        className="text-[var(--text-secondary)] hover:text-[var(--accent-secondary)] transition-colors"
      >
        <HelpCircle className="w-3.5 h-3.5" />
      </button>
      {open && (
        <span className="z-50 absolute bottom-full left-1/2 -translate-x-1/2 mb-2 w-60 p-2.5 rounded-[10px] bg-[#172233] border border-[var(--bg-hover)] text-[12px] font-sans font-normal normal-case tracking-normal text-[var(--text-primary)] shadow-xl pointer-events-none">
          <span className="block font-semibold text-[var(--accent-secondary)] mb-0.5">{term}</span>
          {text}
        </span>
      )}
    </span>
  );
};

export const HelpModal: React.FC<{ open: boolean; onClose: () => void }> = ({ open, onClose }) => {
  if (!open) return null;
  return (
    <div
      className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="max-w-2xl w-full bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-xl p-6 max-h-[85vh] overflow-y-auto shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-[var(--bg-hover)] pb-4 mb-5">
          <div>
            <div className="text-[12px] font-medium uppercase tracking-wider text-[var(--accent-secondary)]">
              Workflow Guide
            </div>
            <h2 className="text-[18px] font-semibold text-[var(--text-primary)] mt-0.5">
              How PCB AI Studio Works
            </h2>
          </div>
          <button
            onClick={onClose}
            className="p-2 rounded-[10px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[#172233] transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="space-y-5 text-[14px] text-[var(--text-secondary)]">
          <div className="grid grid-cols-1 sm:grid-cols-5 gap-2.5">
            {STEPS.map((s) => (
              <div key={s.id} className="bg-[var(--bg-app)] border border-[var(--bg-hover)] rounded-[10px] p-3">
                <div className="font-mono-tech text-[11px] text-[var(--accent-primary)]">{s.code}</div>
                <div className="text-[13px] font-medium text-[var(--text-primary)] mt-1">{s.label}</div>
              </div>
            ))}
          </div>

          <div className="bg-[var(--bg-app)] border border-[var(--bg-hover)] rounded-[10px] p-4">
            <div className="text-[12px] font-semibold uppercase tracking-wider text-[var(--accent-secondary)] mb-2">
              Supported KiCad Files
            </div>
            <ul className="space-y-1.5 text-[13px]">
              <li>
                <span className="font-mono-tech text-[var(--text-primary)]">.kicad_pcb</span> —{" "}
                <span className="text-[var(--accent-primary)] font-medium">Required.</span> Contains board outline,
                footprints, pads, nets, tracks, and vias.
              </li>
              <li>
                <span className="font-mono-tech text-[var(--text-primary)]">.kicad_pro</span> —{" "}
                <span className="text-[var(--accent-secondary)] font-medium">Recommended.</span> KiCad project metadata
                (kept locally for your reference).
              </li>
              <li>
                <span className="font-mono-tech text-[var(--text-primary)]">.kicad_dru</span> —{" "}
                <span className="text-[var(--text-secondary)] font-medium">Optional.</span> Custom KiCad design rules.
              </li>
            </ul>
          </div>

          <div>
            <div className="text-[12px] font-semibold uppercase tracking-wider text-[var(--accent-secondary)] mb-2.5">
              Engineering Glossary
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              {Object.entries(GLOSSARY).map(([term, desc]) => (
                <div key={term} className="bg-[var(--bg-app)] border border-[var(--bg-hover)] rounded-[10px] p-3">
                  <div className="text-[13px] font-semibold text-[var(--text-primary)]">{term}</div>
                  <div className="text-[12px] text-[var(--text-secondary)] mt-1 leading-relaxed">{desc}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
