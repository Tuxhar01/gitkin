/**
 * DemoLogin: the hosted demo's password screen (Requirement 106.2). The password lives only in this
 * input's state, is posted once and is never written to storage.
 */

import { useState } from "react";
import { demoLogin, describeLoginFailure } from "../lib/demo";
import Logo from "./Logo";

interface DemoLoginProps {
  /** Called after the server set the session cookie. */
  onSuccess: () => void;
  /** Shown above the form, e.g. when a session ended. */
  notice?: string | null;
}

export default function DemoLogin({ onSuccess, notice = null }: DemoLoginProps) {
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (pending || password === "") return;
    setPending(true);
    setError(null);
    const outcome = await demoLogin(password);
    setPending(false);
    if (outcome.ok) {
      setPassword("");
      onSuccess();
    } else {
      setError(describeLoginFailure(outcome));
    }
  }

  return (
    <main className="demo-gate" id="main">
      <section className="card demo-gate__card" aria-label="Demo login">
        <Logo variant="wordmark" size={28} />
        <h1 className="demo-gate__title">Hosted demo</h1>
        <p className="demo-gate__text">
          Enter the demo password from the project's testing instructions to ask Kin about a preloaded repository.
        </p>
        {notice !== null && (
          <p className="demo-gate__notice" role="status">
            {notice}
          </p>
        )}
        <form className="demo-gate__form" onSubmit={handleSubmit}>
          <label className="ingest-panel__label" htmlFor="demo-password">
            Demo password
          </label>
          <input
            id="demo-password"
            className="ingest-panel__input"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            disabled={pending}
            aria-required="true"
            aria-invalid={error !== null}
          />
          <button type="submit" className="ingest-panel__button" disabled={pending || password === ""}>
            {pending ? "Checking…" : "Enter"}
          </button>
        </form>
        {error !== null && (
          <p className="demo-gate__error" role="alert">
            {error}
          </p>
        )}
      </section>
    </main>
  );
}
