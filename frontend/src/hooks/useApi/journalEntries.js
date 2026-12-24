import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { apiService } from "../../services/api";
import { defaultQueryOptions } from "./core";

// ===== JOURNAL ENTRIES HOOKS =====
// Backend filters: page, per_page, start_date, end_date, entry_type, is_posted.
// Response: { entries, total, pages, current_page }.
export const useJournalEntries = (params = {}) => {
  return useQuery({
    queryKey: ["journal-entries", params],
    queryFn: () => apiService.journalEntries.getAll(params),
    select: (data) => data.data,
    keepPreviousData: true,
    ...defaultQueryOptions,
  });
};

// The single-entry response also carries currency_id, is_reversal and reversed_by.
export const useJournalEntry = (id) => {
  return useQuery({
    queryKey: ["journal-entries", "detail", id],
    queryFn: () => apiService.journalEntries.getById(id),
    select: (data) => data.data,
    enabled: !!id,
  });
};

// HTTP errors are already toasted by the api.js interceptor, so the mutations
// below only log them (no second toast).
const useJournalMutation = (mutationFn, successMessage, errorLabel) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ["journal-entries"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      toast.success(response?.data?.message || successMessage);
      return response.data;
    },
    onError: (error) => console.error(errorLabel, error),
  });
};

export const useCreateJournalEntry = () =>
  useJournalMutation(
    (data) => apiService.journalEntries.create(data),
    "Journal entry created successfully",
    "Failed to create journal entry"
  );

// Only drafts can be updated (the backend rejects posted entries).
export const useUpdateJournalEntry = () =>
  useJournalMutation(
    ({ id, data }) => apiService.journalEntries.update(id, data),
    "Journal entry updated successfully",
    "Failed to update journal entry"
  );

export const usePostJournalEntry = () =>
  useJournalMutation(
    (id) => apiService.journalEntries.post(id),
    "Journal entry posted successfully",
    "Failed to post journal entry"
  );

// Posted entries are corrected by a reversing entry: { id, reason, reversal_date? }
export const useReverseJournalEntry = () =>
  useJournalMutation(
    ({ id, reason, reversal_date }) =>
      apiService.journalEntries.reverse(id, {
        reason,
        ...(reversal_date ? { reversal_date } : {}),
      }),
    "Journal entry reversed successfully",
    "Failed to reverse journal entry"
  );

// Only drafts can be deleted.
export const useDeleteJournalEntry = () =>
  useJournalMutation(
    (id) => apiService.journalEntries.delete(id),
    "Journal entry deleted successfully",
    "Failed to delete journal entry"
  );
