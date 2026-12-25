// frontend/src/utils/journalWorkflow.js - journal entry approval workflow.
// draft -> submitted -> approved -> posted; reject sends an entry back to draft.
// The server is the authority (permissions, segregation of duties, closed
// periods); these helpers only decide which actions the UI offers.

export const JOURNAL_STATUSES = ["draft", "submitted", "approved", "posted"];

export const STATUS_LABELS = {
  draft: "Draft",
  submitted: "Submitted",
  approved: "Approved",
  posted: "Posted",
};

export const STATUS_BADGES = {
  draft: "badge-gray",
  submitted: "badge-warning",
  approved: "badge-info",
  posted: "badge-success",
};

// Entries saved before the workflow existed only carry is_posted.
export const entryStatus = (entry) =>
  entry?.status || (entry?.is_posted ? "posted" : "draft");

export const isReversalEntry = (entry) =>
  entry?.is_reversal ??
  String(entry?.reference_number || "").startsWith("REV:");

/**
 * Segregation of duties for any document (journal entry, invoice, voucher,
 * advance, budget revision): true when the current user prepared it and the
 * policy applies, so approve actions are not offered. Unless the policy is
 * known to be off (enforce_segregation_of_duties === false) it is assumed on.
 */
export const preparedByCurrentUser = (createdBy, user, segregationOff = false) =>
  !segregationOff && user?.id != null && createdBy != null && createdBy === user.id;

/**
 * Actions available on an entry for the current user.
 * can: { create, update, delete, approve, post } permission flags.
 * ownEntryBlocked: true when the user prepared the entry and segregation of
 * duties applies, so they may not approve or post it.
 */
export const entryActions = (entry, can, ownEntryBlocked = false) => {
  const status = entryStatus(entry);
  const actions = {};
  if (status === "draft") {
    actions.edit = can.update && (entry.entry_type || "manual") === "manual";
    actions.delete = can.delete;
    actions.submit = can.create;
  }
  if (status === "submitted") {
    actions.approve = can.approve && !ownEntryBlocked;
    actions.reject = can.approve;
    actions.post = can.post && entry.requires_approval === false && !ownEntryBlocked;
  }
  if (status === "approved") {
    actions.reject = can.approve;
    actions.post = can.post && !ownEntryBlocked;
  }
  if (status === "posted") {
    actions.reverse = can.post && !isReversalEntry(entry) && !entry.reversed_by;
  }
  return actions;
};
