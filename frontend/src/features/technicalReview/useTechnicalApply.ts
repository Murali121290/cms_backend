import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { getApiErrorMessage } from "@/api/client";
import { applyTechnicalReview } from "@/api/technicalReview";
import { invalidateManuscript } from "@/features/editor/invalidateManuscript";
import type { TechnicalApplyResponse } from "@/types/api";

interface UseTechnicalApplyOptions {
  projectId: number | null;
  chapterId: number | null;
  fileId: number | null;
}

export function useTechnicalApply({
  projectId,
  chapterId,
  fileId,
}: UseTechnicalApplyOptions) {
  const queryClient = useQueryClient();
  const [result, setResult] = useState<TechnicalApplyResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const applyMutation = useMutation({
    mutationFn: ({
      replacements,
      selectedFindings,
      highlightFindings,
    }: {
      replacements: Record<string, string> | null;
      selectedFindings?: any[];
      highlightFindings?: any[];
    }) =>
      applyTechnicalReview(
        fileId as number,
        replacements,
        selectedFindings,
        highlightFindings,
      ),
  });

  async function refreshReadState() {
    if (projectId === null || chapterId === null || fileId === null) {
      return;
    }

    await Promise.all([
      queryClient.invalidateQueries({
        queryKey: ["technical-review", fileId],
      }),
      invalidateManuscript(queryClient, fileId),
      queryClient.invalidateQueries({
        queryKey: ["chapter-detail", projectId, chapterId],
      }),
      queryClient.invalidateQueries({
        queryKey: ["chapter-files", projectId, chapterId],
      }),
      queryClient.invalidateQueries({
        queryKey: ["project-detail", projectId],
      }),
      queryClient.invalidateQueries({
        queryKey: ["project-chapters", projectId],
      }),
      queryClient.invalidateQueries({
        queryKey: ["projects"],
      }),
      queryClient.invalidateQueries({
        queryKey: ["dashboard"],
      }),
      queryClient.invalidateQueries({
        queryKey: ["notifications"],
      }),
      queryClient.invalidateQueries({
        queryKey: ["activities"],
      }),
    ]);
  }

  async function apply(
    replacements: Record<string, string> | null,
    selectedFindings?: any[],
    highlightFindings?: any[],
  ) {
    setResult(null);
    setErrorMessage(null);
    setStatusMessage("Applying technical review changes...");

    try {
      const response = await applyMutation.mutateAsync({
        replacements,
        selectedFindings,
        highlightFindings,
      });

      // Invalidate old file caches first, then also invalidate new file caches
      await refreshReadState();

      // If a new file was created, also invalidate its xhtml, technical-review and onlyoffice-config caches
      const newFileId = response?.new_file_id;
      if (newFileId && newFileId !== fileId) {
        await Promise.all([
          invalidateManuscript(queryClient, newFileId),
          queryClient.invalidateQueries({ queryKey: ["technical-review", newFileId] }),
          queryClient.invalidateQueries({ queryKey: ["onlyoffice-config", newFileId] }),
        ]);
      }

      // Also invalidate old file's onlyoffice config
      await queryClient.invalidateQueries({ queryKey: ["onlyoffice-config", fileId] });

      setResult(response);
      setStatusMessage(`Technical review applied. Created ${response.new_file.filename}.`);
      return response;
    } catch (error) {
      setErrorMessage(getApiErrorMessage(error, "Failed to apply technical review."));
      setStatusMessage(null);
      throw error;
    }
  }

  function clearMessages() {
    setResult(null);
    setErrorMessage(null);
    setStatusMessage(null);
  }

  return {
    isPending: applyMutation.isPending,
    result,
    errorMessage,
    statusMessage,
    apply,
    clearMessages,
  };
}
