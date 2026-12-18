import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Upload } from "lucide-react";
import { Modal } from "@/components/ui/Modal";
import { cancelFileLock, checkinFile, getFileChecksum } from "@/api/files";
import { getApiErrorMessage } from "@/api/client";
import { toast } from "@/store/useToastStore";
import { extractChecksumCandidates, fileMatchesChecksums } from "@/utils/fileChecksum";
import { LockElapsed } from "./LockElapsed";
import { formatDuration } from "./lockLabels";

interface Props {
  open: boolean;
  onClose: () => void;
  fileId: number;
  filename: string;
  version: number;
  lockedAt?: string | null;
  stageName?: string | null;
  onDone?: () => void;
}

function getCheckinFileError(selected: File | null, expectedFilename: string, expectedExt: string): string | null {
  if (!selected) return null;
  const expectedName = (expectedFilename.split(/[/\\]/).pop() ?? expectedFilename).trim().normalize("NFC");
  const selectedName = (selected.name.split(/[/\\]/).pop() ?? selected.name).trim().normalize("NFC");
  const selectedExt = selectedName.includes(".") ? selectedName.slice(selectedName.lastIndexOf(".")).toLowerCase() : "";
  const normalizedExpectedExt = expectedExt.toLowerCase();

  if (normalizedExpectedExt && selectedExt !== normalizedExpectedExt) {
    return `Wrong file type: expected "${expectedName}" (${expectedExt}), got "${selected.name}".`;
  }
  if (expectedName && selectedName.toLowerCase() !== expectedName.toLowerCase()) {
    return `File name mismatch: expected "${expectedName}", got "${selected.name}". Please upload the exact same file name.`;
  }
  return null;
}

