import { useState, useEffect, useRef } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type {
  BoardMetadata,
  BoardAnalysis,
  BoardIssuesReport,
  AutoFixProposal,
  JobStatus,
  Solution,
  GeometryData,
  SampleBoard,
} from "./types";
import * as api from "./services/api";
import { PCBViewer } from "./components/PCBViewer";
import { PCBWorkspace } from "./components/PCBWorkspace";
import { ThemeToggle } from "./context/ThemeContext";
import { SampleBoardsModal } from "./components/SampleBoardsModal";
import { ProjectsView } from "./components/ProjectsView";
import {
  WorkflowStepper,
  TermTooltip,
  HelpModal,
  type WorkflowStepId,
} from "./components/WorkflowUI";
import {
  Cpu,
  Upload,
  Play,
  FileDown,
  SplitSquareVertical,
  Send,
  FolderOpen,
  Bot,
  HelpCircle,
  Plus,
  ArrowRight,
  ShieldCheck,
  ShieldAlert,
  Layers,
  Clock,
} from "lucide-react";

type NavView = "home" | "projects" | "workspace" | "comparison" | "solutions" | "agent";

export default function App() {
  const [activeView, setActiveView] = useState<NavView>("home");
  const [currentStep, setCurrentStep] = useState<WorkflowStepId>(1);
  const [completedSteps, setCompletedSteps] = useState<WorkflowStepId[]>([]);
  const [helpOpen, setHelpOpen] = useState<boolean>(false);
  const [sampleModalOpen, setSampleModalOpen] = useState<boolean>(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const docInputRef = useRef<HTMLInputElement | null>(null);
  const [pendingDocs, setPendingDocs] = useState<File[]>([]);
  const [docUploadProgress, setDocUploadProgress] = useState<string | null>(null);

  const [boards, setBoards] = useState<BoardMetadata[]>([]);
  const [selectedBoardId, setSelectedBoardId] = useState<string | null>(null);
  const [uploadedInfo, setUploadedInfo] = useState<{
    filename: string;
    sizeBytes: number;
    hasPro: boolean;
    hasDru: boolean;
  } | null>(null);
  const [isDraggingFile, setIsDraggingFile] = useState<boolean>(false);

  const [analysis, setAnalysis] = useState<BoardAnalysis | null>(null);
  const [geometry, setGeometry] = useState<GeometryData | null>(null);
  const [solutionGeometry, setSolutionGeometry] = useState<GeometryData | null>(null);
  const [solutions, setSolutions] = useState<Solution[]>([]);
  const [activeSolutionId, setActiveSolutionId] = useState<string | null>(null);
  const [boardIssues, setBoardIssues] = useState<BoardIssuesReport | null>(null);
  const [isAutoFixing, setIsAutoFixing] = useState<boolean>(false);
  const [autoFixPreview, setAutoFixPreview] = useState<{
    solutionId?: string;
    proposed_modifications: AutoFixProposal[];
  } | null>(null);
  const [samples, setSamples] = useState<SampleBoard[]>([]);

  // Real backend routing parameters (RouteRequest)
  const [routeStrategy, setRouteStrategy] = useState<string>("multi_seed");
  const [maxPasses, setMaxPasses] = useState<number>(20);
  const [threads, setThreads] = useState<number>(1);

  // Routing job state
  const [jobStatus, setJobStatus] = useState<JobStatus | null>(null);
  const [jobLogs, setJobLogs] = useState<string[]>([]);
  const [isRouting, setIsRouting] = useState<boolean>(false);

  // Analysis state
  const [isAnalyzing, setIsAnalyzing] = useState<boolean>(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [analysisElapsedSeconds, setAnalysisElapsedSeconds] = useState<number>(0);
  const [isOpeningBoard, setIsOpeningBoard] = useState<boolean>(false);
  const [isUploadingPcb, setIsUploadingPcb] = useState<boolean>(false);
  const [openingError, setOpeningError] = useState<string | null>(null);

  // Cooper AI chat state
  const [chatMessages, setChatMessages] = useState<
    Array<{
      sender: "user" | "cooper";
      text: string;
      phase?: string;
      pending_approval?: { action_id: string; tool_name: string; arguments: Record<string, unknown> } | null;
      approvalHandled?: boolean;
    }>
  >([
    {
      sender: "cooper",
      text: "NEXUS online. I can inspect board geometry, analyze net connectivity, run KiCad DRC checks, and orchestrate automated routing.",
      phase: "READY",
    },
  ]);
  const [cooperConversationId, setCooperConversationId] = useState<string | null>(null);
  const [chatInput, setChatInput] = useState<string>("");
  const [isChatLoading, setIsChatLoading] = useState<boolean>(false);

  const [statusMessage, setStatusMessage] = useState<{
    text: string;
    type: "success" | "error" | "info";
  } | null>(null);

  const pollIntervalRef = useRef<any>(null);
  const streamCleanupRef = useRef<(() => void) | null>(null);
  const showLegacyStepFlow = false as boolean;

  useEffect(() => {
    loadInitialData();
    return () => {
      if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
      if (streamCleanupRef.current) streamCleanupRef.current();
    };
  }, []);

  useEffect(() => {
    if (!statusMessage || isRouting) return;
    const timeoutMs = statusMessage.type === "error" ? 6000 : 2500;
    const t = setTimeout(() => setStatusMessage(null), timeoutMs);
    return () => clearTimeout(t);
  }, [statusMessage, isRouting]);

  const loadInitialData = async () => {
    try {
      const [fetchedBoards, fetchedSamples] = await Promise.all([
        api.fetchBoards(),
        api.fetchSamples(),
      ]);
      setBoards(fetchedBoards);
      setSamples(fetchedSamples);
    } catch (e: any) {
      console.error(e);
    }
  };

  const markStepDone = (step: WorkflowStepId) => {
    setCompletedSteps((prev) => (prev.includes(step) ? prev : [...prev, step]));
  };

  const selectBoard = async (boardId: string, goToStep: WorkflowStepId = 2) => {
    console.log("[PCB-OPEN-TRACE] 5. selectBoard started", { boardId, goToStep });
    setSelectedBoardId(boardId);
    setJobStatus(null);
    setJobLogs([]);
    setIsOpeningBoard(true);
    setOpeningError(null);
    setActiveView("workspace");
    try {
      setAnalysis(null);
      setAnalysisError(null);
      console.log("[PCB-OPEN-TRACE] 6. Geometry requested", { boardId });
      const geo = await api.fetchBoardGeometry(boardId);
      console.log("[PCB-OPEN-TRACE] 7. Geometry received", {
        boardId,
        footprints: geo?.footprints?.length ?? 0,
        tracks: geo?.tracks?.length ?? 0,
        vias: geo?.vias?.length ?? 0,
        layers: geo?.layers?.length ?? 0,
      });
      setGeometry(geo);
      setCurrentStep(goToStep);
      setIsOpeningBoard(false);
      console.log("[PCB-OPEN-TRACE] 8. State updated (geometry set, isOpeningBoard=false)");

      // Engineering work is intentionally backgrounded. The editor is usable as
      // soon as lightweight geometry is available.
      void (async () => {
        try {
          const ana = await api.analyzeBoard(boardId);
          setAnalysis(ana);
          setAnalysisError(null);
        } catch (e: any) {
          setAnalysisError(e?.message || "Background analysis failed");
        }
      })();
      void (async () => {
        try {
          const sols = await api.fetchSolutions(boardId);
          setSolutions(sols);
          setActiveSolutionId(sols[0]?.id || null);
          if (sols.length > 0) {
            const solGeo = await api.fetchBoardGeometry(boardId, sols[0].id);
            setSolutionGeometry(solGeo);
          }
        } catch (e) {
          console.warn("Background solution refresh failed", e);
        }
      })();
    } catch (e: any) {
      console.error("[PCB-OPEN-TRACE] ERROR in selectBoard", e);
      setIsOpeningBoard(false);
      setOpeningError(e?.message || "Failed to load PCB geometry");
      setStatusMessage({ text: `Failed to load board: ${e.message}`, type: "error" });
    }
  };

  const processFiles = async (files: FileList | null) => {
    console.log("[PCB-OPEN-TRACE] 1. File selected", files ? Array.from(files).map((f) => `${f.name} (${f.size}B)`) : null);
    if (!files || files.length === 0) return;
    if (isUploadingPcb || isOpeningBoard) return;

    if (files.length > 1) {
      setStatusMessage({
        text: "Please upload one .kicad_pcb file at a time.",
        type: "error",
      });
      if (fileInputRef.current) fileInputRef.current.value = "";
      return;
    }

    const pcbFile = files[0];
    const lowerPcbName = pcbFile.name.toLowerCase();
    if (!lowerPcbName.endsWith(".kicad_pcb") && !lowerPcbName.endsWith(".zip")) {
      setStatusMessage({
        text: "Please upload a .kicad_pcb file or a KiCad project .zip archive.",
        type: "error",
      });
      if (fileInputRef.current) fileInputRef.current.value = "";
      return;
    }

    if (pcbFile.size > 100 * 1024 * 1024) {
      setStatusMessage({
        text: "File size exceeds the 100 MB limit.",
        type: "error",
      });
      if (fileInputRef.current) fileInputRef.current.value = "";
      return;
    }

    setIsUploadingPcb(true);
    try {
      setStatusMessage({ text: `Uploading ${pcbFile.name}...`, type: "info" });
      console.log("[PCB-OPEN-TRACE] 2. Upload started", { pcb: pcbFile.name });
      const res = await api.uploadBoard(pcbFile);
      console.log("[PCB-OPEN-TRACE] 3. Upload response (board)", res);
      const boardId = res.board.id;
      const uploadedBoard = res.board;
      console.log("[PCB-OPEN-TRACE] 4. Board ID received", { boardId, hasUploadedBoard: Boolean(uploadedBoard) });
      setUploadedInfo({
        filename: pcbFile.name,
        sizeBytes: pcbFile.size,
        hasPro: false,
        hasDru: false,
      });
      if (pendingDocs.length > 0) {
        setDocUploadProgress(`Uploading ${pendingDocs.length} attached document(s)...`);
        for (const doc of pendingDocs) {
          await api.uploadDocument(boardId, doc);
        }
        setPendingDocs([]);
        setDocUploadProgress(null);
      }
      await loadInitialData();
      if (uploadedBoard) {
        setBoards((prev) => (prev.some((b) => b.id === boardId) ? prev : [uploadedBoard!, ...prev]));
      }
      setSelectedBoardId(boardId);
      setAnalysis(null);
      setGeometry(null);
      setSolutionGeometry(null);
      setSolutions([]);
      setIsAnalyzing(false);
      setAnalysisError(null);
      setAnalysisElapsedSeconds(0);
      setCompletedSteps([]);
      setCurrentStep(1);
      setStatusMessage({ text: `Opening ${pcbFile.name}...`, type: "info" });
      await selectBoard(boardId, 2);
      setStatusMessage({ text: `Opened ${pcbFile.name}`, type: "success" });
    } catch (err: any) {
      setStatusMessage({ text: err.message, type: "error" });
    } finally {
      setIsUploadingPcb(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleLoadSample = async (sampleName: string) => {
    try {
      setStatusMessage({ text: `Loading sample board ${sampleName}...`, type: "info" });
      const res = await api.loadSample(sampleName);
      setUploadedInfo({
        filename: res.board.filename,
        sizeBytes: res.board.size_bytes,
        hasPro: false,
        hasDru: false,
      });
      await loadInitialData();
      await selectBoard(res.board.id, 2);
      setStatusMessage({ text: `Loaded ${res.board.filename}`, type: "success" });
    } catch (err: any) {
      setStatusMessage({ text: err.message, type: "error" });
    } finally {
      setIsUploadingPcb(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  useEffect(() => {
    if (!isAnalyzing) return;
    const timer = window.setInterval(() => {
      setAnalysisElapsedSeconds((prev) => prev + 1);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [isAnalyzing]);

  const handleRunAnalysis = async () => {
    if (!selectedBoardId || isAnalyzing) return;
    try {
      setIsAnalyzing(true);
      setAnalysisError(null);
      setAnalysisElapsedSeconds(0);
      markStepDone(1);
      setCurrentStep(2);
      setActiveView("workspace");
      setStatusMessage({ text: "Analyzing board geometry and connectivity...", type: "info" });
      const boardId = selectedBoardId;
      const geo = await api.fetchBoardGeometry(boardId);
      if (boardId !== selectedBoardId) return;
      setGeometry(geo);
      setStatusMessage({ text: "Geometry ready. Detailed validation is running...", type: "info" });
      const [ana, sols, boardList, issuesRes] = await Promise.all([
        api.analyzeBoard(boardId),
        api.fetchSolutions(boardId),
        api.fetchBoards(),
        api.fetchBoardIssues(boardId).catch(() => null),
      ]);
      if (boardId !== selectedBoardId) return;
      setBoards(boardList);
      setAnalysis(ana);
      setSolutions(sols);
      if (issuesRes) setBoardIssues(issuesRes);
      markStepDone(2);
      setStatusMessage({ text: "Board analysis complete.", type: "success" });
    } catch (err: any) {
      const msg = err?.message || "Board analysis failed.";
      setAnalysisError(msg);
      setStatusMessage({ text: `Analysis failed: ${msg}`, type: "error" });
    } finally {
      setIsAnalyzing(false);
    }
  };

  const handleStartRouting = async () => {
    if (!selectedBoardId || isRouting) return;
    try {
      if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
      if (streamCleanupRef.current) {
        streamCleanupRef.current();
        streamCleanupRef.current = null;
      }

      setIsRouting(true);
      markStepDone(3);
      setCurrentStep(4);
      setActiveView("workspace");
      setJobStatus({
        id: "",
        board_id: selectedBoardId,
        status: "ROUTING",
        progress_percentage: 0,
        phase: "ROUTING",
        phase_message: "Initializing copper autorouting engine...",
        created_at: Date.now() / 1000,
        updated_at: Date.now() / 1000,
        logs: [],
        metrics: {},
      });
      setJobLogs([]);
      setStatusMessage({ text: "Routing started (0%)...", type: "info" });

      const finalizeRoutingPayload = async (payload: {
        safety_status?: string;
        status?: string;
        no_safe_revision_reason?: string | null;
        message?: string;
        solution_id?: string | null;
        failed_attempts?: Array<{ net_name: string; from_ref: string; from_pad: string; to_ref: string; to_pad: string; reason: string }>;
        revisions?: Array<{ strategy_name: string; completion_percentage: number; via_count: number; wire_length_mm: number; is_winner: boolean }>;
        solution?: any;
      }) => {
        setIsRouting(false);
        if (payload.safety_status === "NO_SAFE_REVISION_AVAILABLE" || payload.status === "no_safe_revision_available") {
          const rejectMsg = payload.no_safe_revision_reason || payload.message || "NO_SAFE_REVISION_AVAILABLE";
          setStatusMessage({ text: `Routing rejected (unsafe revisions): ${rejectMsg}`, type: "error" });
          setChatMessages((prev) => [
            ...prev,
            {
              sender: "cooper",
              text: `### ⚠️ No Safe Revision Available\n${rejectMsg}\n\nNo invalid or shorted copper revision was exported.`,
              phase: "REJECTED",
            },
          ]);
          return;
        }

        markStepDone(4);
        const solId = payload.solution_id || undefined;
        const [sols, solGeo, issuesRes] = await Promise.all([
          api.fetchSolutions(selectedBoardId),
          solId ? api.fetchBoardGeometry(selectedBoardId, solId) : Promise.resolve(null),
          api.fetchBoardIssues(selectedBoardId, solId).catch(() => null),
        ]);
        setSolutions(sols);
        setActiveSolutionId(sols[0]?.id || null);
        if (issuesRes) setBoardIssues(issuesRes);
        if (solGeo) {
          setSolutionGeometry(solGeo);
        } else if (sols.length > 0) {
          const fallbackGeo = await api.fetchBoardGeometry(selectedBoardId, sols[0].id);
          if (fallbackGeo) setSolutionGeometry(fallbackGeo);
        }
        markStepDone(5);
        setCurrentStep(5);
        setStatusMessage({ text: payload.message || "Routing completed!", type: "success" });

        const recs: string[] = sols[0]?.recommendations || payload.solution?.recommendations || [];
        const fails = sols[0]?.failed_attempts || payload.failed_attempts || [];
        const revs = payload.revisions || [];
        const revText = revs.length > 1
          ? "\n\n**Multi-Seed Revision Tournament:**\n" +
            revs.map((rv) => `• \`${rv.strategy_name}\`${rv.is_winner ? " ★ **Winner**" : ""}: ${rv.completion_percentage}% complete, ${rv.via_count} vias, ${rv.wire_length_mm} mm`).join("\n")
          : "";
        const recText = recs.length > 0
          ? "\n\n**Suggestions & Recommendations:**\n" + recs.map((r: string) => `• ${r}`).join("\n")
          : "";
        const failText = fails.length > 0
          ? "\n\n**Unrouted Connections & Reasons:**\n" +
            fails.map((f) => `• \`${f.net_name}\` (${f.from_ref}.${f.from_pad} → ${f.to_ref}.${f.to_pad}): ${f.reason}`).join("\n")
          : "";
        const assistantSummary = `### ⚡ Routing Assessment (${sols[0]?.id || solId || "Rev 1"})\n${payload.message || "Routing complete."}${revText}${failText}${recText}`;
        setChatMessages((prev) => [
          ...prev,
          { sender: "cooper", text: assistantSummary, phase: "COMPLETED" },
        ]);
      };

      const res = await api.routeBoard(selectedBoardId, {
        strategy: routeStrategy,
        max_passes: maxPasses,
        threads,
        async_mode: true,
      });
      const jId = res.job?.id;
      setJobStatus(res.job);
      setJobLogs(res.job?.logs || []);

      if (res.safety_status === "NO_SAFE_REVISION_AVAILABLE" || res.status === "no_safe_revision_available") {
        await finalizeRoutingPayload(res);
        return;
      }

      if (res.job?.status === "COMPLETED" || res.job?.status === "FAILED" || !jId) {
        if (res.job?.status === "FAILED") {
          setIsRouting(false);
          setStatusMessage({ text: "Routing job failed.", type: "error" });
        } else {
          await finalizeRoutingPayload({ ...res, solution_id: res.job?.solution_id });
        }
        return;
      }

      // Stream 100% genuine backend progress (0 -> 100%) directly from SSE events
      const unsub = api.subscribeJobProgress(jId, {
        onProgress: (updatedJob) => {
          const pct = Math.max(0, Math.min(99, updatedJob.progress_percentage ?? 0));
          const msg = updatedJob.phase_message || "Routing copper traces...";
          setJobStatus({ ...updatedJob, progress_percentage: pct });
          setJobLogs(updatedJob.logs || []);
          setStatusMessage({
            text: `Routing (${pct}%) — ${msg}`,
            type: "info",
          });
        },
        onComplete: (doneJob, result) => {
          setJobLogs(doneJob.logs || []);
          if (doneJob.status === "FAILED" || doneJob.status === "CANCELLED") {
            setJobStatus(doneJob);
            setIsRouting(false);
            setStatusMessage({
              text: `Routing failed: ${doneJob.error_message || "Unknown error"}`,
              type: "error",
            });
          } else {
            setJobStatus({ ...doneJob, progress_percentage: 100 });
            const payload = result || {
              status: "completed",
              solution_id: doneJob.solution_id,
              message: doneJob.phase_message || "Routing finished.",
            };
            void finalizeRoutingPayload(payload);
          }
        },
        onError: (errMsg) => {
          setIsRouting(false);
          setStatusMessage({ text: `Routing stream error: ${errMsg}`, type: "error" });
        },
      });

      streamCleanupRef.current = unsub;
    } catch (err: any) {
      setIsRouting(false);
      setStatusMessage({ text: `Failed to start routing: ${err.message}`, type: "error" });
    }
  };

  const handleSendMessage = async (customText?: string) => {
    const text = customText || chatInput;
    if (!text.trim() || isChatLoading) return;
    const userMsg = text.trim();
    setChatInput("");
    setChatMessages((prev) => [...prev, { sender: "user", text: userMsg }]);
    setIsChatLoading(true);
    try {
      const res = await api.sendAgentMessage(selectedBoardId, userMsg, {
        conversation_id: cooperConversationId || undefined,
        solution_id: activeSolutionId || solutions[0]?.id || undefined,
      });
      if (res.conversation_id) setCooperConversationId(res.conversation_id);
      setChatMessages((prev) => [
        ...prev,
        {
          sender: "cooper",
          text: res.message,
          phase: res.phase,
          pending_approval: res.pending_approval ?? null,
        },
      ]);
      if (res.tool_calls?.some((t) => t.tool_name === "start_routing")) {
        handleStartRouting();
      }
    } catch (err: any) {
      setChatMessages((prev) => [
        ...prev,
        { sender: "cooper", text: `Error: ${err.message}`, phase: "ERROR" },
      ]);
    } finally {
      setIsChatLoading(false);
    }
  };

  const handlePreviewAutoFix = async (solutionId?: string) => {
    if (!selectedBoardId || isAutoFixing) return;
    try {
      setStatusMessage({ text: "Analyzing proposed automated repairs (preview)...", type: "info" });
      const prevRes = await api.previewBoardAutoFix(selectedBoardId, solutionId);
      setAutoFixPreview({
        solutionId,
        proposed_modifications: prevRes.proposed_modifications || [],
      });
      setStatusMessage({
        text: `Preview ready (${(prevRes.proposed_modifications || []).length} proposed modification(s)). Approve to apply.`,
        type: "info",
      });
    } catch (err: any) {
      setStatusMessage({ text: `Auto-Fix preview failed: ${err?.message || "Unknown error"}`, type: "error" });
    }
  };

  const handleAutoFix = async (solutionId?: string) => {
    if (!selectedBoardId || isAutoFixing) return;
    try {
      setIsAutoFixing(true);
      setAutoFixPreview(null);
      setStatusMessage({ text: "Applying approved Auto-Fix repairs and validating DRC...", type: "info" });
      const fixRes = await api.applyBoardAutoFix(selectedBoardId, solutionId);
      const [sols, solGeo, issuesRes] = await Promise.all([
        api.fetchSolutions(selectedBoardId),
        fixRes.solution_id ? api.fetchBoardGeometry(selectedBoardId, fixRes.solution_id) : Promise.resolve(null),
        api.fetchBoardIssues(selectedBoardId, fixRes.solution_id).catch(() => null),
      ]);
      setSolutions(sols);
      if (solGeo) setSolutionGeometry(solGeo);
      if (issuesRes) setBoardIssues(issuesRes);

      const actionLines = (fixRes.actions_taken || []).map((a) => `• ${a}`).join("\n");
      const manualItems = (fixRes.remaining_issues || []).filter((i) => !i.can_auto_fix);
      const manualLines = manualItems.length > 0
        ? "\n\n**Remaining Manual Fixes Required:**\n" +
          manualItems.slice(0, 6).map((m) => `• **${m.title}**: ${m.manual_steps?.[0] || m.description}`).join("\n")
        : "\n\n✅ **0 remaining manual blockers.** Click **Export** to download the updated `.kicad_pcb`.";

      setChatMessages((prev) => [
        ...prev,
        {
          sender: "cooper",
          text: `### 🔧 Auto-Fix Completed (${fixRes.solution_id})\n${actionLines || "Verified board."}${manualLines}`,
          phase: "COMPLETED",
        },
      ]);
      setStatusMessage({ text: "Auto-Fix complete. Updated .kicad_pcb revision ready to export!", type: "success" });
    } catch (err: any) {
      setStatusMessage({ text: `Auto-Fix failed: ${err?.message || "Unknown error"}`, type: "error" });
    } finally {
      setIsAutoFixing(false);
    }
  };

  const handleApprovalDecision = async (msgIdx: number, actionId: string, approve: boolean) => {
    if (!selectedBoardId || isChatLoading) return;
    setIsChatLoading(true);
    setChatMessages((prev) =>
      prev.map((m, i) => (i === msgIdx ? { ...m, approvalHandled: true } : m))
    );
    try {
      const res = await api.sendAgentMessage(selectedBoardId, "", {
        conversation_id: cooperConversationId || undefined,
        approve_action_id: approve ? actionId : undefined,
        reject_action_id: !approve ? actionId : undefined,
      });
      setChatMessages((prev) => [
        ...prev,
        { sender: "cooper", text: res.message, phase: res.status?.toUpperCase() || "COMPLETED" },
      ]);
      if (approve && res.status?.toUpperCase() !== "ERROR") {
        const [sols, an] = await Promise.all([
          api.fetchSolutions(selectedBoardId),
          api.analyzeBoard(selectedBoardId),
        ]);
        setSolutions(sols);
        setAnalysis(an);
        if (sols.length > 0) {
          const solGeo = await api.fetchBoardGeometry(selectedBoardId, sols[0].id);
          setSolutionGeometry(solGeo);
        }
      }
    } catch (err: any) {
      setChatMessages((prev) => [
        ...prev,
        { sender: "cooper", text: `Error: ${err.message}`, phase: "ERROR" },
      ]);
    } finally {
      setIsChatLoading(false);
    }
  };

  const canNavigateToStep = (step: WorkflowStepId) => {
    if (step === 1) return true;
    if (!selectedBoardId) return false;
    if (step === 2) return true;
    if (step === 3 || step === 4) return Boolean(analysis);
    if (step === 5) return solutions.length > 0;
    return false;
  };

  const activeBoard = boards.find((b) => b.id === selectedBoardId) || null;
  useEffect(() => {
    if (activeView === "workspace") {
      console.log("[PCB-OPEN-TRACE] 9. Workspace render state", {
        activeView,
        selectedBoardId,
        hasActiveBoard: Boolean(activeBoard),
        hasGeometry: Boolean(geometry),
        isOpeningBoard,
        openingError,
        boardsCount: boards.length,
      });
    }
  }, [activeView, selectedBoardId, activeBoard, geometry, isOpeningBoard, openingError, boards.length]);
  const latestSolution = solutions[0] || null;
  const validationPassed =
    latestSolution !== null &&
    latestSolution.metrics.drc_violation_count === 0 &&
    latestSolution.metrics.unconnected_count === 0;

  const isWorkspaceActive = activeView === "workspace" && Boolean(activeBoard && geometry);

  return (
    <div className="min-h-screen flex flex-col bg-[var(--bg-app)] text-[var(--text-primary)]">
      {/* TOP NAVIGATION BAR (hidden in redesigned full-viewport PCB Workspace) */}
      {!isWorkspaceActive && (
      <header className="h-14 shrink-0 bg-[var(--bg-app)]/90 backdrop-blur-md border-b border-[var(--bg-hover)] px-6 flex items-center justify-between gap-4 sticky top-0 z-30">
        <div className="flex items-center gap-6">
          <button
            onClick={() => setActiveView("home")}
            className="flex items-center gap-2.5 text-left group"
          >
            <div className="w-7 h-7 rounded-lg bg-[var(--bg-panel)] border border-[var(--bg-hover)] group-hover:border-[var(--accent-primary)]/60 flex items-center justify-center transition-colors">
              <Cpu className="w-4 h-4 text-[var(--accent-primary)]" />
            </div>
            <span className="text-[14px] font-semibold tracking-tight text-[var(--text-primary)]">
              PCB AI
            </span>
          </button>

          <nav className="hidden md:flex items-center gap-1">
            {[
              { id: "home", label: "Home" },
              { id: "projects", label: "Projects" },
              { id: "workspace", label: "Workspace" },
              { id: "comparison", label: "Compare" },
              { id: "solutions", label: "Results" },
              { id: "agent", label: "AI Assistant" },
            ].map((item) => (
              <button
                key={item.id}
                onClick={() => setActiveView(item.id as NavView)}
                className={`px-3 py-1.5 rounded-lg text-[14px] font-medium transition-colors ${
                  activeView === item.id
                    ? "text-[var(--text-primary)] bg-[var(--bg-panel)]"
                    : "text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-panel)]/50"
                }`}
              >
                {item.label}
              </button>
            ))}
          </nav>
        </div>

        <div className="flex items-center gap-2.5">
          <button
            onClick={() => {
              setCurrentStep(1);
              setActiveView("home");
            }}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--bg-panel)] hover:bg-[var(--bg-hover)] border border-[var(--bg-hover)] text-[13px] font-medium text-[var(--text-primary)] transition-colors"
          >
            <Plus className="w-3.5 h-3.5 text-[var(--accent-primary)]" />
            New Project
          </button>
          <ThemeToggle />
          <button
            onClick={() => setHelpOpen(true)}
            className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-transparent hover:bg-[var(--bg-panel)] text-[13px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors"
            aria-label="Help"
          >
            <HelpCircle className="w-4 h-4" />
            <span className="hidden sm:inline">Help</span>
          </button>
        </div>
      </header>
      )}

      {/* PERSISTENT GUIDED WORKFLOW STEPPER */}
      {showLegacyStepFlow && !isWorkspaceActive && (selectedBoardId || activeView === "workspace") && (
        <WorkflowStepper
          currentStep={currentStep}
          completedSteps={completedSteps}
          onSelectStep={(step) => {
            setCurrentStep(step);
            setActiveView("workspace");
          }}
          canNavigateTo={canNavigateToStep}
        />
      )}

      {/* FLOATING AUTO-DISMISSING TOAST (only shown briefly outside active workspace routing bar) */}
      {statusMessage && (!isWorkspaceActive || !isRouting) && (
        <div
          className={`fixed bottom-4 right-4 z-50 max-w-sm rounded-lg px-3.5 py-2 text-[12px] font-medium shadow-lg border flex items-center gap-3 transition-opacity ${
            statusMessage.type === "error"
              ? "bg-[#1F1215] border-[#EF4444]/60 text-[#FCA5A5]"
              : statusMessage.type === "success"
              ? "bg-[#0F1F18] border-[#10B981]/50 text-[#6EE7B7]"
              : "bg-[#0F172A] border-slate-700 text-slate-200"
          }`}
        >
          <span className="truncate">{statusMessage.text}</span>
          <button
            type="button"
            onClick={() => setStatusMessage(null)}
            aria-label="Close notification"
            className="text-slate-400 hover:text-white text-[11px] shrink-0"
          >
            ✕
          </button>
        </div>
      )}

      {/* MAIN CONTENT */}
      <main className="flex-1 flex flex-col min-h-0">
        {isWorkspaceActive && isOpeningBoard && (
          <div className="absolute right-4 top-16 z-40 rounded-md border border-[var(--bg-hover)] bg-[var(--bg-panel)] px-3 py-1.5 text-[11px] text-[var(--text-secondary)] shadow-lg">
            Opening board geometry…
          </div>
        )}
        {/* 1. HOME / ONBOARDING DASHBOARD */}
        {activeView === "home" && (
          <div className="flex-1 w-full max-w-6xl mx-auto px-6 py-10 lg:py-12 space-y-12">
            {/* Hero Section */}
            <div className="text-center max-w-2xl mx-auto space-y-3">
              <h1 className="text-[32px] sm:text-[38px] lg:text-[40px] font-semibold tracking-tight text-[var(--text-primary)] leading-tight">
                Engineering beyond routing.
              </h1>
              <p className="text-[15px] sm:text-[16px] text-[var(--text-secondary)] leading-relaxed">
                Analyze, document-validate, route, and verify your PCB designs in one intelligent workspace.
              </p>
            </div>

            {/* Two Adjacent Upload Sections: PCB Design (Required) + Engineering Documents (Optional) */}
            <div className="max-w-4xl mx-auto grid grid-cols-1 md:grid-cols-2 gap-6">
              {/* Left: PCB Design (Required) */}
              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  setIsDraggingFile(true);
                }}
                onDragLeave={() => setIsDraggingFile(false)}
                onDrop={async (e) => {
                  e.preventDefault();
                  setIsDraggingFile(false);
                  await processFiles(e.dataTransfer.files);
                }}
                className={`bg-[var(--bg-panel)] border rounded-xl p-6 transition-all flex flex-col justify-between ${
                  isDraggingFile ? "border-[var(--accent-primary)] bg-[var(--bg-hover)]" : "border-[var(--bg-hover)]"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between mb-3">
                    <span className="text-[12px] font-semibold uppercase tracking-wider text-[var(--accent-primary)]">
                      1. PCB Design · Required
                    </span>
                    <Upload className="w-4 h-4 text-[var(--accent-primary)]" />
                  </div>
                  <h2 className="text-[17px] font-semibold text-[var(--text-primary)]">
                    Upload a KiCad PCB or Project ZIP
                  </h2>
                  <p className="text-[13px] text-[var(--text-secondary)] mt-1 mb-5">
                    Select or drop a <code className="font-mono-tech text-[var(--text-primary)]">.kicad_pcb</code> file or complete KiCad project <code className="font-mono-tech text-[var(--text-primary)]">.zip</code> archive.
                  </p>
                </div>

                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".kicad_pcb,.zip"
                  onChange={(e) => processFiles(e.target.files)}
                  className="hidden"
                />

                <div className="flex flex-wrap items-center gap-3">
                  <button
                    type="button"
                    disabled={isUploadingPcb || isOpeningBoard}
                    onClick={() => fileInputRef.current?.click()}
                    className="px-4 py-2.5 rounded-[10px] bg-[var(--accent-primary)] hover:bg-[#2ec48d] disabled:opacity-50 disabled:cursor-not-allowed text-[var(--bg-app)] font-semibold text-[13px] inline-flex items-center gap-2 transition-colors cursor-pointer"
                  >
                    <Upload className="w-4 h-4" />
                    {isUploadingPcb ? "Uploading..." : "Upload PCB"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setSampleModalOpen(true)}
                    className="px-4 py-2.5 rounded-[10px] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)] border border-[var(--bg-hover)] text-[var(--text-primary)] font-medium text-[13px] inline-flex items-center gap-2 transition-colors cursor-pointer"
                  >
                    Try Sample Board
                  </button>
                </div>
              </div>

              {/* Right: Engineering Documents (Optional) */}
              <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-xl p-6 flex flex-col justify-between">
                <div>
                  <div className="flex items-center justify-between mb-3">
                    <span className="text-[12px] font-semibold uppercase tracking-wider text-[var(--accent-secondary)]">
                      2. Engineering Documents · Optional
                    </span>
                    <Layers className="w-4 h-4 text-[var(--accent-secondary)]" />
                  </div>
                  <h2 className="text-[17px] font-semibold text-[var(--text-primary)]">
                    Attach Datasheets &amp; Guides
                  </h2>
                  <p className="text-[13px] text-[var(--text-secondary)] mt-1 mb-4">
                    Optional <code className="font-mono-tech text-[var(--text-primary)]">.pdf</code> or{" "}
                    <code className="font-mono-tech text-[var(--text-primary)]">.txt</code> datasheets, app notes, and design rules. You can also add documents later in the Workspace.
                  </p>
                  {pendingDocs.length > 0 && (
                    <div className="mb-3 text-[12px] text-[var(--accent-primary)]">
                      {pendingDocs.length} document(s) staged: {pendingDocs.map((d) => d.name).join(", ")}
                    </div>
                  )}
                  {docUploadProgress && (
                    <div className="mb-3 text-[12px] text-[var(--accent-secondary)]">{docUploadProgress}</div>
                  )}
                </div>

                <input
                  ref={docInputRef}
                  type="file"
                  multiple
                  accept=".pdf,.txt,.md,.csv,.json"
                  onChange={(e) => {
                    if (e.target.files) setPendingDocs(Array.from(e.target.files));
                  }}
                  className="hidden"
                />

                <div className="flex items-center gap-3">
                  <button
                    type="button"
                    onClick={() => docInputRef.current?.click()}
                    className="px-4 py-2.5 rounded-[10px] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)] border border-[var(--bg-hover)] text-[var(--text-primary)] font-medium text-[13px] inline-flex items-center gap-2 transition-colors cursor-pointer"
                  >
                    <Plus className="w-4 h-4 text-[var(--accent-secondary)]" />
                    Select Documents (Optional)
                  </button>
                </div>
              </div>
            </div>

            {/* Recent Projects Section */}
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">
                  Recent Projects
                </h2>
                {boards.length > 0 && (
                  <button
                    onClick={() => setActiveView("projects")}
                    className="text-[14px] font-medium text-[var(--accent-secondary)] hover:text-[#7dd3fc] inline-flex items-center gap-1 transition-colors"
                  >
                    View all ({boards.length})
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>

              {boards.length === 0 ? (
                <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-xl p-8 text-center">
                  <FolderOpen className="w-6 h-6 text-[var(--text-secondary)] mx-auto mb-2.5" />
                  <p className="text-[15px] font-medium text-[var(--text-primary)]">
                    No recent projects yet
                  </p>
                  <p className="text-[14px] text-[var(--text-secondary)] mt-1">
                    Upload a KiCad board above or{" "}
                    <button
                      type="button"
                      onClick={() => setSampleModalOpen(true)}
                      className="text-[var(--accent-secondary)] hover:underline font-medium"
                    >
                      try a sample board
                    </button>{" "}
                    to get started.
                  </p>
                </div>
              ) : (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                  {boards.slice(0, 6).map((b) => (
                    <button
                      key={b.id}
                      onClick={() => selectBoard(b.id)}
                      className="text-left bg-[var(--bg-panel)] hover:bg-[var(--bg-hover)] border border-[var(--bg-hover)] hover:border-[var(--accent-primary)]/60 rounded-[10px] p-4 transition-all group flex flex-col justify-between"
                    >
                      <div>
                        <div className="flex items-center justify-between gap-2 mb-2">
                          <span className="text-[15px] font-semibold text-[var(--text-primary)] truncate">
                            {b.filename}
                          </span>
                          <ArrowRight className="w-4 h-4 text-[var(--text-secondary)] group-hover:text-[var(--accent-primary)] group-hover:translate-x-0.5 transition-all shrink-0" />
                        </div>
                        <div className="flex items-center gap-3 text-[13px] text-[var(--text-secondary)] font-mono-tech">
                          <span className="inline-flex items-center gap-1">
                            <Layers className="w-3.5 h-3.5 text-[var(--accent-secondary)]" />
                            {b.layers.length}L
                          </span>
                          <span>
                            {b.dimensions.width_mm.toFixed(0)} × {b.dimensions.height_mm.toFixed(0)} mm
                          </span>
                          <span>
                            {b.component_count}P · {b.net_count}N
                          </span>
                        </div>
                      </div>
                      <div className="mt-3 pt-3 border-t border-[var(--bg-hover)] flex items-center gap-1.5 text-[12px] text-[var(--text-secondary)]">
                        <Clock className="w-3.5 h-3.5" />
                        <span>
                          Uploaded {new Date(b.uploaded_at * 1000).toLocaleDateString()}
                        </span>
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {/* 2. MY PROJECTS */}
        {activeView === "projects" && (
          <ProjectsView
            boards={boards}
            selectedBoardId={selectedBoardId}
            onSelectBoard={(id) => selectBoard(id, 2)}
            onNewProject={() => {
              setCurrentStep(1);
              setActiveView("home");
            }}
            onDeleteBoard={async (id) => {
              await api.deleteBoard(id);
              setBoards((prev) => prev.filter((b) => b.id !== id));
              if (selectedBoardId === id) {
                setSelectedBoardId(null);
                setAnalysis(null);
                setGeometry(null);
                setSolutionGeometry(null);
                setSolutions([]);
                setCooperConversationId(null);
              }
            }}
          />
        )}

        {/* 3. PCB WORKSPACE (REDESIGNED LIGHT-THEME CAD WORKSPACE) */}
        {activeView === "workspace" && activeBoard && geometry && (
          <PCBWorkspace
            boards={boards}
            activeBoard={activeBoard}
            analysis={analysis}
            geometry={geometry}
            solutionGeometry={solutionGeometry}
            solutions={solutions}
            boardIssues={boardIssues}
            isAutoFixing={isAutoFixing}
            onAutoFix={handleAutoFix}
            autoFixPreview={autoFixPreview}
            onPreviewAutoFix={handlePreviewAutoFix}
            onCancelAutoFixPreview={() => setAutoFixPreview(null)}
            jobStatus={jobStatus}
            jobLogs={jobLogs}
            isRouting={isRouting}
            routeStrategy={routeStrategy}
            maxPasses={maxPasses}
            threads={threads}
            onChangeRouteStrategy={setRouteStrategy}
            onChangeMaxPasses={setMaxPasses}
            onChangeThreads={setThreads}
            onSelectBoard={(id) => selectBoard(id, 2)}
            onStartRouting={handleStartRouting}
            onStartTutorial={() => setHelpOpen(true)}
            onOpenCooper={() => setActiveView("agent")}
            onNavigateHome={() => setActiveView("home")}
            chatMessages={chatMessages}
            chatInput={chatInput}
            isChatLoading={isChatLoading}
            onChatInputChange={setChatInput}
            onSendChatMessage={handleSendMessage}
            onApprovalDecision={handleApprovalDecision}
            onSelectSolution={async (solId: string) => {
              setActiveSolutionId(solId);
              try {
                if (selectedBoardId) {
                  const geo = await api.fetchBoardGeometry(selectedBoardId, solId);
                  if (geo) setSolutionGeometry(geo);
                }
              } catch (e) {
                console.error("Failed to load solution geometry", e);
              }
            }}
          />
        )}

        {activeView === "workspace" && (!activeBoard || !geometry) && (
          <div className="flex-1 min-h-0 flex items-center justify-center p-6">
            <div className="w-full max-w-md rounded-xl border border-[var(--bg-hover)] bg-[var(--bg-panel)] p-7 text-center">
              {openingError ? (
                <>
                  <div className="text-[15px] font-semibold text-[#EF4444]">Unable to open PCB</div>
                  <p className="mt-2 text-[13px] text-[var(--text-secondary)]">{openingError}</p>
                  <button
                    onClick={() => selectedBoardId && selectBoard(selectedBoardId, 2)}
                    className="mt-5 rounded-lg bg-[var(--accent-primary)] px-4 py-2 text-[13px] font-semibold text-[var(--bg-app)]"
                  >
                    Retry
                  </button>
                </>
              ) : !activeBoard && !isOpeningBoard ? (
                <>
                  <div className="text-[15px] font-semibold text-[var(--text-primary)]">No PCB Project Selected</div>
                  <p className="mt-2 text-[13px] text-[var(--text-secondary)]">
                    Select an existing project or upload a new `.kicad_pcb` board to open the workspace.
                  </p>
                  <div className="mt-5 flex items-center justify-center gap-3">
                    <button
                      onClick={() => setActiveView("projects")}
                      className="rounded-lg bg-[var(--accent-primary)] px-4 py-2 text-[13px] font-semibold text-[var(--bg-app)]"
                    >
                      Browse Projects
                    </button>
                    <button
                      onClick={() => setActiveView("home")}
                      className="rounded-lg border border-[var(--bg-hover)] px-4 py-2 text-[13px] font-medium text-[var(--text-primary)]"
                    >
                      Upload PCB
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <div className="mx-auto mb-4 h-8 w-8 animate-spin rounded-full border-2 border-[var(--bg-hover)] border-t-[var(--accent-primary)]" />
                  <div className="text-[15px] font-semibold text-[var(--text-primary)]">Opening PCB Editor</div>
                  <p className="mt-2 text-[13px] text-[var(--text-secondary)]">
                    Loading lightweight board geometry…
                  </p>
                </>
              )}
            </div>
          </div>
        )}

        {showLegacyStepFlow && activeView === "workspace" && (!activeBoard || !geometry) && (
          <div className="flex-1 flex flex-col min-h-0">
            {/* Legacy guided workflow retained for non-upload compatibility. */}
            {currentStep === 1 && (
              <div className="flex-1 max-w-3xl w-full mx-auto px-6 py-10 space-y-6">
                <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-xl p-6 sm:p-8 space-y-5">
                  <div className="text-[12px] font-medium uppercase tracking-wider text-[var(--accent-secondary)]">
                    Step 01 · Upload &amp; File Validation
                  </div>
                  {uploadedInfo ? (() => {
                    const uInfo = uploadedInfo;
                    if (!uInfo) return null;
                    return (
                    <>
                      <h2 className="text-[20px] font-semibold text-[var(--text-primary)]">
                        PCB File Ready for Analysis
                      </h2>
                      <div className="bg-[var(--bg-app)] border border-[var(--bg-hover)] rounded-[10px] p-4 space-y-2.5 text-[13px] font-mono-tech">
                        <div className="flex justify-between">
                          <span className="text-[var(--text-secondary)]">Filename</span>
                          <span className="text-[var(--text-primary)]">{uInfo.filename}</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-[var(--text-secondary)]">File Size</span>
                          <span className="text-[var(--text-primary)]">
                            {(uInfo.sizeBytes / 1024).toFixed(1)} KB
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-[var(--text-secondary)]">Validation Status</span>
                          <span className="text-[#22C55E]">VALID .kicad_pcb</span>
                        </div>
                      </div>

                      {(!uInfo.hasPro || !uInfo.hasDru) && (
                        <div className="bg-[var(--bg-app)] border border-[var(--bg-hover)] rounded-[10px] p-3.5 text-[13px] text-[var(--text-secondary)]">
                          <span className="text-[var(--accent-secondary)] font-medium">Optional files note:</span>{" "}
                          {!uInfo.hasPro && ".kicad_pro "}
                          {!uInfo.hasDru && ".kicad_dru "}
                          not attached. You can still proceed—PCB AI will extract all geometry,
                          nets, and pads directly from <code className="font-mono-tech text-[var(--text-primary)]">.kicad_pcb</code>.
                        </div>
                      )}

                      <button
                        onClick={handleRunAnalysis}
                        disabled={isAnalyzing}
                        className="px-5 py-2.5 rounded-[10px] bg-[var(--accent-primary)] hover:bg-[#2ec48d] disabled:opacity-50 disabled:cursor-not-allowed text-[var(--bg-app)] text-[14px] font-semibold inline-flex items-center gap-2 transition-colors"
                      >
                        {isAnalyzing ? "Starting Analysis..." : "Continue to Analysis"}
                        <ArrowRight className="w-4 h-4" />
                      </button>
                    </>
                    );
                  })() : (
                    <div className="space-y-4">
                      <h2 className="text-[20px] font-semibold text-[var(--text-primary)]">
                        No Active PCB Project
                      </h2>
                      <p className="text-[14px] text-[var(--text-secondary)] leading-relaxed">
                        Create a new PCB project from the homepage or open an existing project to enter the engineering workspace.
                      </p>
                      <div className="flex flex-wrap items-center gap-3 pt-2">
                        <button
                          onClick={() => setActiveView("home")}
                          className="px-4 py-2.5 rounded-[10px] bg-[var(--accent-primary)] hover:bg-[#2ec48d] text-[var(--bg-app)] text-[14px] font-semibold inline-flex items-center gap-2 transition-colors"
                        >
                          <Plus className="w-4 h-4" />
                          Create Project
                        </button>
                        <button
                          onClick={() => setActiveView("projects")}
                          className="px-4 py-2.5 rounded-[10px] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)] border border-[var(--bg-hover)] text-[var(--text-primary)] text-[14px] font-medium inline-flex items-center gap-2 transition-colors"
                        >
                          <FolderOpen className="w-4 h-4 text-[var(--accent-secondary)]" />
                          Open Existing Project
                        </button>
                        <button
                          onClick={() => setSampleModalOpen(true)}
                          className="px-4 py-2.5 rounded-[10px] text-[var(--accent-secondary)] hover:text-[#7dd3fc] text-[14px] font-medium inline-flex items-center gap-1.5 transition-colors"
                        >
                          Try Sample Board
                          <ArrowRight className="w-4 h-4" />
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* STEP 02: ANALYZE BOARD (LOADING / ERROR STATE BEFORE GEOMETRY LOADS) */}
            {currentStep === 2 && (isAnalyzing || analysisError) && (
              <div className="flex-1 max-w-3xl w-full mx-auto px-6 py-10 space-y-6">
                <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-xl p-6 sm:p-8 space-y-5">
                  <div className="text-[12px] font-medium uppercase tracking-wider text-[var(--accent-secondary)]">
                    Step 02 · Analyze Board
                  </div>
                  {isAnalyzing ? (
                    <div className="space-y-4">
                      <div className="flex items-center justify-between gap-4">
                        <h2 className="text-[20px] font-semibold text-[var(--text-primary)]">
                          Analyzing Board Geometry &amp; Connectivity
                        </h2>
                        <span className="text-[13px] font-mono-tech text-[var(--accent-secondary)]">
                          Elapsed: {analysisElapsedSeconds}s
                        </span>
                      </div>
                      <div className="text-[13px] font-mono-tech text-[var(--text-secondary)]">
                        File: <span className="text-[var(--text-primary)]">{activeBoard?.filename || uploadedInfo?.filename || "PCB"}</span>
                      </div>
                      <div className="w-full h-2 rounded-full bg-[var(--bg-app)] overflow-hidden">
                        <div className="h-full w-1/3 bg-[var(--accent-primary)] rounded-full animate-pulse" />
                      </div>
                      <p className="text-[13px] text-[var(--text-secondary)]">
                        Extracting copper layers, pads, nets, and design rules from the PCB file...
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-4">
                      <h2 className="text-[20px] font-semibold text-[#EF4444]">
                        Board Analysis Failed
                      </h2>
                      <div className="bg-[var(--bg-app)] border border-[#EF4444]/40 rounded-[10px] p-4 text-[13px] font-mono-tech text-[#FCA5A5]">
                        {analysisError}
                      </div>
                      <div className="flex items-center gap-3">
                        <button
                          onClick={handleRunAnalysis}
                          className="px-5 py-2.5 rounded-[10px] bg-[var(--accent-primary)] hover:bg-[#2ec48d] text-[var(--bg-app)] text-[14px] font-semibold inline-flex items-center gap-2 transition-colors"
                        >
                          Retry Analysis
                          <ArrowRight className="w-4 h-4" />
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* STEP 02: ANALYZE BOARD */}
            {currentStep === 2 && activeBoard && geometry && analysis && (() => {
              const boardObj = activeBoard;
              const geomObj = geometry;
              const anaObj = analysis;
              if (!boardObj || !geomObj || !anaObj) return null;
              return (
              <div className="flex-1 flex flex-col lg:flex-row min-h-0">
                <div className="flex-1 p-3 min-h-[460px]">
                  <PCBViewer geometry={geomObj} title="BOARD GEOMETRY" badge="ANALYZED" badgeTone="champagne" />
                </div>
                <aside className="w-full lg:w-[380px] shrink-0 bg-[#191A17] border-t lg:border-t-0 lg:border-l border-[#34352F] p-5 flex flex-col justify-between overflow-y-auto">
                  <div className="space-y-5">
                    <div>
                      <div className="text-[11px] font-mono-tech uppercase text-[#B7A477]">
                        STEP 02 // BOARD ANALYSIS
                      </div>
                      <h2 className="text-[16px] font-semibold text-[#F1EFE7] mt-1">
                        {boardObj.filename}
                      </h2>
                    </div>

                    <div className="space-y-2.5 text-[12px] border-t border-[#34352F] pt-4">
                      <div className="flex justify-between">
                        <span className="text-[#A6A69A]">Dimensions</span>
                        <span className="font-mono-tech">
                          {anaObj.analysis.dimensions.width_mm.toFixed(1)} ×{" "}
                          {anaObj.analysis.dimensions.height_mm.toFixed(1)} mm
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-[#A6A69A]">
                          Routing Layers <TermTooltip term="Routing layers" />
                        </span>
                        <span className="font-mono-tech">
                          {anaObj.analysis.layers.copper_layer_count} (
                          {anaObj.analysis.layers.copper_layers.join(", ")})
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-[#A6A69A]">Components & Footprints</span>
                        <span className="font-mono-tech">
                          {anaObj.analysis.components.total_count}
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-[#A6A69A]">
                          Total Nets <TermTooltip term="Nets" />
                        </span>
                        <span className="font-mono-tech">{anaObj.analysis.nets.total_count}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-[#A6A69A]">
                          Unconnected Connections <TermTooltip term="Unconnected connections" />
                        </span>
                        <span className="font-mono-tech text-[#C7E66B]">
                          {anaObj.analysis.nets.total_connections_needed}
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-[#A6A69A]">
                          Existing Tracks <TermTooltip term="Tracks" /> / Vias{" "}
                          <TermTooltip term="Vias" />
                        </span>
                        <span className="font-mono-tech">
                          {anaObj.analysis.existing_routing.track_count} /{" "}
                          {anaObj.analysis.existing_routing.via_count}
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-[#A6A69A]">
                          HPWL Estimate <TermTooltip term="HPWL" />
                        </span>
                        <span className="font-mono-tech">
                          {anaObj.placement.hpwl_mm.toFixed(1)} mm
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-[#A6A69A]">
                          Initial DRC Issues <TermTooltip term="DRC" />
                        </span>
                        <span className="font-mono-tech text-[#E05252]">
                          {anaObj.drc_summary.total}
                        </span>
                      </div>
                    </div>
                  </div>

                  <button
                    onClick={() => {
                      markStepDone(2);
                      setCurrentStep(3);
                    }}
                    className="mt-6 w-full py-2.5 bg-[#C7E66B] hover:bg-[#d4ee85] text-[#111210] text-[12px] font-semibold flex items-center justify-center gap-2"
                  >
                    Review Routing Constraints
                    <ArrowRight className="w-4 h-4" />
                  </button>
                </aside>
              </div>
              );
            })()}

            {/* STEP 03: CONFIGURE CONSTRAINTS */}
            {currentStep === 3 && activeBoard && analysis && (() => {
              const anaObj = analysis;
              if (!anaObj) return null;
              return (
              <div className="flex-1 max-w-3xl w-full mx-auto p-6">
                <div className="bg-[#191A17] border border-[#34352F] p-6 space-y-6">
                  <div>
                    <div className="text-[11px] font-mono-tech uppercase text-[#B7A477]">
                      STEP 03 // ROUTING CONFIGURATION
                    </div>
                    <h2 className="text-[18px] font-semibold text-[#F1EFE7] mt-1">
                      Configure Routing Constraints
                    </h2>
                    <p className="text-[12px] text-[#A6A69A] mt-1">
                      Adjust the parameters supported by the native routing engine, or proceed with
                      recommended defaults.
                    </p>
                  </div>

                  <div className="space-y-4">
                    <div className="bg-[#111210] border border-[#34352F] p-4">
                      <label className="block text-[12px] font-medium text-[#F1EFE7] mb-1">
                        Routing Strategy
                      </label>
                      <p className="text-[11px] text-[#A6A69A] mb-2">
                        Controls how the autorouter balances speed versus trace optimization.
                      </p>
                      <select
                        value={routeStrategy}
                        onChange={(e) => setRouteStrategy(e.target.value)}
                        className="w-full bg-[#191A17] border border-[#34352F] px-3 py-2 text-[12px] font-mono-tech text-[#F1EFE7]"
                      >
                        <option value="default">default — Balanced optimization</option>
                        <option value="fast">fast — Quick initial pass</option>
                      </select>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      <div className="bg-[#111210] border border-[#34352F] p-4">
                        <label className="block text-[12px] font-medium text-[#F1EFE7] mb-1">
                          Max Optimization Passes
                        </label>
                        <p className="text-[11px] text-[#A6A69A] mb-2">
                          Maximum rip-up and reroute iterations (1–100).
                        </p>
                        <input
                          type="number"
                          min={1}
                          max={100}
                          value={maxPasses}
                          onChange={(e) => setMaxPasses(Math.max(1, Number(e.target.value)))}
                          className="w-full bg-[#191A17] border border-[#34352F] px-3 py-2 text-[12px] font-mono-tech text-[#F1EFE7]"
                        />
                      </div>

                      <div className="bg-[#111210] border border-[#34352F] p-4">
                        <label className="block text-[12px] font-medium text-[#F1EFE7] mb-1">
                          Worker Threads
                        </label>
                        <p className="text-[11px] text-[#A6A69A] mb-2">
                          CPU threads allocated to the routing engine.
                        </p>
                        <input
                          type="number"
                          min={1}
                          max={8}
                          value={threads}
                          onChange={(e) => setThreads(Math.max(1, Number(e.target.value)))}
                          className="w-full bg-[#191A17] border border-[#34352F] px-3 py-2 text-[12px] font-mono-tech text-[#F1EFE7]"
                        />
                      </div>
                    </div>

                    <div className="bg-[#111210] border border-[#34352F] p-3 text-[11px] font-mono-tech text-[#A6A69A]">
                      Active Copper Layers:{" "}
                      <span className="text-[#F1EFE7]">
                        {anaObj.analysis.layers.copper_layers.join(", ")}
                      </span>
                    </div>
                  </div>

                  <div className="flex justify-end gap-3 pt-2">
                    <button
                      onClick={() => {
                        markStepDone(3);
                        setCurrentStep(4);
                      }}
                      className="px-5 py-2.5 bg-[#C7E66B] hover:bg-[#d4ee85] text-[#111210] text-[12px] font-semibold inline-flex items-center gap-2"
                    >
                      Continue to Routing
                      <ArrowRight className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              </div>
              );
            })()}

            {/* STEP 04: OPTIMIZE & ROUTE */}
            {currentStep === 4 && activeBoard && analysis && (() => {
              const boardObj = activeBoard;
              const anaObj = analysis;
              if (!boardObj || !anaObj) return null;
              return (
              <div className="flex-1 max-w-4xl w-full mx-auto p-6 space-y-6">
                <div className="bg-[#191A17] border border-[#34352F] p-6 space-y-5">
                  <div className="flex items-center justify-between">
                    <div>
                      <div className="text-[11px] font-mono-tech uppercase text-[#B7A477]">
                        STEP 04 // OPTIMIZE & ROUTE
                      </div>
                      <h2 className="text-[18px] font-semibold text-[#F1EFE7] mt-1">
                        {isRouting ? "Routing in Progress" : "Ready to Start PCB Routing"}
                      </h2>
                    </div>
                    <button
                      onClick={handleStartRouting}
                      disabled={isRouting}
                      className={`px-5 py-2.5 text-[12px] font-semibold inline-flex items-center gap-2 ${
                        isRouting
                          ? "bg-[#22231F] text-[#C7E66B] border border-[#C7E66B]/40 cursor-wait"
                          : "bg-[#C7E66B] hover:bg-[#d4ee85] text-[#111210]"
                      }`}
                    >
                      <Play className="w-3.5 h-3.5 fill-current" />
                      {isRouting ? "Routing..." : "Start PCB Routing"}
                    </button>
                  </div>

                  {/* Pre-flight Summary */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-[12px]">
                    <div className="bg-[#111210] border border-[#34352F] p-3">
                      <div className="text-[10px] text-[#A6A69A] uppercase">Selected Board</div>
                      <div className="font-mono-tech text-[#F1EFE7] truncate mt-0.5">
                        {boardObj.filename}
                      </div>
                    </div>
                    <div className="bg-[#111210] border border-[#34352F] p-3">
                      <div className="text-[10px] text-[#A6A69A] uppercase">Configuration</div>
                      <div className="font-mono-tech text-[#F1EFE7] mt-0.5">
                        {routeStrategy} · {maxPasses}p · {threads}t
                      </div>
                    </div>
                    <div className="bg-[#111210] border border-[#34352F] p-3">
                      <div className="text-[10px] text-[#A6A69A] uppercase">Unconnected</div>
                      <div className="font-mono-tech text-[#C7E66B] mt-0.5">
                        {anaObj.analysis.nets.total_connections_needed} airwires
                      </div>
                    </div>
                    <div className="bg-[#111210] border border-[#34352F] p-3">
                      <div className="text-[10px] text-[#A6A69A] uppercase">Routing Engine</div>
                      <div className="font-mono-tech text-[#B7A477] mt-0.5">NEXUS PathFinder</div>
                    </div>
                  </div>

                  {/* Live Job Status & Logs */}
                  {jobStatus && (() => {
                    const js = jobStatus;
                    if (!js) return null;
                    return (
                    <div className="space-y-3 border-t border-[#34352F] pt-4">
                      <div className="flex items-center justify-between text-[12px] font-mono-tech">
                        <span className="text-[#A6A69A]">
                          STATUS: <span className="text-[#F1EFE7]">{js.status}</span> (
                          {js.phase})
                        </span>
                        <span className="text-[#C7E66B]">
                          {js.progress_percentage}%
                        </span>
                      </div>
                      <div className="w-full h-1.5 bg-[#111210]">
                        <div
                          className="h-full bg-[#C7E66B] transition-all duration-300"
                          style={{ width: `${js.progress_percentage}%` }}
                        />
                      </div>
                      <div className="bg-[#111210] border border-[#34352F] p-3 h-44 overflow-y-auto font-mono-tech text-[11px] text-[#A6A69A] space-y-1">
                        {jobLogs.length === 0 ? (
                          <div>Waiting for engine logs...</div>
                        ) : (
                          jobLogs.map((l, i) => (
                            <div key={i} className="text-[#F1EFE7]">
                              <span className="text-[#34352F] mr-2">[{i + 1}]</span>
                              {l}
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                    );
                  })()}
                </div>
              </div>
              );
            })()}

            {/* STEP 05: VALIDATE & EXPORT */}
            {currentStep === 5 && activeBoard && geometry && latestSolution && (() => {
              const geomObj = geometry;
              const solGeomObj = solutionGeometry;
              if (!geomObj || !solGeomObj) return null;
              return (
              <div className="flex-1 p-4 space-y-4 overflow-y-auto">
                <div className="bg-[#191A17] border border-[#34352F] p-4 flex flex-wrap items-center justify-between gap-4">
                  <div className="flex items-center gap-3">
                    {validationPassed ? (
                      <ShieldCheck className="w-6 h-6 text-[#C7E66B]" />
                    ) : (
                      <ShieldAlert className="w-6 h-6 text-[#E05252]" />
                    )}
                    <div>
                      <div className="text-[11px] font-mono-tech uppercase text-[#B7A477]">
                        STEP 05 // VALIDATION & EXPORT
                      </div>
                      <h2 className="text-[16px] font-semibold text-[#F1EFE7]">
                        {validationPassed
                          ? "Electrical Validation Passed"
                          : "Validation Completed with Issues"}
                      </h2>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      onClick={() => setActiveView("comparison")}
                      className="px-3 py-2 bg-[#22231F] border border-[#34352F] hover:border-[#B7A477] text-[12px] text-[#F1EFE7]"
                    >
                      View Comparison
                    </button>
                    <button
                      onClick={() => setActiveView("solutions")}
                      className="px-3 py-2 bg-[#22231F] border border-[#34352F] hover:border-[#B7A477] text-[12px] text-[#F1EFE7]"
                    >
                      View Detailed Validation Report
                    </button>
                    <a
                      href={api.getDownloadSolutionUrl(latestSolution.id)}
                      className="px-4 py-2 bg-[#C7E66B] hover:bg-[#d4ee85] text-[#111210] text-[12px] font-semibold inline-flex items-center gap-1.5"
                    >
                      <FileDown className="w-4 h-4" />
                      Download Routed PCB
                    </a>
                  </div>
                </div>

                {/* Metrics Distinction: Router-Reported vs Independent Validation */}
                <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-[12px]">
                  <div className="bg-[#191A17] border border-[#34352F] p-3">
                    <div className="text-[10px] text-[#A6A69A] uppercase">
                      Router-Reported Completion
                    </div>
                    <div className="font-mono-tech text-[16px] text-[#C7E66B] mt-0.5">
                      {latestSolution.metrics.completion_percentage.toFixed(1)}%
                    </div>
                  </div>
                  <div className="bg-[#191A17] border border-[#34352F] p-3">
                    <div className="text-[10px] text-[#A6A69A] uppercase">
                      Validated DRC Violations
                    </div>
                    <div
                      className={`font-mono-tech text-[16px] mt-0.5 ${
                        latestSolution.metrics.drc_violation_count === 0
                          ? "text-[#C7E66B]"
                          : "text-[#E05252]"
                      }`}
                    >
                      {latestSolution.metrics.drc_violation_count}
                    </div>
                  </div>
                  <div className="bg-[#191A17] border border-[#34352F] p-3">
                    <div className="text-[10px] text-[#A6A69A] uppercase">Routed Wirelength</div>
                    <div className="font-mono-tech text-[16px] text-[#F1EFE7] mt-0.5">
                      {latestSolution.metrics.total_wire_length_mm.toFixed(2)} mm
                    </div>
                  </div>
                  <div className="bg-[#191A17] border border-[#34352F] p-3">
                    <div className="text-[10px] text-[#A6A69A] uppercase">Vias Placed</div>
                    <div className="font-mono-tech text-[16px] text-[#F1EFE7] mt-0.5">
                      {latestSolution.metrics.via_count}
                    </div>
                  </div>
                </div>

                {/* Side-by-Side Original vs Routed */}
                {solGeomObj && (
                  <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 h-[440px]">
                    <PCBViewer geometry={geomObj} title="ORIGINAL BOARD" badge="BASELINE" compact />
                    <PCBViewer
                      geometry={solGeomObj}
                      title="ROUTED BOARD"
                      badge={validationPassed ? "VALIDATED" : "CHECK DRC"}
                      badgeTone={validationPassed ? "lime" : "danger"}
                      compact
                    />
                  </div>
                )}
              </div>
              );
            })()}
          </div>
        )}

        {/* 4. COMPARE BOARDS */}
        {activeView === "comparison" && (
          <div className="flex-1 max-w-7xl w-full mx-auto px-6 py-8 space-y-6">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-[var(--bg-hover)] pb-5">
              <div className="flex items-center gap-3">
                <div className="w-9 h-9 rounded-lg bg-[var(--bg-panel)] border border-[var(--bg-hover)] flex items-center justify-center text-[var(--accent-secondary)]">
                  <SplitSquareVertical className="w-4 h-4" />
                </div>
                <div>
                  <h1 className="text-[22px] font-semibold text-[var(--text-primary)] tracking-tight">
                    Compare Boards
                  </h1>
                  <p className="text-[14px] text-[var(--text-secondary)]">
                    Side-by-side inspection of original layout vs. routed solution.
                  </p>
                </div>
              </div>
              {activeBoard && (
                <button
                  onClick={() => setActiveView("workspace")}
                  className="px-4 py-2 rounded-[10px] bg-[var(--bg-panel)] hover:bg-[var(--bg-elevated)] border border-[var(--bg-hover)] text-[13px] font-medium text-[var(--text-primary)] inline-flex items-center gap-2 transition-colors self-start sm:self-auto"
                >
                  Open in Workspace
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              )}
            </div>

            {geometry && solutionGeometry ? (
              <div className="space-y-5">
                {solutions[0] && (
                  <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
                    <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-[10px] p-3.5">
                      <div className="text-[12px] text-[var(--text-secondary)]">Routing Completion</div>
                      <div className="text-[18px] font-semibold font-mono-tech text-[var(--accent-primary)] mt-0.5">
                        {solutions[0].metrics.completion_percentage.toFixed(1)}%
                      </div>
                    </div>
                    <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-[10px] p-3.5">
                      <div className="text-[12px] text-[var(--text-secondary)]">Trace Length</div>
                      <div className="text-[18px] font-semibold font-mono-tech text-[var(--text-primary)] mt-0.5">
                        {solutions[0].metrics.total_wire_length_mm.toFixed(2)} mm
                      </div>
                    </div>
                    <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-[10px] p-3.5">
                      <div className="text-[12px] text-[var(--text-secondary)]">Via Count</div>
                      <div className="text-[18px] font-semibold font-mono-tech text-[var(--text-primary)] mt-0.5">
                        {solutions[0].metrics.via_count}
                      </div>
                    </div>
                    <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-[10px] p-3.5">
                      <div className="text-[12px] text-[var(--text-secondary)]">DRC Findings</div>
                      <div
                        className={`text-[18px] font-semibold font-mono-tech mt-0.5 ${
                          solutions[0].metrics.drc_violation_count === 0
                            ? "text-[#22C55E]"
                            : "text-[#F59E0B]"
                        }`}
                      >
                        {solutions[0].metrics.drc_violation_count}
                      </div>
                    </div>
                    <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-[10px] p-3.5">
                      <div className="text-[12px] text-[var(--text-secondary)]">Routable Nets</div>
                      <div className="text-[18px] font-semibold font-mono-tech text-[var(--text-primary)] mt-0.5">
                        {analysis?.analysis.nets.routable_net_count ?? "—"}
                      </div>
                    </div>
                  </div>
                )}

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 h-[520px]">
                  <PCBViewer geometry={geometry} title="ORIGINAL" badge="BASELINE" compact />
                  <PCBViewer
                    geometry={solutionGeometry}
                    title="ROUTED SOLUTION"
                    badge="ROUTED"
                    badgeTone="lime"
                    compact
                  />
                </div>
              </div>
            ) : (
              <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-xl p-12 text-center space-y-4">
                <SplitSquareVertical className="w-8 h-8 text-[var(--text-secondary)] mx-auto" />
                <div>
                  <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">
                    No routed board to compare yet
                  </h2>
                  <p className="text-[14px] text-[var(--text-secondary)] mt-1 max-w-md mx-auto">
                    Complete automated routing on a board in the workspace to compare original and routed layouts side-by-side.
                  </p>
                </div>
                <button
                  onClick={() => setActiveView("workspace")}
                  className="px-4 py-2.5 rounded-[10px] bg-[var(--accent-primary)] hover:bg-[#2ec48d] text-[var(--bg-app)] text-[14px] font-semibold inline-flex items-center gap-2 transition-colors"
                >
                  Go to Workspace
                  <ArrowRight className="w-4 h-4" />
                </button>
              </div>
            )}
          </div>
        )}

        {/* 5. ROUTING RESULTS */}
        {activeView === "solutions" && (
          <div className="flex-1 max-w-7xl w-full mx-auto px-6 py-8 space-y-6">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-[var(--bg-hover)] pb-5">
              <div>
                <h1 className="text-[22px] font-semibold text-[var(--text-primary)] tracking-tight">
                  Routing Results &amp; Validation{" "}
                  <span className="text-[16px] font-normal text-[var(--text-secondary)] ml-1">
                    ({solutions.length})
                  </span>
                </h1>
                <p className="text-[14px] text-[var(--text-secondary)] mt-1">
                  Inspect routing completion, DRC findings, and export validated KiCad layouts.
                </p>
              </div>
              {solutions.length > 0 && (
                <button
                  onClick={() => setActiveView("comparison")}
                  className="px-4 py-2 rounded-[10px] bg-[var(--bg-panel)] hover:bg-[var(--bg-elevated)] border border-[var(--bg-hover)] text-[13px] font-medium text-[var(--text-primary)] inline-flex items-center gap-2 transition-colors self-start sm:self-auto"
                >
                  <SplitSquareVertical className="w-4 h-4 text-[var(--accent-secondary)]" />
                  View Comparison
                </button>
              )}
            </div>

            {solutions.length === 0 ? (
              <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-xl p-12 text-center space-y-4">
                <ShieldCheck className="w-8 h-8 text-[var(--text-secondary)] mx-auto" />
                <div>
                  <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">
                    No routing results generated yet
                  </h2>
                  <p className="text-[14px] text-[var(--text-secondary)] mt-1 max-w-md mx-auto">
                    Run automated routing in the workspace to view completion metrics, DRC validation, and exportable KiCad files.
                  </p>
                </div>
                <button
                  onClick={() => setActiveView("workspace")}
                  className="px-4 py-2.5 rounded-[10px] bg-[var(--accent-primary)] hover:bg-[#2ec48d] text-[var(--bg-app)] text-[14px] font-semibold inline-flex items-center gap-2 transition-colors"
                >
                  Go to Workspace
                  <ArrowRight className="w-4 h-4" />
                </button>
              </div>
            ) : (
              <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-xl overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-[14px]">
                    <thead className="border-b border-[var(--bg-hover)] bg-[var(--bg-app)]/60 text-[12px] font-medium text-[var(--text-secondary)]">
                      <tr>
                        <th className="px-4 py-3">Solution ID</th>
                        <th className="px-4 py-3">Engine</th>
                        <th className="px-4 py-3">Status</th>
                        <th className="px-4 py-3">Trace Length</th>
                        <th className="px-4 py-3">Vias</th>
                        <th className="px-4 py-3">Completion</th>
                        <th className="px-4 py-3">DRC Violations</th>
                        <th className="px-4 py-3 text-right">Export</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--bg-hover)] font-mono-tech text-[13px]">
                      {solutions.map((s) => {
                        const isComplete = s.metrics.completion_percentage >= 100;
                        const isCleanDrc = s.metrics.drc_violation_count === 0;
                        return (
                          <tr key={s.id} className="hover:bg-[var(--bg-elevated)]/50 transition-colors">
                            <td className="px-4 py-3 text-[var(--text-primary)]">{s.id}</td>
                            <td className="px-4 py-3 text-[var(--accent-secondary)]">{s.engine}</td>
                            <td className="px-4 py-3 font-sans">
                              {isComplete && isCleanDrc ? (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#22C55E]/15 text-[#22C55E] text-[12px] font-medium">
                                  Validated
                                </span>
                              ) : isComplete ? (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#F59E0B]/15 text-[#F59E0B] text-[12px] font-medium">
                                  DRC Warnings
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#F59E0B]/15 text-[#F59E0B] text-[12px] font-medium">
                                  Partial
                                </span>
                              )}
                            </td>
                            <td className="px-4 py-3 text-[var(--text-primary)]">
                              {s.metrics.total_wire_length_mm.toFixed(2)} mm
                            </td>
                            <td className="px-4 py-3 text-[var(--text-primary)]">{s.metrics.via_count}</td>
                            <td className="px-4 py-3 text-[var(--accent-primary)]">
                              {s.metrics.completion_percentage.toFixed(1)}%
                            </td>
                            <td
                              className={`px-4 py-3 ${
                                isCleanDrc ? "text-[#22C55E]" : "text-[#EF4444]"
                              }`}
                            >
                              {s.metrics.drc_violation_count}
                            </td>
                            <td className="px-4 py-3 text-right font-sans">
                              <a
                                href={api.getDownloadSolutionUrl(s.id)}
                                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)] border border-[var(--bg-hover)] text-[var(--text-primary)] text-[13px] font-medium transition-colors"
                              >
                                <FileDown className="w-3.5 h-3.5 text-[var(--accent-primary)]" />
                                Download .kicad_pcb
                              </a>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        )}

        {/* 6. AI ASSISTANT */}
        {activeView === "agent" && (
          <div className="flex-1 flex flex-col max-w-4xl w-full mx-auto px-6 py-6 min-h-0">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-[var(--bg-hover)] pb-4 mb-4">
              <div className="flex items-center gap-3">
                <div className="w-9 h-9 rounded-lg bg-[var(--bg-panel)] border border-[var(--bg-hover)] flex items-center justify-center text-[var(--accent-primary)]">
                  <Bot className="w-5 h-5" />
                </div>
                <div>
                  <h1 className="text-[18px] font-semibold text-[var(--text-primary)] tracking-tight">
                    NEXUS Engineering Copilot
                  </h1>
                  <p className="text-[13px] text-[var(--text-secondary)]">
                    Inspect board geometry, check net connectivity, and run DRC checks.
                  </p>
                </div>
              </div>
              {activeBoard ? (
                <div className="px-3 py-1.5 rounded-lg bg-[var(--bg-panel)] border border-[var(--bg-hover)] text-[12px] font-mono-tech text-[var(--accent-secondary)] self-start sm:self-auto">
                  Context: {activeBoard.filename}
                </div>
              ) : (
                <div className="flex items-center gap-2 self-start sm:self-auto">
                  <div className="px-3 py-1.5 rounded-lg bg-[var(--bg-panel)] border border-[var(--bg-hover)] text-[12px] text-[var(--accent-primary)]">
                    General Engineering Mode
                  </div>
                  <button
                    type="button"
                    onClick={() => setActiveView("projects")}
                    className="px-3 py-1.5 rounded-lg bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)] border border-[var(--bg-hover)] text-[12px] text-[var(--text-primary)] transition-colors cursor-pointer"
                  >
                    Select Project
                  </button>
                </div>
              )}
            </div>

            {/* Suggested Prompts */}
            <div className="flex flex-wrap items-center gap-2 mb-4">
              {(selectedBoardId
                ? [
                    "Summarize my board.",
                    "How many copper layers does this PCB have?",
                    "Which nets are incomplete?",
                    "Explain my routing results.",
                    "Which engineering documents are available?",
                  ]
                : [
                    "What can you do?",
                    "What is a PCB via?",
                    "What is DRC?",
                    "How do I upload engineering documents?",
                  ]
              ).map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  disabled={isChatLoading}
                  onClick={() => handleSendMessage(prompt)}
                  className="px-3 py-1.5 rounded-lg bg-[var(--bg-panel)] hover:bg-[var(--bg-elevated)] border border-[var(--bg-hover)] hover:border-[var(--accent-primary)]/50 text-[13px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                >
                  {prompt}
                </button>
              ))}
            </div>

            <div className="flex-1 overflow-y-auto space-y-3 pr-1 mb-4">
              {chatMessages.map((m, idx) => (
                <div
                  key={idx}
                  className={`p-4 rounded-xl border ${
                    m.sender === "user"
                      ? "bg-[var(--bg-elevated)] border-[var(--bg-hover)] ml-8 sm:ml-16"
                      : "bg-[var(--bg-panel)] border-[var(--bg-hover)] mr-8 sm:mr-16"
                  }`}
                >
                  <div className="text-[11px] font-mono-tech uppercase tracking-wider text-[var(--accent-secondary)] mb-1.5">
                    {m.sender === "user" ? "Engineer" : `NEXUS · ${m.phase || "ACTIVE"}`}
                  </div>
                  <div className="text-[14px] text-[var(--text-primary)] leading-relaxed cooper-markdown">
                    {m.sender === "cooper" ? (
                      <ReactMarkdown
                        remarkPlugins={[remarkGfm]}
                        components={{
                          h1: ({ children }) => <h1 className="text-[16px] font-semibold text-[var(--text-primary)] mt-2 mb-1">{children}</h1>,
                          h2: ({ children }) => <h2 className="text-[15px] font-semibold text-[var(--text-primary)] mt-2 mb-1">{children}</h2>,
                          h3: ({ children }) => <h3 className="text-[14px] font-semibold text-[var(--accent-primary)] mt-2 mb-1">{children}</h3>,
                          p: ({ children }) => <p className="mb-2 last:mb-0">{children}</p>,
                          ul: ({ children }) => <ul className="list-disc pl-5 mb-2 space-y-1">{children}</ul>,
                          ol: ({ children }) => <ol className="list-decimal pl-5 mb-2 space-y-1">{children}</ol>,
                          li: ({ children }) => <li className="text-[var(--text-primary)]">{children}</li>,
                          code: ({ className, children }) => {
                            const isBlock = Boolean(className);
                            return isBlock ? (
                              <pre className="bg-[var(--bg-app)] border border-[var(--bg-hover)] rounded-lg p-3 my-2 overflow-x-auto text-[12px] font-mono-tech text-[var(--accent-primary)]">
                                <code>{children}</code>
                              </pre>
                            ) : (
                              <code className="bg-[var(--bg-app)] px-1.5 py-0.5 rounded text-[12px] font-mono-tech text-[var(--accent-primary)] border border-[var(--bg-hover)]">
                                {children}
                              </code>
                            );
                          },
                          strong: ({ children }) => <strong className="font-semibold text-[var(--text-primary)]">{children}</strong>,
                          em: ({ children }) => <em className="italic text-[var(--text-secondary)]">{children}</em>,
                        }}
                      >
                        {m.text}
                      </ReactMarkdown>
                    ) : (
                      <span className="whitespace-pre-wrap">{m.text}</span>
                    )}
                  </div>
                  {m.pending_approval && !m.approvalHandled && (
                    <div className="mt-3 flex items-center gap-2">
                      <button
                        onClick={() => handleApprovalDecision(idx, m.pending_approval!.action_id, true)}
                        disabled={isChatLoading}
                        className="px-3.5 py-1.5 rounded-lg bg-[var(--accent-primary)] hover:bg-[#2ec48d] text-[var(--bg-app)] text-[12px] font-semibold disabled:opacity-40 transition-colors"
                      >
                        Approve
                      </button>
                      <button
                        onClick={() => handleApprovalDecision(idx, m.pending_approval!.action_id, false)}
                        disabled={isChatLoading}
                        className="px-3.5 py-1.5 rounded-lg bg-[#EF4444] hover:bg-[#dc2626] text-[var(--text-primary)] text-[12px] font-semibold disabled:opacity-40 transition-colors"
                      >
                        Reject
                      </button>
                    </div>
                  )}
                </div>
              ))}
              {isChatLoading && (
                <div className="p-4 rounded-xl bg-[var(--bg-panel)] border border-[var(--bg-hover)] mr-16 text-[13px] text-[var(--text-secondary)]">
                  NEXUS is analyzing...
                </div>
              )}
            </div>

            <div className="flex gap-2.5">
              <input
                type="text"
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && handleSendMessage()}
                placeholder={
                  selectedBoardId
                    ? "Ask NEXUS to analyze nets, check DRC, or optimize routing..."
                    : "Ask NEXUS a general PCB engineering question..."
                }
                className="flex-1 bg-[var(--bg-panel)] border border-[var(--bg-hover)] focus:border-[var(--accent-primary)] rounded-[10px] px-4 py-2.5 text-[14px] text-[var(--text-primary)] placeholder:text-[var(--text-secondary)] focus:outline-none transition-colors"
              />
              <button
                onClick={() => handleSendMessage()}
                disabled={isChatLoading || !chatInput.trim()}
                className="px-5 py-2.5 rounded-[10px] bg-[var(--accent-primary)] hover:bg-[#2ec48d] text-[var(--bg-app)] text-[14px] font-semibold inline-flex items-center gap-2 disabled:opacity-40 transition-colors cursor-pointer"
              >
                <Send className="w-4 h-4" />
                Send
              </button>
            </div>
          </div>
        )}
      </main>

      <HelpModal open={helpOpen} onClose={() => setHelpOpen(false)} />
      <SampleBoardsModal
        isOpen={sampleModalOpen}
        onClose={() => setSampleModalOpen(false)}
        samples={samples}
        onSelectSample={handleLoadSample}
      />
    </div>
  );
}
