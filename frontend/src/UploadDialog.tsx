import { useRef, useState } from "react";
import {
  AlertCircle,
  ArrowUpFromLine,
  FileText,
  LoaderCircle,
  Plus,
  X,
} from "lucide-react";
import { request } from "./api";
import { messageOf, useDialog } from "./ui";

export default function UploadDialog({
  onClose,
  onUploaded,
  notify,
}: {
  onClose: () => void;
  onUploaded: () => void;
  notify: (message: string, error?: boolean) => void;
}) {
  const [files, setFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const dialog = useRef<HTMLDivElement>(null);
  useDialog(dialog, onClose);

  function addFiles(incoming: FileList | File[]) {
    const next = Array.from(incoming);
    const unsupported = next.filter((file) => !/\.(pdf|xml)$/i.test(file.name));
    setError(
      unsupported.length
        ? `Пропущено файлов: ${unsupported.length}. Поддерживаются PDF и XML; архив предварительно распакуйте.`
        : "",
    );
    setFiles((previous) => {
      const unique = new Map(
        previous.map((file) => [
          `${file.name}-${file.size}-${file.lastModified}`,
          file,
        ]),
      );
      next
        .filter((file) => /\.(pdf|xml)$/i.test(file.name))
        .forEach((file) =>
          unique.set(`${file.name}-${file.size}-${file.lastModified}`, file),
        );
      return [...unique.values()];
    });
  }

  async function upload() {
    setBusy(true);
    setError("");
    try {
      const data = new FormData();
      files.forEach((file) => data.append("files", file));
      const batch = await request<{ total: number }>("/batches", {
        method: "POST",
        body: data,
      });
      notify(`Принято документов: ${batch.total}. Обработка началась.`);
      onUploaded();
      onClose();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onClose();
      }}
    >
      <div
        className="upload-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="upload-title"
        tabIndex={-1}
        ref={dialog}
      >
        <div className="dialog-heading">
          <div>
            <span className="eyebrow">Новый пакет</span>
            <h2 id="upload-title">Добавить документы</h2>
          </div>
          <button
            className="icon-button"
            aria-label="Закрыть загрузку"
            onClick={onClose}
            disabled={busy}
          >
            <X size={22} />
          </button>
        </div>
        <p className="dialog-description">
          Загрузите судебные приказы, исполнительные листы и постановления ФССП.
          Тип и способ распознавания определятся автоматически.
        </p>
        <input
          ref={input}
          type="file"
          accept=".pdf,.xml,application/pdf,application/xml,text/xml"
          multiple
          hidden
          onChange={(event) => {
            if (event.target.files) addFiles(event.target.files);
            event.target.value = "";
          }}
        />
        <button
          className={`dropzone ${dragging ? "dragging" : ""}`}
          disabled={busy}
          onClick={() => input.current?.click()}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            addFiles(event.dataTransfer.files);
          }}
        >
          <span className="upload-icon">
            <ArrowUpFromLine size={25} />
          </span>
          <strong>Перетащите файлы сюда</strong>
          <span>или выберите на компьютере</span>
          <span className="file-format-tags">
            <b>PDF</b>
            <b>XML</b>
            <em>Текст и сканы</em>
          </span>
        </button>
        {error && (
          <div className="inline-error" role="alert">
            <AlertCircle size={17} />
            {error}
          </div>
        )}
        {files.length > 0 && (
          <>
            <div className="upload-list-heading">
              <strong>Выбрано: {files.length}</strong>
              <button
                className="text-button"
                onClick={() => input.current?.click()}
                disabled={busy}
              >
                <Plus size={13} />
                Добавить ещё
              </button>
            </div>
            <div className="upload-file-list">
              {files.map((file, index) => (
                <div key={`${file.name}-${file.lastModified}`}>
                  <FileText size={18} />
                  <span>
                    <strong>{file.name}</strong>
                    <small>
                      {file.size < 1024 * 1024
                        ? `${Math.ceil(file.size / 1024)} КБ`
                        : `${(file.size / 1024 / 1024).toFixed(1)} МБ`}
                    </small>
                  </span>
                  <button
                    className="icon-button small"
                    aria-label={`Удалить ${file.name} из загрузки`}
                    disabled={busy}
                    onClick={() =>
                      setFiles((previous) =>
                        previous.filter((_, i) => i !== index),
                      )
                    }
                  >
                    <X size={15} />
                  </button>
                </div>
              ))}
            </div>
          </>
        )}
        <footer className="upload-footer">
          <span>
            <span className="privacy-dot" />
            Обработка на вашем устройстве
          </span>
          <button
            className="button primary"
            disabled={!files.length || busy}
            onClick={() => void upload()}
          >
            {busy ? (
              <LoaderCircle size={16} className="spin" />
            ) : (
              <ArrowUpFromLine size={16} />
            )}
            {busy ? "Загружаем…" : "Начать обработку"}
          </button>
        </footer>
      </div>
    </div>
  );
}