/** Upload the new version of a file you hold with a download lock; releases the lock and records time taken. */
export function CheckinModal({ open, onClose, fileId, filename, version, lockedAt, stageName, onDone }: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [checkingHash, setCheckingHash] = useState(false);
  const [expectedCandidates, setExpectedCandidates] = useState<Array<{ size: number | null; sha256: string }>>([]);
  const [clientNoChangesMsg, setClientNoChangesMsg] = useState<string | null>(null);
  const [serverNoChangesMsg, setServerNoChangesMsg] = useState<string | null>(null);
  const noChangesMsg = clientNoChangesMsg || serverNoChangesMsg;
  const inputRef = useRef<HTMLInputElement>(null);
  const ext = filename.includes(".") ? filename.slice(filename.lastIndexOf(".")) : "";
  const mismatchError = getCheckinFileError(file, filename, ext);

  useEffect(() => {
    if (!open || !fileId) return;
    let cancelled = false;
    getFileChecksum(fileId)
      .then((res) => {
        if (!cancelled) setExpectedCandidates(extractChecksumCandidates(res));
      })
      .catch(() => {
        if (!cancelled) setExpectedCandidates([]);
      });
    return () => {
      cancelled = true;
    };
  }, [open, fileId]);

  useEffect(() => {
    if (!open || !file || mismatchError || expectedCandidates.length === 0) {
      setCheckingHash(false);
      return;
    }
    let cancelled = false;
    setCheckingHash(true);
    fileMatchesChecksums(file, expectedCandidates)
      .then((matches) => {
        if (cancelled) return;
        if (matches) {
          setClientNoChangesMsg(
            `No changes detected: "${filename}" is identical to the current version (v${version}). Upload an edited file or release the lock without changes.`,
          );
        } else {
          setClientNoChangesMsg(null);
        }
      })
      .catch(() => {
        if (!cancelled) setClientNoChangesMsg(null);
      })
      .finally(() => {
        if (!cancelled) setCheckingHash(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, file, mismatchError, expectedCandidates, filename, version]);

  const selectFile = (next: File | null) => {
    setFile(next);
    setClientNoChangesMsg(null);
    setServerNoChangesMsg(null);
  };

  const close = () => {
    if (busy) return;
    setFile(null);
    setNote("");
    setClientNoChangesMsg(null);
    setServerNoChangesMsg(null);
    if (inputRef.current) inputRef.current.value = "";
    onClose();
  };

  const submit = async () => {
    if (!file || mismatchError || noChangesMsg || checkingHash || busy) return;
    setBusy(true);
    setServerNoChangesMsg(null);
    try {
      const res = await checkinFile(fileId, file, note.trim() || undefined);
      const took = res.session?.duration_seconds != null ? ` Time taken: ${formatDuration(res.session.duration_seconds)}.` : "";
      toast.success(`${filename} uploaded as v${res.version}. Lock released.${took}`);
      setFile(null);
      setNote("");
      onDone?.();
      onClose();
    } catch (err) {
      const detail = (err as any)?.response?.data?.detail;
      if (detail?.code === "NO_CHANGES") {
        const msg = detail.message || `No changes detected — "${filename}" is identical to v${version}.`;
        setServerNoChangesMsg(msg);
        toast.warning(msg);
      } else {
        toast.error(getApiErrorMessage(err, "Upload failed"));
      }
    } finally {
      setBusy(false);
    }
  };

  const releaseWithoutChanges = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const res = await cancelFileLock(fileId);
      const took = res.session?.duration_seconds != null ? ` Time taken: ${formatDuration(res.session.duration_seconds)}.` : "";
      toast.info(`No changes uploaded. Lock released; ${filename} remains v${version}.${took}`);
      setFile(null);
      setNote("");
      setClientNoChangesMsg(null);
      setServerNoChangesMsg(null);
      if (inputRef.current) inputRef.current.value = "";
      onDone?.();
      onClose();
    } catch (err) {
      toast.error(getApiErrorMessage(err, "Could not release lock"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      isOpen={open}
      onClose={close}
      title="Upload new version & release lock"
      size="md"
      footer={
        <div className="flex flex-wrap justify-end gap-2">
          <button onClick={close} className="px-4 py-2 text-sm font-medium border border-border rounded-lg hover:bg-surface">
            Cancel
          </button>
          {noChangesMsg && (
            <button
              type="button"
              onClick={releaseWithoutChanges}
              disabled={busy}
              className="px-4 py-2 text-sm font-medium border border-amber-400 text-amber-800 bg-amber-50 rounded-lg hover:bg-amber-100 disabled:opacity-50"
            >
              Release lock (no changes)
            </button>
          )}
          <button
            onClick={submit}
            disabled={!file || Boolean(mismatchError) || Boolean(noChangesMsg) || checkingHash || busy}
            className="px-4 py-2 text-sm font-medium text-white bg-primary rounded-lg hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {busy ? "Uploading…" : checkingHash ? "Checking…" : `Upload v${version + 1} & release`}
          </button>
        </div>
      }
    >
      <div className="rounded-lg bg-surface border border-border px-3 py-2.5 text-[12.5px] leading-6 mb-4">
        <div className="font-semibold text-text break-all">{filename}</div>
        <div>Version <b>v{version} → v{version + 1}</b></div>
        {stageName && <div>Stage: <b>{stageName}</b></div>}
        {lockedAt && (
          <div>
            Time taken so far: <b><LockElapsed since={lockedAt} /></b>
          </div>
        )}
      </div>
      <label className="block text-xs text-muted mb-1">Updated file</label>
      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        onDragOver={e => e.preventDefault()}
        onDrop={e => {
          e.preventDefault();
          const f = e.dataTransfer.files?.[0];
          if (f) selectFile(f);
        }}
        className={`w-full border-2 border-dashed rounded-lg px-4 py-5 text-center text-sm text-muted ${
          mismatchError
            ? "border-red-400 bg-red-50/40 text-red-700"
            : "border-border hover:border-primary hover:text-primary"
        }`}
      >
        <Upload className="mx-auto mb-1" size={18} />
        {file ? <span className={`font-medium break-all ${mismatchError ? "text-red-700" : "text-text"}`}>{file.name}</span> : <>Drop the edited file here or <u>browse</u></>}
        <div className="text-[11px] mt-1">
          Upload the exact file <b>{filename}</b>{ext ? ` (same name and ${ext} extension)` : ""}.
        </div>
      </button>
      {mismatchError && (
        <p role="alert" className="mt-1.5 text-xs font-medium text-red-600 break-all">
          {mismatchError}
        </p>
      )}
      {noChangesMsg && (
        <div role="alert" className="mt-2 flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          <AlertTriangle size={15} className="mt-0.5 flex-shrink-0 text-amber-600" />
          <span>{noChangesMsg}</span>
        </div>
      )}
      <input
        ref={inputRef}
        type="file"
        accept={ext || undefined}
        className="hidden"
        onChange={e => selectFile(e.target.files?.[0] ?? null)}
      />
      <label className="block text-xs text-muted mt-4 mb-1">Version note (optional)</label>
      <textarea
        value={note}
        onChange={e => setNote(e.target.value)}
        rows={2}
        placeholder="e.g. Language edit complete, 12 author queries raised"
        className="w-full border border-border rounded-lg px-3 py-2 text-sm bg-background"
      />
    </Modal>
  );
}
