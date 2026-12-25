// frontend/src/components/Projects/ProjectLifecycle.jsx - project status
// (planning / active / on hold), the closure check and close / reopen.
import { AlertTriangle, CheckCircle, Lock, Unlock } from "lucide-react";
import { useState } from "react";
import { useLanguage } from "../../contexts/LanguageContext";
import {
  useCloseProject,
  useProjectClosureCheck,
  useReopenProject,
  useSetProjectLifecycle,
} from "../../hooks/useApi/projects";
import { ReadOnlyNotice, SectionTitle, useFmtDate } from "../Grants/shared";
import { Field } from "../Treasury/shared";
import LoadingSpinner from "../UI/LoadingSpinner";

export const useLifecycleLabel = () => {
  const { t } = useLanguage();
  return (status) =>
    ({
      planning: t("pmPlanning", "Planning"),
      active: t("pmActive", "Active"),
      on_hold: t("pmOnHold", "On hold"),
      closed: t("pmClosed", "Closed"),
    }[status] || status);
};

const ProjectLifecycle = ({ project, can }) => {
  const { t } = useLanguage();
  const fmtDate = useFmtDate();
  const lifecycleLabel = useLifecycleLabel();
  const status = project.lifecycle_status || project.status;
  const closed = status === "closed";
  const setLifecycle = useSetProjectLifecycle();
  const closeProject = useCloseProject();
  const reopenProject = useReopenProject();
  const { data: check, isLoading } = useProjectClosureCheck(project.id);
  const [notes, setNotes] = useState("");
  const [reason, setReason] = useState("");

  const changeStatus = async (next) => {
    if (next === status) return;
    try {
      await setLifecycle.mutateAsync({ projectId: project.id, status: next });
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const handleClose = async () => {
    if (!window.confirm(t("pmCloseConfirm", "Close this project? No further postings will be accepted."))) return;
    try {
      await closeProject.mutateAsync({ projectId: project.id, notes: notes.trim() || null });
      setNotes("");
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const handleReopen = async () => {
    if (!reason.trim()) return;
    try {
      await reopenProject.mutateAsync({ projectId: project.id, reason: reason.trim() });
      setReason("");
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <SectionTitle>{t("pmLifecycle", "Lifecycle")}</SectionTitle>
        {closed ? (
          <ReadOnlyNotice>
            <p className="font-medium flex items-center">
              <Lock className="h-4 w-4 mr-1" />
              {t("pmProjectClosed", "This project is closed and read-only.")}
            </p>
            {project.closed_at && (
              <p className="mt-1">
                {t("pmClosedAt", "Closed on")} {fmtDate(project.closed_at)}
              </p>
            )}
          </ReadOnlyNotice>
        ) : (
          <Field label={t("pmStatus", "Status")}>
            <select
              className="form-select w-auto"
              value={["planning", "active", "on_hold"].includes(status) ? status : "active"}
              disabled={!can.update || setLifecycle.isLoading}
              onChange={(e) => changeStatus(e.target.value)}
            >
              {["planning", "active", "on_hold"].map((value) => (
                <option key={value} value={value}>
                  {lifecycleLabel(value)}
                </option>
              ))}
            </select>
          </Field>
        )}
      </div>

      {!closed && (
        <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-4 space-y-3">
          <SectionTitle>{t("pmClosureCheck", "Closure check")}</SectionTitle>
          {isLoading ? (
            <LoadingSpinner size="sm" />
          ) : check?.blockers?.length ? (
            <div className="rounded-md border border-yellow-300 bg-yellow-50 p-3 text-sm text-yellow-800 dark:border-yellow-700 dark:bg-yellow-900/20 dark:text-yellow-300">
              <p className="font-medium flex items-center">
                <AlertTriangle className="h-4 w-4 mr-1" />
                {t("pmBlockers", "The project cannot be closed yet")}
              </p>
              <ul className="mt-1 list-disc ps-5">
                {check.blockers.map((blocker, index) => (
                  <li key={index}>{blocker}</li>
                ))}
              </ul>
            </div>
          ) : (
            <p className="text-sm text-green-700 dark:text-green-400 flex items-center">
              <CheckCircle className="h-4 w-4 mr-1" />
              {t("pmCanClose", "Nothing blocks closing this project.")}
            </p>
          )}
          {can.close && (
            <>
              <Field label={t("gmNotes", "Notes")}>
                <textarea rows={2} className="form-textarea" value={notes} onChange={(e) => setNotes(e.target.value)} />
              </Field>
              <div className="flex justify-end">
                <button
                  type="button"
                  className="btn-danger"
                  onClick={handleClose}
                  disabled={closeProject.isLoading || !check?.can_close}
                >
                  <Lock className="h-4 w-4 mr-2" />
                  {t("pmCloseProject", "Close project")}
                </button>
              </div>
            </>
          )}
        </div>
      )}

      {closed && can.close && (
        <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-4 space-y-3">
          <SectionTitle>{t("pmReopenProject", "Reopen project")}</SectionTitle>
          <Field label={`${t("pmReason", "Reason")} *`}>
            <textarea rows={2} className="form-textarea" value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
          <div className="flex justify-end">
            <button
              type="button"
              className="btn-primary"
              onClick={handleReopen}
              disabled={reopenProject.isLoading || !reason.trim()}
            >
              <Unlock className="h-4 w-4 mr-2" />
              {t("pmReopenProject", "Reopen project")}
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

export default ProjectLifecycle;
