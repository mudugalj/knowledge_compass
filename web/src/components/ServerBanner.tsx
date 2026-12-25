import { Link } from "react-router-dom";

export function ServerBanner({ message }: { message?: string }) {
  return (
    <div className="callout info banner">
      <strong>The API server is not running.</strong>{" "}
      {message && message !== "The API server is not reachable." ? `(It answered: ${message}. Another program may be using port 8000.) ` : ""}
      Start it with <code>../../.venv-rag/bin/python -m server</code> from <code>work/</code>, or{" "}
      <Link to="/demo">watch the recorded demo</Link>, which needs no server or models.
    </div>
  );
}
