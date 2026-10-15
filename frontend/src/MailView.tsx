import { useState } from "react";
import {
  AlertCircle,
  ArrowDownToLine,
  ArrowUpRight,
  FileText,
  LoaderCircle,
  Mail,
  Scale,
  Send,
} from "lucide-react";
import { download } from "./api";
import { Empty, FileIcon, PageHeader, messageOf, prettyDate } from "./ui";
import type { MailItem } from "./types";

const MAIL_STATUSES: Record<string, string> = {
  local: "Сохранено в локальном ящике",
  sent: "Отправлено",
  failed: "Ошибка отправки",
  error: "Ошибка отправки",
  uncertain: "Доставка не подтверждена",
  sending: "Отправляется",
};

const mailStatus = (status: string) => MAIL_STATUSES[status] || status;
const isFailed = (status: string) =>
  ["error", "failed", "uncertain"].includes(status);

type Props = {
  mail: MailItem[];
  pendingCount: number;
  busy: boolean;
  local: boolean;
  onSend: () => void;
  onOpen: (id: string) => void;
  notify: (message: string, error?: boolean) => void;
};

export default function MailView({
  mail,
  pendingCount,
  busy,
  local,
  onSend,
  onOpen,
  notify,
}: Props) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const current = mail.find((item) => item.id === selectedId) || mail[0];

  async function downloadEml(item: MailItem) {
    try {
      await download(
        `/outbox/${encodeURIComponent(item.id)}/file`,
        "ЭнергоДело.eml",
      );
    } catch (error) {
      notify(messageOf(error), true);
    }
  }

  return (
    <>
      <PageHeader
        title="Почта юристу"
        section={{ index: "04", label: "Корреспонденция" }}
        description={
          local
            ? "Демо-режим: письма сохраняются локально в формате EML"
            : "Письма уходят ответственному сотруднику через SMTP"
        }
      />

      {pendingCount > 0 && (
        <section className="card pending-mail">
          <span className="stat-icon tone-violet">
            <Scale size={18} />
          </span>
          <div>
            <strong>Ждут отправки: {pendingCount}</strong>
            <p>
              Документы с фразами-маркерами, письма по ним ещё не сформированы
            </p>
          </div>
          <button className="button primary" disabled={busy} onClick={onSend}>
            {busy ? (
              <LoaderCircle size={16} className="spin" />
            ) : (
              <Send size={16} />
            )}
            {local ? "Сформировать письма" : "Отправить"}
          </button>
        </section>
      )}

      <section className="card mail">
        {mail.length === 0 ? (
          <Empty icon={Mail} title="Писем пока нет">
            <p>
              Когда в документах найдутся фразы-маркеры, здесь появятся письма
              юристу с оригиналом во вложении.
            </p>
          </Empty>
        ) : (
          <div className="mail-layout">
            <div className="mail-list" aria-label="Исходящие письма">
              <div className="mail-list-title">
                Исходящие <span className="segmented-count">{mail.length}</span>
              </div>
              {mail.map((item) => (
                <button
                  key={item.id}
                  className="mail-item"
                  aria-current={current?.id === item.id ? "true" : undefined}
                  onClick={() => setSelectedId(item.id)}
                >
                  <span className="mail-item-top">
                    <span className="mail-item-to" title={item.to}>
                      {item.to}
                    </span>
                    <time>{prettyDate(item.created_at)}</time>
                  </span>
                  <strong title={item.subject}>{item.subject}</strong>
                  <span className="mail-item-file">
                    <FileText size={13} />
                    <span title={item.filename}>{item.filename}</span>
                  </span>
                  {isFailed(item.status) && (
                    <span className="badge badge-error">
                      {mailStatus(item.status)}
                    </span>
                  )}
                </button>
              ))}
            </div>

            {current && (
              <article className="mail-preview">
                <div className="mail-preview-head">
                  <h2>{current.subject}</h2>
                  <button
                    className="button secondary small"
                    onClick={() => void downloadEml(current)}
                  >
                    <ArrowDownToLine size={14} />
                    Скачать EML
                  </button>
                </div>
                <dl className="details-list">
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
                {current.error && (
                  <div className="inline-error">
                    <AlertCircle size={16} />
                    {current.error}
                  </div>
                )}
                <button
                  className="mail-reason"
                  onClick={() => onOpen(current.document_id)}
                >
                  <Scale size={18} />
                  <span className="card-link-text">
                    <strong>Почему документ направлен юристу</strong>
                    <small>
                      Найденные фразы и цитаты — в карточке документа
                    </small>
                  </span>
                  <ArrowUpRight size={16} />
                </button>
                <h3 className="mail-attachments-title">
                  Вложения · {current.attachments?.length || 1}
                </h3>
                {(current.attachments?.length
                  ? current.attachments
                  : [current.filename]
                ).map((name) => (
                  <button
                    className="attachment"
                    key={name}
                    onClick={() => onOpen(current.document_id)}
                  >
                    <FileIcon filename={name} />
                    <span className="card-link-text">
                      <strong>{name}</strong>
                      <small>Оригинал документа</small>
                    </span>
                    <ArrowUpRight size={16} />
                  </button>
                ))}
              </article>
            )}
          </div>
        )}
      </section>
    </>
  );
}
