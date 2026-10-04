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

const SUPPORTED = /\.(pdf|xml)$/i;
const fileKey = (file: File) =>
  `${file.name}-${file.size}-${file.lastModified}`;

export function formatSize(bytes: number) {
  return bytes < 1024 * 1024
    ? `${Math.ceil(bytes / 1024)} КБ`
    : `${(bytes / 1024 / 1024).toFixed(1)} МБ`;
}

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
    const skipped = next.filter((file) => !SUPPORTED.test(file.name)).length;
    setError(
      skipped
        ? `Пропущено файлов: ${skipped}. Подходят только PDF и XML, архивы нужно распаковать.`
        : "",
    );
    setFiles((previous) => {
      // Один и тот же файл, выбранный дважды, добавляем один раз.
      const unique = new Map(previous.map((file) => [fileKey(file), file]));
      next
        .filter((file) => SUPPORTED.test(file.name))
        .forEach((file) => unique.set(fileKey(file), file));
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
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="upload-title"
        tabIndex={-1}
        ref={dialog}
      >
        <header className="dialog-header">
          <div>
            <h2 id="upload-title">Добавить документы</h2>
            <p>PDF или XML, до 30 МБ на файл и до 100 файлов за раз</p>
          </div>
          <button
            className="icon-button"
            aria-label="Закрыть загрузку"
            onClick={onClose}
            disabled={busy}
          >
            <X size={20} />
          </button>
        </header>

        <input
          ref={input}
          type="file"
          accept=".pdf,.xml,application/pdf,application/xml,text/xml"
          multiple
          hidden
          data-testid="file-input"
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
          <span className="dropzone-icon">
            <ArrowUpFromLine size={22} />
          </span>
          <strong>Перетащите файлы сюда</strong>
          <span>или нажмите, чтобы выбрать</span>
        </button>

        {error && (
          <div className="inline-error" role="alert">
            <AlertCircle size={17} />
            {error}
          </div>
        )}

        {files.length > 0 && (
          <div className="upload-files">
            <div className="upload-files-head">
              <strong>Выбрано: {files.length}</strong>
              <button
                className="button ghost small"
                onClick={() => input.current?.click()}
                disabled={busy}
              >
                <Plus size={14} />
                Ещё файлы
              </button>
            </div>
            <ul className="upload-file-list">
              {files.map((file) => (
                <li key={fileKey(file)}>
                  <FileText size={17} />
                  <span>
                    <strong>{file.name}</strong>
                    <small>{formatSize(file.size)}</small>
                  </span>
                  <button
                    className="icon-button small"
                    aria-label={`Убрать ${file.name}`}
                    disabled={busy}
                    onClick={() =>
                      setFiles((previous) =>
                        previous.filter((item) => item !== file),
                      )
                    }
                  >
                    <X size={15} />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        <footer className="dialog-footer">
          <button
            className="button secondary"
            onClick={onClose}
            disabled={busy}
          >
            Отмена
          </button>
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
