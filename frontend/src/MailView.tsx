import { useState } from "react";
import {
  AlertCircle,
  ArrowDownToLine,
  ArrowUpRight,
  FileText,
  Inbox,
  LoaderCircle,
  Mail,
  Scale,
  Send,
} from "lucide-react";
import { download } from "./api";
import { Empty, FileIcon, messageOf, prettyDate } from "./ui";
import type { DocumentSummary, MailItem } from "./types";

function mailStatus(status: string) {
  return (
    (
      {
        local: "Сохранено в локальном ящике",
        sent: "Отправлено через SMTP",
        failed: "Ошибка отправки",
        error: "Ошибка отправки",
        uncertain: "Доставка не подтверждена",
        sending: "Отправляется",
      } as Record<string, string>
    )[status] || status
  );
}

export default function MailView({
  mail,
  documents,
  busy,
  local,
  onSend,
  onOpen,
  notify,
}: {
  mail: MailItem[];
  documents: DocumentSummary[];
  busy: boolean;
  local: boolean;
  onSend: () => void;
  onOpen: (id: string) => void;
  notify: (message: string, error?: boolean) => void;
}) {
  const [selectedMail, setSelectedMail] = useState<string | null>(null);
  const current = mail.find((item) => item.id === selectedMail) || mail[0];
  return (
    <div className="mail-view">
      <div className="notice info">
        <Inbox size={21} />
        <div>
          <strong>
            {local ? "Локальный демонстрационный ящик" : "Отправка через SMTP"}
          </strong>
          <p>
            {local
              ? "Письма сохраняются на устройстве в формате EML с оригиналом акта во вложении. Их можно открыть в почтовом клиенте; отправки в интернет нет."
              : "Письма направляются ответственному сотруднику через настроенный почтовый сервер."}
          </p>
        </div>
        <span className="mode-badge">{local ? "DEMO" : "SMTP"}</span>
      </div>
      {documents.length > 0 && (
        <section className="pending-mail">
          <div>
            <Scale size={20} />
            <span>
              <strong>Готовы к направлению юристу</strong>
              <p>{documents.length} документов с фразами-маркерами</p>
            </span>
          </div>
          <button className="button secondary" disabled={busy} onClick={onSend}>
            {busy ? (
              <LoaderCircle size={16} className="spin" />
            ) : (
              <Send size={16} />
            )}
            {local ? "Сформировать письма" : "Отправить"}
          </button>
        </section>
      )}
      <section className="mail-panel">
        <div className="panel-title">
          <h2>
            Исходящие письма <span className="count-chip">{mail.length}</span>
          </h2>
          <span className="muted">Оригиналы документов во вложениях</span>
        </div>
        {mail.length === 0 ? (
          <Empty icon={Mail} title="Здесь будут письма юристу">
            <p>
              Помощник отберёт акты по фразам-маркерам.
              <br />
              Сформируйте письма, чтобы проверить получателя и вложения.
            </p>
          </Empty>
        ) : (
          <div className="mail-layout">
            <div className="mail-list">
              {mail.map((item) => (
                <button
                  key={item.id}
                  className={current?.id === item.id ? "active" : ""}
                  onClick={() => setSelectedMail(item.id)}
                >
                  <span className="mail-list-top">
                    <span className="mail-recipient">{item.to}</span>
                    <time>{prettyDate(item.created_at)}</time>
                  </span>
                  <strong>{item.subject}</strong>
                  <span className="mail-list-file">
                    <FileText size={13} />
                    {item.filename}
                  </span>
                  <span
                    className={`mail-status ${["error", "failed", "uncertain"].includes(item.status) ? "failed" : ""}`}
                  >
                    {mailStatus(item.status)}
                  </span>
                </button>
              ))}
            </div>
            {current && (
              <article className="mail-preview">
                <div className="mail-preview-top">
                  <span className="eyebrow">
                    {current.status === "local"
                      ? "Локальное письмо"
                      : mailStatus(current.status)}
                  </span>
                  <button
                    className="button secondary small-button"
                    onClick={async () => {
                      try {
                        await download(
                          `/outbox/${encodeURIComponent(current.id)}/file`,
                          "ЭнергоДело.eml",
                        );
                      } catch (error) {
                        notify(messageOf(error), true);
                      }
                    }}
                  >
                    <ArrowDownToLine size={14} />
                    Скачать EML
                  </button>
                </div>
                <h3>{current.subject}</h3>
                <dl>
                  <div>
                    <dt>Кому</dt>
                    <dd>{current.to}</dd>
                  </div>
                  <div>
                    <dt>Дата</dt>
                    <dd>{prettyDate(current.created_at)}</dd>
                  </div>
                  <div>
                    <dt>Статус</dt>
                    <dd>{mailStatus(current.status)}</dd>
                  </div>
                </dl>
                <div className="mail-body-explanation">
                  <Scale size={21} />
                  <p>
                    В документе обнаружены фразы, требующие дополнительной
                    работы юриста. Основания отбора и цитаты доступны в карточке
                    документа и тексте EML.
                  </p>
                  <button
                    className="text-button"
                    onClick={() => onOpen(current.document_id)}
                  >
                    Открыть основания отбора
                    <ArrowUpRight size={14} />
                  </button>
                </div>
                {current.error && (
                  <div className="inline-error">
                    <AlertCircle size={16} />
                    {current.error}
                  </div>
                )}
                <div className="attachment-heading">
                  ВЛОЖЕНИЯ · {current.attachments?.length || 1}
                </div>
                {(current.attachments?.length
                  ? current.attachments
                  : [current.filename]
                ).map((name) => (
                  <button
                    className="attachment-card"
                    key={name}
                    onClick={() => onOpen(current.document_id)}
                  >
                    <FileIcon filename={name} />
                    <span>
                      <strong>{name}</strong>
                      <small>Оригинал судебного документа</small>
                    </span>
                    <ArrowUpRight size={16} />
                  </button>
                ))}
              </article>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
