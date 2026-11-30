import "./StarterQuestions.css";

interface StarterQuestionsProps {
  /** Repository name, inserted into one question when known. */
  repoName?: string | null;
  /** True while transcribing or investigating. */
  disabled?: boolean;
  /** Called with the question text; App wires this to askTyped. */
  onAsk: (question: string) => void;
}

/** Fixed, generic history questions. No network or LLM call happens at render. */
export function starterQuestions(repoName?: string | null): string[] {
  const name = repoName?.trim();
  return [
    name
      ? `What were the biggest architectural changes in ${name}?`
      : "What were the biggest architectural changes in this repository?",
    "Which bugs were fixed most recently, and how?",
    "How did the main module evolve over time?",
    "Why was the most recent refactor made?",
  ];
}

export default function StarterQuestions({ repoName, disabled = false, onAsk }: StarterQuestionsProps) {
  return (
    <div className="starter-questions" role="group" aria-label="Starter questions">
      <p className="starter-questions__label" aria-hidden="true">
        Try asking
      </p>
      <ul className="starter-questions__list">
        {starterQuestions(repoName).map((question) => (
          <li key={question}>
            <button
              type="button"
              className="starter-questions__button"
              disabled={disabled}
              onClick={() => onAsk(question)}
            >
              {question}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
