import { useCallback, useEffect, useRef, useState } from "react";
import { copyText } from "../lib/clipboard";

export interface CopyAnswerButtonProps {
  /** Builds the plain text when the button is pressed. */
  getText: () => string;
}

const CONFIRM_MS = 2000;

/** "Copy" action for one answer. Confirms with a polite live message for about 2 seconds. */
export default function CopyAnswerButton({ getText }: CopyAnswerButtonProps) {
  const [message, setMessage] = useState("");
  const timerRef = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    },
    [],
  );

  const handleClick = useCallback(async () => {
    const ok = await copyText(getText());
    setMessage(ok ? "Copied" : "Copy unavailable");
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => {
      timerRef.current = null;
      setMessage("");
    }, CONFIRM_MS);
  }, [getText]);

  return (
    <>
      <button
        type="button"
        className="chat-bubble__action"
        onClick={() => void handleClick()}
        aria-label="Copy Kin's answer"
      >
        <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
          <path d="M9 3h9a2 2 0 0 1 2 2v11h-2V5H9V3zM6 7h9a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2zm0 2v10h9V9H6z" />
        </svg>
        Copy
      </button>
      <span className="chat-bubble__copied" role="status" aria-live="polite" data-testid="copy-status">
        {message}
      </span>
    </>
  );
}
