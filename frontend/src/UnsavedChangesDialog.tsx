import * as AlertDialog from "@radix-ui/react-alert-dialog";
import { useRef } from "react";
import { AlertCircle } from "lucide-react";

export default function UnsavedChangesDialog({
  onCancel,
  onDiscard,
}: {
  onCancel: () => void;
  onDiscard: () => void;
}) {
  const previousFocus = useRef(document.activeElement as HTMLElement | null);
  const discarding = useRef(false);
  return (
    <AlertDialog.Root
      open
      onOpenChange={(open) => {
        if (!open) onCancel();
      }}
    >
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="journey-dialog-overlay" />
        <AlertDialog.Content
          className="unsaved-dialog"
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            if (!discarding.current && previousFocus.current?.isConnected)
              previousFocus.current.focus({ preventScroll: true });
          }}
        >
          <AlertCircle size={24} aria-hidden="true" />
          <AlertDialog.Title>Сначала сохраните изменения</AlertDialog.Title>
          <AlertDialog.Description>
            В поручении остались несохранённые правки. Можно вернуться к ним или
            перейти дальше без сохранения.
          </AlertDialog.Description>
          <div>
            <AlertDialog.Cancel asChild>
              <button className="button primary">
                Продолжить редактирование
              </button>
            </AlertDialog.Cancel>
            <AlertDialog.Action asChild>
              <button
                className="button secondary"
                onClick={() => {
                  discarding.current = true;
                  onDiscard();
                }}
              >
                Перейти без сохранения
              </button>
            </AlertDialog.Action>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
