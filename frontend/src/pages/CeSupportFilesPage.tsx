import React, { useMemo, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  FolderOpen,
  Upload,
  FileText,
  FileSpreadsheet,
  FileCode,
  FolderArchive,
  Download,
  Eye,
  Trash2,
  Search,
  RefreshCw,
} from "lucide-react";

import { projectsApi, type CeSupportFile } from "@/api/projects";
import { toast } from "@/store/useToastStore";
import { Spinner } from "@/components/ui/Spinner";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { formatDateTime } from "@/utils/dateUtils";

interface CeSupportFilesPageProps {
  embedded?: boolean;
}

const PREVIEWABLE_EXTS = new Set(["pdf", "png", "jpg", "jpeg", "gif", "webp", "svg", "txt", "json", "xml", "csv"]);

function fileExt(name: string): string {
  return name.split(".").pop()?.toLowerCase() || "";
}

function FileIcon({ filename }: { filename: string }) {
  const ext = fileExt(filename);
  if (ext === "pdf") {
    return (
      <div className="w-8 h-8 rounded-lg flex items-center justify-center bg-rose-500/10 text-rose-600 shrink-0">
        <FileText size={16} />
      </div>
    );
  }
  if (["xlsx", "xls", "csv"].includes(ext)) {
    return (
      <div className="w-8 h-8 rounded-lg flex items-center justify-center bg-emerald-500/10 text-emerald-600 shrink-0">
        <FileSpreadsheet size={16} />
      </div>
    );
  }
  if (["docx", "doc"].includes(ext)) {
    return (
      <div className="w-8 h-8 rounded-lg flex items-center justify-center bg-sky-500/10 text-sky-600 shrink-0">
        <FileText size={16} />
      </div>
    );
  }
  if (ext === "zip") {
    return (
      <div className="w-8 h-8 rounded-lg flex items-center justify-center bg-amber-500/10 text-amber-600 shrink-0">
        <FolderArchive size={16} />
      </div>
    );
  }
  if (["json", "xml"].includes(ext)) {
    return (
      <div className="w-8 h-8 rounded-lg flex items-center justify-center bg-violet-500/10 text-violet-600 shrink-0">
        <FileCode size={16} />
      </div>
    );
  }
  return (
    <div className="w-8 h-8 rounded-lg flex items-center justify-center bg-slate-100 text-slate-600 shrink-0">
      <FileText size={16} />
    </div>
  );
}

