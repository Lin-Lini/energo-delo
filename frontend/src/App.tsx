import { useCallback, useEffect, useState } from "react";
import { AlertCircle, ArrowLeft, Check, RefreshCw, X } from "lucide-react";
import { request } from "./api";
import { BottomNav, MobileHeader, Sidebar, serviceStatus } from "./Navigation";
import RegistryView from "./RegistryView";
import DocumentViewer from "./DocumentViewer";
import CopilotView from "./CopilotView";
import UploadDialog from "./UploadDialog";
import QualityView from "./QualityView";
import MailView from "./MailView";
import SettingsView from "./SettingsView";
import LegalWorkspace from "./LegalWorkspace";
import RecoveryWorkspace from "./RecoveryWorkspace";
import { messageOf } from "./ui";
import { useAppearance } from "./appearance";
import UnsavedChangesDialog from "./UnsavedChangesDialog";
import type {
  Batch,
  MailItem,
  Overview,
  PageName,
  SourceTarget,
} from "./types";

type Toast = { message: string; error: boolean };

export default function App() {
  const [view, setView] = useState<PageName>("legal");
  const [overview, setOverview] = useState<Overview | null>(null);
  const [batches, setBatches] = useState<Batch[]>([]);
  const [mail, setMail] = useState<MailItem[]>([]);
  const [connectionError, setConnectionError] = useState("");
  const [lastUpdate, setLastUpdate] = useState(0);
  const [sendingMail, setSendingMail] = useState(false);
  const [openDocumentId, setOpenDocumentId] = useState<string | null>(null);
  const [openSource, setOpenSource] = useState<SourceTarget | null>(null);
  const openDocument = useCallback((id: string, source?: SourceTarget) => {
    setOpenSource(source || null);
    setOpenDocumentId(id);
  }, []);
  const [copilotDocumentId, setCopilotDocumentId] = useState<string | null>(
    null,
  );
  const [uploadOpen, setUploadOpen] = useState(false);
  const [recoveryContext, setRecoveryContext] = useState<{
    documentId?: string;
    matterId?: string | null;
  } | null>(null);
  const [legalDocumentId, setLegalDocumentId] = useState<string | null>(null);
  const [toast, setToast] = useState<Toast | null>(null);
  const [legalDirty, setLegalDirty] = useState(false);
  const [pendingAction, setPendingAction] = useState<(() => void) | null>(null);
  const guard = useCallback(
    (action: () => void) => {
      if (legalDirty) setPendingAction(() => action);
      else action();
    },
    [legalDirty],
  );
  const cancelLeave = useCallback(() => setPendingAction(null), []);
  useEffect(() => {
    if (!legalDirty) return;
    const prevent = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", prevent);
    return () => window.removeEventListener("beforeunload", prevent);
  }, [legalDirty]);

  const notify = useCallback(
    (message: string, error = false) => setToast({ message, error }),
    [],
  );
  const { appearance, changeAppearance } = useAppearance(notify);

  const refresh = useCallback(async () => {
    try {
      const [nextOverview, nextBatches, nextMail] = await Promise.all([
        request<Overview>("/overview"),
        request<Batch[]>("/batches"),
        request<MailItem[]>("/outbox"),
      ]);
      setOverview(nextOverview);
      setBatches(nextBatches);
      setMail(nextMail);
      setConnectionError("");
      setLastUpdate(Date.now());
    } catch (error) {
      setConnectionError(messageOf(error));
    }
  }, []);

  // Пока идёт обработка, обновляем данные чаще.
  useEffect(() => {
    void refresh();
    const timer = window.setInterval(
      () => void refresh(),
      overview?.processing ? 1800 : 8000,
    );
    return () => window.clearInterval(timer);
  }, [refresh, overview?.processing]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 6500);
    return () => window.clearTimeout(timer);
  }, [toast]);

  function navigate(page: PageName) {
    if (page === view) return;
    guard(() => {
      setView(page);
      window.scrollTo(0, 0);
    });
  }

  async function sendMail(ids?: string[]) {
    setSendingMail(true);
    try {
      const result = await request<{
        sent: number;
        skipped: number;
        errors: unknown[] | number;
      }>("/outbox/send", {
        method: "POST",
        body: JSON.stringify(ids ? { document_ids: ids } : {}),
      });
      const errors = Array.isArray(result.errors)
        ? result.errors.length
        : Number(result.errors || 0);
      const parts = [`Писем сформировано: ${result.sent}`];
      if (result.skipped) parts.push(`уже отправлено ранее: ${result.skipped}`);
      if (errors) parts.push(`ошибок: ${errors}`);
      notify(parts.join(", "), errors > 0);
      await refresh();
      return true;
    } catch (error) {
      notify(messageOf(error), true);
      return false;
    } finally {
      setSendingMail(false);
    }
  }

  const closeDocument = useCallback(() => setOpenDocumentId(null), []);
  const closeUpload = useCallback(() => setUploadOpen(false), []);
  const handleChange = useCallback(() => void refresh(), [refresh]);

  const status = serviceStatus(overview, connectionError);
  const pendingLawyer = overview?.pending_lawyer || 0;
  const navProps = {
    view,
    onNavigate: navigate,
    counters: { registry: overview?.total, mail: pendingLawyer },
    alerts: { mail: pendingLawyer > 0 },
  };

  return (
    <div className="app">
      <a className="skip-link" href="#main-content">
        Перейти к содержимому
      </a>
      <Sidebar {...navProps} status={status} />
      <MobileHeader status={status} />

      <main className="main" id="main-content" tabIndex={-1}>
        <div className="page">
          {connectionError && (
            <div className="notice notice-danger" role="alert">
              <AlertCircle size={20} />
              <div>
                <strong>Нет соединения с сервером обработки</strong>
                <p>{connectionError}</p>
              </div>
              <button
                className="button secondary small"
                onClick={() => void refresh()}
              >
                <RefreshCw size={14} />
                Повторить
              </button>
            </div>
          )}

          {view === "registry" && (
            <RegistryView
              overview={overview}
              batches={batches}
              lastUpdate={lastUpdate}
              sendingMail={sendingMail}
              onOpen={openDocument}
              onUpload={() => setUploadOpen(true)}
              onRefresh={handleChange}
              onSendToLawyer={sendMail}
              notify={notify}
            />
          )}
          {view === "copilot" && (
            <CopilotView
              initialDocumentId={copilotDocumentId}
              onOpen={openDocument}
              onMail={() => navigate("mail")}
            />
          )}
          {view === "mail" && (
            <MailView
              mail={mail}
              pendingCount={pendingLawyer}
              busy={sendingMail}
              local={overview?.mail_mode !== "smtp"}
              onSend={() => void sendMail()}
              onOpen={openDocument}
              notify={notify}
            />
          )}
          {view === "quality" && (
            <>
              <button
                className="link-button settings-back"
                onClick={() => navigate("settings")}
              >
                <ArrowLeft size={15} /> Назад в настройки
              </button>
              <QualityView onOpen={openDocument} />
            </>
          )}
          {view === "settings" && (
            <SettingsView
              overview={overview}
              appearance={appearance}
              onAppearanceChange={changeAppearance}
              onQuality={() => navigate("quality")}
            />
          )}
          {view === "legal" && recoveryContext && (
            <RecoveryWorkspace
              initialDocumentId={recoveryContext.documentId}
              initialMatterId={recoveryContext.matterId}
              lastUpdate={lastUpdate}
              onOpen={openDocument}
              notify={notify}
              guard={guard}
              onDirtyChange={setLegalDirty}
              onSelectMatter={(id) =>
                setRecoveryContext((old) =>
                  old ? { ...old, matterId: id } : old,
                )
              }
              onBack={() => guard(() => setRecoveryContext(null))}
            />
          )}
          {view === "legal" && !recoveryContext && (
            <LegalWorkspace
              lastUpdate={lastUpdate}
              initialDocumentId={legalDocumentId}
              onOpen={openDocument}
              notify={notify}
              guard={guard}
              onDirtyChange={setLegalDirty}
              onUpload={() => setUploadOpen(true)}
              onRecoveries={(documentId) =>
                guard(() => {
                  setLegalDocumentId(documentId || null);
                  setRecoveryContext({ documentId });
                })
              }
            />
          )}
        </div>
      </main>

      <BottomNav {...navProps} />
      {pendingAction && (
        <UnsavedChangesDialog
          onCancel={cancelLeave}
          onDiscard={() => {
            const action = pendingAction;
            setPendingAction(null);
            setLegalDirty(false);
            action();
          }}
        />
      )}

      {openDocumentId && (
        <DocumentViewer
          key={openDocumentId}
          id={openDocumentId}
          source={openSource}
          onClose={closeDocument}
          onChange={handleChange}
          notify={notify}
          onCopilot={() =>
            guard(() => {
              setCopilotDocumentId(openDocumentId);
              setOpenDocumentId(null);
              setView("copilot");
            })
          }
          onLegal={() =>
            guard(() => {
              setLegalDocumentId(openDocumentId);
              setOpenDocumentId(null);
              setRecoveryContext(null);
              setView("legal");
            })
          }
        />
      )}
      {uploadOpen && (
        <UploadDialog
          onClose={closeUpload}
          onUploaded={handleChange}
          notify={notify}
        />
      )}
      {toast && (
        <div
          className={`toast ${toast.error ? "toast-error" : ""}`}
          role={toast.error ? "alert" : "status"}
        >
          {toast.error ? <AlertCircle size={18} /> : <Check size={18} />}
          <span>{toast.message}</span>
          <button
            className="icon-button small"
            onClick={() => setToast(null)}
            aria-label="Закрыть уведомление"
          >
            <X size={15} />
          </button>
        </div>
      )}
    </div>
  );
}
