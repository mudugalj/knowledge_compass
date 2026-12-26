export function ServerBanner({ message }: { message?: string }) {
  return (
    <div className="callout info banner">
      <strong>The API server is not running.</strong>{" "}
      {message && message !== "The API server is not reachable." ? `(It answered: ${message}.) ` : ""}
      Start it with <code>python -m backend</code> from the project folder, then reload this page.
    </div>
  );
}
