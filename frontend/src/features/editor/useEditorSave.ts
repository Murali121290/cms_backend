import { useMutation, useQueryClient } from "@tanstack/react-query";
import { saveFileXhtml } from "@/api/technicalReview";
import { getApiErrorMessage } from "@/api/client";
import { useState } from "react";
import { invalidateManuscript } from "./invalidateManuscript";

export function useEditorSave(fileId: number | null, stage?: string | null) {
  const queryClient = useQueryClient();
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: async (htmlContent: string) => {
      if (!fileId) throw new Error("No file ID");
      // Phase timings so the user-reported "Save stuck at N seconds"
      // can be attributed to serialization size vs network round-trip
      // vs. backend. Mirrors the backend ``save.profile`` log keys.
      // Grep key in console: ``[save.profile.client]``.
      const _t0 = performance.now();
      const payloadBytes = new Blob([htmlContent]).size;
      console.info("[save.profile.client] begin", {
        fileId,
        payload_bytes: payloadBytes,
      });
      const _tReq = performance.now();
      try {
        const result = await saveFileXhtml(fileId, htmlContent, { stage });
        const totalMs = Math.round(performance.now() - _t0);
        const requestMs = Math.round(performance.now() - _tReq);
        console.info("[save.profile.client] ok", {
          fileId,
          payload_bytes: payloadBytes,
          request_ms: requestMs,
          total_ms: totalMs,
        });
        return result;
      } catch (err) {
        const totalMs = Math.round(performance.now() - _t0);
        console.info("[save.profile.client] error", {
          fileId,
          payload_bytes: payloadBytes,
          total_ms: totalMs,
          error: (err as any)?.message || String(err),
        });
        throw err;
      }
    },
    onSuccess: async () => {
      setStatusMessage("Document saved and converted to DOCX");
      setErrorMessage(null);
      // Refresh the manuscript on every page (Structuring keeps it under another key)
      await invalidateManuscript(queryClient, fileId);
    },
    onError: (error: any) => {
      setErrorMessage(getApiErrorMessage(error, "Failed to save document"));
      setStatusMessage(null);
    },
  });

  return {
    save: mutation.mutateAsync,
    isPending: mutation.isPending,
    statusMessage,
    errorMessage,
    clearMessages: () => {
      setStatusMessage(null);
      setErrorMessage(null);
    },
  };
}