export function CeSupportFilesPage({ embedded = false }: CeSupportFilesPageProps = {}) {
  const { projectId } = useParams<{ projectId: string }>();
  const parsedId = Number.parseInt(projectId ?? "", 10);
  const normalizedProjectId = Number.isInteger(parsedId) && parsedId > 0 ? parsedId : null;

  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [selectedFolderFilter, setSelectedFolderFilter] = useState<string>("__all__");
  const uploadFolder = "Style sheet template";
  const [search, setSearch] = useState("");
  const [uploading, setUploading] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const [fileToDelete, setFileToDelete] = useState<CeSupportFile | null>(null);
  const [deleting, setDeleting] = useState(false);

  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: ["ce-support-files", normalizedProjectId],
    queryFn: () => projectsApi.getCeSupportFiles(normalizedProjectId as number),
    enabled: normalizedProjectId !== null,
    staleTime: 15_000,
  });

  const files = data?.files ?? [];
  const folders = data?.folders ?? ["Style sheet template"];

  const filteredFiles = useMemo(() => {
    const q = search.trim().toLowerCase();
    return files.filter((f) => {
      if (selectedFolderFilter !== "__all__" && f.folder !== selectedFolderFilter) {
        return false;
      }
      if (q && !f.filename.toLowerCase().includes(q) && !f.relative_path.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [files, selectedFolderFilter, search]);

  const invalidateFiles = () => {
    if (normalizedProjectId !== null) {
      queryClient.invalidateQueries({ queryKey: ["ce-support-files", normalizedProjectId] });
    }
  };

  async function handleUpload(fileList: FileList | File[] | null) {
    if (!normalizedProjectId || !fileList || fileList.length === 0) return;
    const picked = Array.from(fileList);

    setUploading(true);
    try {
      const res = await projectsApi.uploadCeSupportFiles(normalizedProjectId, picked, uploadFolder);
      toast.success(`Uploaded ${res.count} file${res.count === 1 ? "" : "s"} to CE support / ${uploadFolder}`);
      invalidateFiles();
    } catch (err: any) {
      toast.error(err?.response?.data?.message || err?.response?.data?.detail || "Failed to upload file(s)");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function confirmDelete() {
    if (!normalizedProjectId || !fileToDelete) return;
    setDeleting(true);
    try {
      await projectsApi.deleteCeSupportFile(normalizedProjectId, fileToDelete.relative_path);
      toast.success(`Deleted "${fileToDelete.filename}"`);
      setFileToDelete(null);
      invalidateFiles();
    } catch (err: any) {
      toast.error(err?.response?.data?.message || err?.response?.data?.detail || "Failed to delete file");
    } finally {
      setDeleting(false);
    }
  }

  if (normalizedProjectId === null) {
    return (
      <div className="p-8 text-center text-sm text-slate-500">Invalid project ID.</div>
    );
  }

  return (
    <div className={embedded ? "max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-5" : "p-6 space-y-5"}>
      {/* Header & Folder Upload Controls */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-2xs p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <FolderOpen className="w-5 h-5 text-indigo-600" />
              <h2 className="text-base font-bold text-slate-900">CE Support Files</h2>
              <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">
                {files.length} {files.length === 1 ? "file" : "files"}
              </span>
            </div>
            <p className="text-xs text-slate-500">
              Manage project <code className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 font-mono text-[11px]">CE support</code> assets directly (style sheet templates, CE rules, memos, transmittal forms, and reference files) without adding a chapter row to workflow or planning.
            </p>
          </div>

          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 transition-colors cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>

        {/* Upload Zone */}
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setIsDragging(false);
            handleUpload(e.dataTransfer.files);
          }}
          onClick={() => !uploading && fileInputRef.current?.click()}
          className={`rounded-lg border-2 border-dashed px-4 py-4 flex items-center justify-between gap-4 cursor-pointer transition-colors ${isDragging
              ? "border-indigo-500 bg-indigo-50/70"
              : "border-slate-300 hover:border-indigo-400 hover:bg-slate-50/80"
            }`}
        >
          <input
            ref={fileInputRef}
            type="file"
            multiple
            className="hidden"
            onChange={(e) => handleUpload(e.target.files)}
          />
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-9 h-9 rounded-lg bg-indigo-50 text-indigo-600 flex items-center justify-center shrink-0">
              {uploading ? <Spinner size="sm" /> : <Upload size={18} />}
            </div>
            <div className="min-w-0">
              <p className="text-xs font-semibold text-slate-800">
                {uploading ? "Uploading files…" : "Drag & drop files here, or click to browse"}
              </p>
              <p className="text-[11px] text-slate-500 truncate">
                Saves to{" "}
                <span className="font-mono text-slate-700">
                  CE support/{uploadFolder}
                </span>
              </p>
            </div>
          </div>
          <span className="px-3 py-1.5 text-xs font-semibold rounded-lg bg-indigo-600 text-white shrink-0">
            Upload Files
          </span>
        </div>
      </div>

      {/* Filter Tabs + Files Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-2xs overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-200 bg-slate-50/60 flex flex-wrap items-center justify-between gap-3">
          {/* Folder filter pills */}
          <div className="flex flex-wrap items-center gap-1.5">

            {folders.map((folder) => {
              const count = files.filter((f) => f.folder === folder).length;
              return (
                <button
                  key={folder}
                  type="button"
                  onClick={() => setSelectedFolderFilter(folder)}
                  className={`px-2.5 py-1 rounded-md text-xs font-semibold transition-colors cursor-pointer ${selectedFolderFilter === folder
                      ? "bg-indigo-600 text-white"
                      : "bg-white border border-slate-200 text-slate-600 hover:bg-slate-100"
                    }`}
                >
                  {folder} ({count})
                </button>
              );
            })}
          </div>

          {/* Search */}
          <div className="relative w-full sm:w-64">
            <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search CE support files…"
              className="w-full pl-8 pr-3 py-1.5 text-xs bg-white border border-slate-200 rounded-lg text-slate-800 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
            />
          </div>
        </div>

        {isLoading ? (
          <div className="py-12 flex items-center justify-center gap-2 text-xs text-slate-500">
            <Spinner size="sm" /> Loading CE support files…
          </div>
        ) : filteredFiles.length === 0 ? (
          <div className="py-12 px-4 text-center space-y-2">
            <FolderOpen size={32} className="mx-auto text-slate-300" />
            <p className="text-sm font-medium text-slate-600">
              {files.length === 0
                ? "No files in CE support yet."
                : "No CE support files match your current filter."}
            </p>
            <p className="text-xs text-slate-400">
              Upload style sheet templates, reference documents, or transmittal memos above.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50/40 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <th className="px-4 py-2.5">File</th>
                  <th className="px-4 py-2.5">Folder</th>
                  <th className="px-4 py-2.5">Size</th>
                  <th className="px-4 py-2.5">Modified</th>
                  <th className="px-4 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {filteredFiles.map((file) => {
                  const canPreview = PREVIEWABLE_EXTS.has(fileExt(file.filename));
                  const downloadUrl = projectsApi.getCeSupportDownloadUrl(normalizedProjectId, file.relative_path, false);
                  const viewUrl = projectsApi.getCeSupportDownloadUrl(normalizedProjectId, file.relative_path, true);
                  return (
                    <tr key={file.relative_path} className="hover:bg-slate-50/80 transition-colors">
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2.5 min-w-0">
                          <FileIcon filename={file.filename} />
                          <div className="min-w-0">
                            <p className="font-semibold text-slate-800 truncate max-w-[360px]" title={file.filename}>
                              {file.filename}
                            </p>
                            <p className="text-[10px] font-mono text-slate-400 truncate max-w-[360px]">
                              CE support/{file.relative_path}
                            </p>
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-2.5">
                        <span className="inline-flex items-center px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[11px] font-medium">
                          {file.folder || "Root"}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-slate-600 whitespace-nowrap font-mono text-[11px]">
                        {file.size_formatted}
                      </td>
                      <td className="px-4 py-2.5 text-slate-500 whitespace-nowrap text-[11px]">
                        {formatDateTime(file.updated_at)}
                      </td>
                      <td className="px-4 py-2.5 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1">
                          {canPreview && (
                            <a
                              href={viewUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              title="View file"
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium text-slate-700 bg-slate-100 hover:bg-slate-200 transition-colors"
                            >
                              <Eye size={12} /> View
                            </a>
                          )}
                          <a
                            href={downloadUrl}
                            download={file.filename}
                            title="Download file"
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium text-indigo-700 bg-indigo-50 hover:bg-indigo-100 transition-colors"
                          >
                            <Download size={12} /> Download
                          </a>
                          <button
                            type="button"
                            onClick={() => setFileToDelete(file)}
                            title="Delete file"
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium text-rose-700 bg-rose-50 hover:bg-rose-100 transition-colors cursor-pointer"
                          >
                            <Trash2 size={12} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <ConfirmDialog
        isOpen={Boolean(fileToDelete)}
        onClose={() => !deleting && setFileToDelete(null)}
        onConfirm={confirmDelete}
        title="Delete CE Support File"
        description={`Are you sure you want to delete "${fileToDelete?.filename}" from CE support? This cannot be undone.`}
        confirmLabel="Delete"
        isLoading={deleting}
      />
    </div>
  );
}
