import "./StarterQuestions.css";

interface StarterQuestionsProps {
  /** True while transcribing or investigating. */
  disabled?: boolean;
  /** Called with the prompt text; App wires this to askTyped. */
  onAsk: (question: string) => void;
}

export interface StarterCard {
  category: string;
  prompt: string;
}

/** Fixed, neutral prompts. No network or LLM call happens at render. */
export const STARTER_CARDS: readonly StarterCard[] = [
  { category: "Technology Stack", prompt: "What languages and frameworks does this repository use?" },
  { category: "Project Evolution", prompt: "How has this project changed over time?" },
  { category: "Architecture", prompt: "How is the code organized, and what are its main components?" },
  { category: "Key Commits", prompt: "Which commits introduced the most significant changes?" },
];

export default function StarterQuestions({ disabled = false, onAsk }: StarterQuestionsProps) {
  return (
    <div className="starter-questions" role="group" aria-label="Starter questions">
      {STARTER_CARDS.map(({ category, prompt }) => (
        <button
          key={category}
          type="button"
          className="starter-card"
          disabled={disabled}
          onClick={() => onAsk(prompt)}
        >
          <span className="starter-card__category">{category}</span>
          <span className="starter-card__prompt">{prompt}</span>
        </button>
      ))}
    </div>
  );
}
