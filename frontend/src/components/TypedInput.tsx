import { useState } from "react";
import "./TypedInput.css";

export interface TypedInputProps {
  /** Called with the trimmed question on submit. */
  onSubmit: (question: string) => void;
  /** Disables the form (no repo selected, or a turn is being processed). */
  disabled?: boolean;
}

const MAX_QUESTION_CHARS = 1000;

/** Compact inline form for asking the ghost a question by typing. */
export default function TypedInput({ onSubmit, disabled = false }: TypedInputProps) {
  const [value, setValue] = useState("");
  const canSubmit = !disabled && value.trim() !== "";

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSubmit) return;
    onSubmit(value.trim());
    setValue("");
  };

  return (
    <form className="typed-input" onSubmit={handleSubmit}>
      <label className="typed-input__label" htmlFor="typed-question">
        Or type your question
      </label>
      <div className="typed-input__row">
        <input
          id="typed-question"
          className="typed-input__field"
          type="text"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          maxLength={MAX_QUESTION_CHARS}
          disabled={disabled}
          placeholder="Why was this changed?"
          autoComplete="off"
        />
        <button
          type="submit"
          className="typed-input__submit"
          disabled={!canSubmit}
          aria-label="Ask the ghost this question"
        >
          Ask
        </button>
      </div>
    </form>
  );
}
