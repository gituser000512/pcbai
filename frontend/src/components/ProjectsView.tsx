import { useState, useMemo } from "react";
import {
  Plus,
  Search,
  LayoutGrid,
  List,
  Cpu,
  Layers,
  Clock,
  ArrowRight,
  FolderOpen,
  ChevronLeft,
  ChevronRight,
  Trash2,
} from "lucide-react";
import type { BoardMetadata } from "../types";

interface ProjectsViewProps {
  boards: BoardMetadata[];
  selectedBoardId: string | null;
  onSelectBoard: (boardId: string) => void;
  onNewProject: () => void;
  onDeleteBoard: (boardId: string) => Promise<void>;
}

type SortKey = "newest" | "name" | "components" | "nets";

function formatProjectName(filename: string): string {
  return filename
    .replace(/\.kicad_pcb$/i, "")
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function ProjectsView({
  boards,
  selectedBoardId,
  onSelectBoard,
  onNewProject,
  onDeleteBoard,
}: ProjectsViewProps) {
  const [confirmDelete, setConfirmDelete] = useState<BoardMetadata | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [search, setSearch] = useState("");
  const [sortBy, setSortBy] = useState<SortKey>("newest");
  const [viewMode, setViewMode] = useState<"grid" | "list">("grid");
  const [page, setPage] = useState(1);
  const pageSize = 12;

  const filteredAndSorted = useMemo(() => {
    const q = search.trim().toLowerCase();
    const filtered = q
      ? boards.filter(
          (b) =>
            b.filename.toLowerCase().includes(q) ||
            formatProjectName(b.filename).toLowerCase().includes(q)
        )
      : boards;

    return [...filtered].sort((a, b) => {
      if (sortBy === "newest") return b.uploaded_at - a.uploaded_at;
      if (sortBy === "name") return a.filename.localeCompare(b.filename);
      if (sortBy === "components") return b.component_count - a.component_count;
      return b.net_count - a.net_count;
    });
  }, [boards, search, sortBy]);

  const totalPages = Math.max(1, Math.ceil(filteredAndSorted.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const paginated = filteredAndSorted.slice(
    (safePage - 1) * pageSize,
    safePage * pageSize
  );

  return (
    <div className="flex-1 max-w-6xl w-full mx-auto px-6 py-8 space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-[var(--bg-hover)] pb-5">
        <div>
          <h1 className="text-[24px] font-semibold text-[var(--text-primary)] tracking-tight">
            My Projects{" "}
            <span className="text-[16px] font-normal text-[var(--text-secondary)] ml-1">
              ({boards.length})
            </span>
          </h1>
          <p className="text-[14px] text-[var(--text-secondary)] mt-1">
            Manage uploaded KiCad PCB layouts, inspect board metadata, and open projects in the workspace.
          </p>
        </div>

        <button
          onClick={onNewProject}
          className="px-4 py-2.5 rounded-[10px] bg-[var(--accent-primary)] hover:bg-[#2ec48d] text-[var(--bg-app)] font-semibold text-[14px] inline-flex items-center gap-2 transition-colors self-start sm:self-auto"
        >
          <Plus className="w-4 h-4" />
          New Project
        </button>
      </div>

      {/* Controls */}
      {boards.length > 0 && (
        <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
          <div className="relative flex-1 max-w-md">
            <Search className="w-4 h-4 text-[var(--text-secondary)] absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder="Search by project name or filename..."
              className="w-full bg-[var(--bg-panel)] border border-[var(--bg-hover)] focus:border-[var(--accent-primary)] rounded-[10px] pl-10 pr-4 py-2 text-[14px] text-[var(--text-primary)] placeholder:text-[var(--text-secondary)] focus:outline-none transition-colors"
            />
          </div>

          <div className="flex items-center gap-2.5">
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as SortKey)}
              className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-[10px] px-3 py-2 text-[13px] text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)]"
            >
              <option value="newest">Sort: Newest first</option>
              <option value="name">Sort: Name (A–Z)</option>
              <option value="components">Sort: Most components</option>
              <option value="nets">Sort: Most nets</option>
            </select>

            <div className="flex items-center bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-[10px] p-1">
              <button
                onClick={() => setViewMode("grid")}
                className={`p-1.5 rounded-md transition-colors ${
                  viewMode === "grid"
                    ? "bg-[#172233] text-[var(--text-primary)]"
                    : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                }`}
                aria-label="Grid view"
              >
                <LayoutGrid className="w-4 h-4" />
              </button>
              <button
                onClick={() => setViewMode("list")}
                className={`p-1.5 rounded-md transition-colors ${
                  viewMode === "list"
                    ? "bg-[#172233] text-[var(--text-primary)]"
                    : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                }`}
                aria-label="List view"
              >
                <List className="w-4 h-4" />
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Empty State */}
      {boards.length === 0 ? (
        <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-xl p-12 text-center">
          <FolderOpen className="w-8 h-8 text-[var(--text-secondary)] mx-auto mb-3" />
          <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">
            No PCB projects yet
          </h2>
          <p className="text-[14px] text-[var(--text-secondary)] mt-1 mb-5 max-w-md mx-auto">
            Upload a KiCad board file or load a sample board to start analyzing and routing.
          </p>
          <button
            onClick={onNewProject}
            className="px-4 py-2 rounded-[10px] bg-[var(--accent-primary)] hover:bg-[#2ec48d] text-[var(--bg-app)] font-semibold text-[14px] inline-flex items-center gap-2 transition-colors"
          >
            <Plus className="w-4 h-4" />
            New Project
          </button>
        </div>
      ) : filteredAndSorted.length === 0 ? (
        <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-xl p-10 text-center text-[14px] text-[var(--text-secondary)]">
          No projects match &ldquo;{search}&rdquo;.
        </div>
      ) : viewMode === "grid" ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {paginated.map((b) => {
            const isSelected = b.id === selectedBoardId;
            return (
              <div
                key={b.id}
                className={`bg-[var(--bg-panel)] border rounded-[10px] p-5 flex flex-col justify-between transition-all ${
                  isSelected
                    ? "border-[var(--accent-primary)]/70 bg-[#172233]/60"
                    : "border-[var(--bg-hover)] hover:border-[var(--accent-primary)]/50"
                }`}
              >
                <div>
                  <div className="flex items-start justify-between gap-3 mb-3">
                    <div className="w-9 h-9 rounded-lg bg-[var(--bg-app)] border border-[var(--bg-hover)] flex items-center justify-center text-[var(--accent-secondary)] shrink-0">
                      <Cpu className="w-4 h-4" />
                    </div>
                    <div className="flex items-center gap-2">
                      {isSelected && (
                        <span className="px-2 py-0.5 rounded-md bg-[var(--accent-primary)]/15 text-[var(--accent-primary)] text-[11px] font-medium">
                          Active
                        </span>
                      )}
                      <button
                        type="button"
                        title="Delete project"
                        aria-label={`Delete project ${formatProjectName(b.filename)}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setConfirmDelete(b);
                        }}
                        className="p-1.5 rounded-lg text-[var(--text-muted)] hover:text-rose-400 hover:bg-rose-500/10 transition-colors cursor-pointer"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  </div>

                  <h3 className="text-[16px] font-semibold text-[var(--text-primary)] truncate">
                    {formatProjectName(b.filename)}
                  </h3>
                  <div className="text-[12px] font-mono-tech text-[var(--text-secondary)] truncate mt-0.5">
                    {b.filename}
                  </div>

                  <div className="mt-4 grid grid-cols-2 gap-2 text-[13px] text-[var(--text-secondary)]">
                    <div className="bg-[var(--bg-app)] border border-[var(--bg-hover)] rounded-lg px-2.5 py-1.5 font-mono-tech">
                      {b.dimensions.width_mm.toFixed(1)} × {b.dimensions.height_mm.toFixed(1)} mm
                    </div>
                    <div className="bg-[var(--bg-app)] border border-[var(--bg-hover)] rounded-lg px-2.5 py-1.5 font-mono-tech inline-flex items-center gap-1.5">
                      <Layers className="w-3.5 h-3.5 text-[var(--accent-secondary)]" />
                      {b.layers.length} layers
                    </div>
                  </div>
                </div>

                <div className="mt-4 pt-3 border-t border-[var(--bg-hover)] flex items-center justify-between">
                  <div className="text-[12px] text-[var(--text-secondary)] font-mono-tech">
                    {b.component_count}P · {b.net_count}N
                  </div>
                  <button
                    onClick={() => onSelectBoard(b.id)}
                    className="text-[13px] font-medium text-[var(--accent-primary)] hover:text-[#6ee7b7] inline-flex items-center gap-1 transition-colors"
                  >
                    Open Project
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-xl overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-[var(--bg-hover)] text-[12px] font-medium text-[var(--text-secondary)] bg-[var(--bg-app)]/50">
                  <th className="py-3 px-4">Project</th>
                  <th className="py-3 px-4">Dimensions</th>
                  <th className="py-3 px-4">Layers</th>
                  <th className="py-3 px-4">Components / Nets</th>
                  <th className="py-3 px-4">Uploaded</th>
                  <th className="py-3 px-4 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--bg-hover)] text-[14px]">
                {paginated.map((b) => (
                  <tr
                    key={b.id}
                    className="hover:bg-[#172233]/50 transition-colors"
                  >
                    <td className="py-3 px-4">
                      <div className="font-semibold text-[var(--text-primary)]">
                        {formatProjectName(b.filename)}
                      </div>
                      <div className="text-[12px] font-mono-tech text-[var(--text-secondary)]">
                        {b.filename}
                      </div>
                    </td>
                    <td className="py-3 px-4 font-mono-tech text-[13px] text-[var(--text-secondary)]">
                      {b.dimensions.width_mm.toFixed(1)} × {b.dimensions.height_mm.toFixed(1)} mm
                    </td>
                    <td className="py-3 px-4 font-mono-tech text-[13px] text-[var(--text-secondary)]">
                      {b.layers.length}L
                    </td>
                    <td className="py-3 px-4 font-mono-tech text-[13px] text-[var(--text-secondary)]">
                      {b.component_count}P · {b.net_count}N
                    </td>
                    <td className="py-3 px-4 text-[13px] text-[var(--text-secondary)]">
                      <span className="inline-flex items-center gap-1.5">
                        <Clock className="w-3.5 h-3.5" />
                        {new Date(b.uploaded_at * 1000).toLocaleDateString()}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-right">
                      <div className="inline-flex items-center gap-2">
                        <button
                          type="button"
                          title="Delete project"
                          aria-label={`Delete project ${formatProjectName(b.filename)}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            setConfirmDelete(b);
                          }}
                          className="p-1.5 rounded-lg text-[var(--text-muted)] hover:text-rose-400 hover:bg-rose-500/10 transition-colors cursor-pointer"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                        <button
                          onClick={() => onSelectBoard(b.id)}
                          className="px-3 py-1.5 rounded-lg bg-[#172233] hover:bg-[var(--bg-hover)] text-[var(--accent-primary)] text-[13px] font-medium inline-flex items-center gap-1 transition-colors"
                        >
                          Open
                          <ArrowRight className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between pt-2">
          <div className="text-[13px] text-[var(--text-secondary)]">
            Showing {(safePage - 1) * pageSize + 1}–
            {Math.min(safePage * pageSize, filteredAndSorted.length)} of{" "}
            {filteredAndSorted.length} projects
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={safePage === 1}
              className="p-2 rounded-lg bg-[var(--bg-panel)] border border-[var(--bg-hover)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] disabled:opacity-40 transition-colors"
              aria-label="Previous page"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <span className="text-[13px] font-mono-tech text-[var(--text-primary)] px-2">
              {safePage} / {totalPages}
            </span>
            <button
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              disabled={safePage === totalPages}
              className="p-2 rounded-lg bg-[var(--bg-panel)] border border-[var(--bg-hover)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] disabled:opacity-40 transition-colors"
              aria-label="Next page"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {/* Delete Project Confirmation Modal */}
      {confirmDelete && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-[var(--bg-panel)] border border-[var(--bg-hover)] rounded-xl max-w-md w-full p-6 space-y-4 shadow-2xl">
            <h2 className="text-[18px] font-semibold text-[var(--text-primary)]">Delete project?</h2>
            <p className="text-[14px] text-[var(--text-secondary)] leading-relaxed">
              Permanently delete <strong className="text-[var(--text-primary)]">{formatProjectName(confirmDelete.filename)}</strong> ({confirmDelete.filename})? All associated PCB files, documents, rules, routing revisions, and validation results will be permanently deleted.
            </p>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                type="button"
                disabled={isDeleting}
                onClick={() => setConfirmDelete(null)}
                className="px-4 py-2 rounded-[10px] bg-[#172233] hover:bg-[var(--bg-hover)] border border-[var(--bg-hover)] text-[var(--text-primary)] text-[13px] font-medium transition-colors cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={isDeleting}
                onClick={async () => {
                  setIsDeleting(true);
                  try {
                    await onDeleteBoard(confirmDelete.id);
                    setConfirmDelete(null);
                  } finally {
                    setIsDeleting(false);
                  }
                }}
                className="px-4 py-2 rounded-[10px] bg-rose-600 hover:bg-rose-700 text-white text-[13px] font-semibold transition-colors disabled:opacity-50 cursor-pointer"
              >
                {isDeleting ? "Deleting..." : "Delete Project"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
