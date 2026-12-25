// frontend/src/components/Attachments/AttachmentsPanel.jsx
// Supporting documents of a transaction (G26): list, upload, download and
// delete against /attachments. entityType is one of journal_entry,
// supplier_invoice, voucher, advance, purchase_order, bank_statement.
// The server keeps attachments of a posted/approved document (409 on delete);
// pass locked to hide the delete buttons for such documents.
import { AlertTriangle, Download, FileText, Paperclip, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import toast from "react-hot-toast";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { downloadBlobResponse } from "../../hooks/useApi/admin";
import {
  ATTACHMENT_EXTENSIONS,
  ATTACHMENT_MAX_BYTES,
  useAttachments,
  useDeleteAttachment,
  useUploadAttachment,
} from "../../hooks/useApi/documents";
import { apiService } from "../../services/api";
import LoadingSpinner from "../UI/LoadingSpinner";

const formatSize = (bytes) => {
  if (!bytes && bytes !== 0) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};

const AttachmentsPanel = ({ entityType, entityId, locked = false, title = "Supporting documents" }) => {
  const { formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const canRead = hasPermission("attachment_read");
  const canUpload = hasPermission("attachment_upload");
  const canDelete = hasPermission("attachment_delete");

  const { data, isLoading, isError, refetch } = useAttachments(entityType, entityId, {
    enabled: canRead && !!entityId,
  });
  const upload = useUploadAttachment();
  const remove = useDeleteAttachment();
  const fileInput = useRef(null);
  const [file, setFile] = useState(null);
  const [description, setDescription] = useState("");
  const [downloading, setDownloading] = useState(null);

  if (!canRead) return null;

  const attachments = data?.attachments || [];
  const required = !!data?.required;

  const chooseFile = (event) => {
    const chosen = event.target.files?.[0] || null;
    if (!chosen) {
      setFile(null);
      return;
    }
    const extension = chosen.name.includes(".")
      ? chosen.name.split(".").pop().toLowerCase()
      : "";
    if (!ATTACHMENT_EXTENSIONS.includes(extension)) {
      toast.error(`File type not allowed. Allowed: ${ATTACHMENT_EXTENSIONS.join(", ")}`);
      event.target.value = "";
      return;
    }
    if (chosen.size > ATTACHMENT_MAX_BYTES) {
      toast.error("The file is larger than 10 MB");
      event.target.value = "";
      return;
    }
    setFile(chosen);
  };

  const handleUpload = async (event) => {
    event.preventDefault();
    if (!file) return;
    try {
      await upload.mutateAsync({
        entityType,
        entityId,
        file,
        description: description.trim() || undefined,
      });
      setFile(null);
      setDescription("");
      if (fileInput.current) fileInput.current.value = "";
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const handleDownload = async (attachment) => {
    setDownloading(attachment.id);
    try {
      const response = await apiService.attachments.download(attachment.id);
      downloadBlobResponse(response, attachment.filename);
    } catch {
      // Reported by the api.js interceptor
    } finally {
      setDownloading(null);
    }
  };

  const handleDelete = async (attachment) => {
    if (!window.confirm(`Delete attachment "${attachment.filename}"?`)) return;
    try {
      await remove.mutateAsync(attachment.id);
    } catch {
      // 409 once the document is posted/approved; reported by the interceptor
    }
  };

  return (
    <div className="rounded-lg border border-gray-200 dark:border-gray-700">
      <div className="flex items-center justify-between px-4 py-3 border-b border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-700/50">
        <h4 className="text-sm font-medium text-gray-900 dark:text-white flex items-center">
          <Paperclip className="h-4 w-4 mr-2" />
          {title} ({attachments.length})
        </h4>
        {required && attachments.length === 0 && (
          <span className="text-xs text-yellow-700 dark:text-yellow-400 flex items-center">
            <AlertTriangle className="h-3 w-3 mr-1" />
            Required before approval
          </span>
        )}
      </div>

      <div className="p-4 space-y-4">
        {required && (
          <p className="text-xs text-gray-500 dark:text-gray-400">
            The organization requires a supporting document for this type of
            transaction (above the configured amount) before it can be approved
            or posted.
          </p>
        )}

        {isLoading ? (
          <LoadingSpinner size="sm" message="Loading attachments..." />
        ) : isError ? (
          <div className="text-sm text-red-600">
            Could not load attachments.{" "}
            <button type="button" className="underline" onClick={() => refetch()}>
              Retry
            </button>
          </div>
        ) : attachments.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-400">No documents attached yet.</p>
        ) : (
          <ul className="divide-y divide-gray-200 dark:divide-gray-700">
            {attachments.map((attachment) => (
              <li key={attachment.id} className="py-2 flex items-center justify-between gap-3">
                <div className="flex items-start min-w-0">
                  <FileText className="h-4 w-4 mr-2 mt-0.5 text-gray-400 flex-shrink-0" />
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-gray-900 dark:text-white truncate">
                      {attachment.filename}
                    </p>
                    <p className="text-xs text-gray-500">
                      {[
                        formatSize(attachment.size_bytes),
                        attachment.uploaded_by_name,
                        attachment.uploaded_at ? formatDate(attachment.uploaded_at) : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                    {attachment.description && (
                      <p className="text-xs text-gray-600 dark:text-gray-400">{attachment.description}</p>
                    )}
                  </div>
                </div>
                <div className="flex items-center gap-2 flex-shrink-0">
                  <button
                    type="button"
                    className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                    title="Download"
                    disabled={downloading === attachment.id}
                    onClick={() => handleDownload(attachment)}
                  >
                    <Download className="h-4 w-4" />
                  </button>
                  {canDelete && !locked && (
                    <button
                      type="button"
                      className="text-red-600 hover:text-red-900 dark:text-red-400"
                      title="Delete"
                      disabled={remove.isLoading}
                      onClick={() => handleDelete(attachment)}
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}

        {canUpload && (
          <form onSubmit={handleUpload} className="grid grid-cols-1 md:grid-cols-3 gap-3 items-end">
            <div>
              <label className="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1">File</label>
              <input
                ref={fileInput}
                type="file"
                accept={ATTACHMENT_EXTENSIONS.map((e) => `.${e}`).join(",")}
                onChange={chooseFile}
                className="block w-full text-sm text-gray-700 dark:text-gray-300"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1">
                Description (optional)
              </label>
              <input
                type="text"
                className="form-input"
                value={description}
                maxLength={255}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="e.g. Signed invoice"
              />
            </div>
            <div>
              <button type="submit" className="btn-secondary" disabled={!file || upload.isLoading}>
                <Upload className="h-4 w-4 mr-2" />
                {upload.isLoading ? "Uploading..." : "Upload"}
              </button>
            </div>
            <p className="md:col-span-3 text-xs text-gray-500">
              PDF, images, Excel, CSV, Word or text, up to 10 MB.
            </p>
          </form>
        )}
      </div>
    </div>
  );
};

export default AttachmentsPanel;
