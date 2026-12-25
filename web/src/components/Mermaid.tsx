import { useEffect, useId, useState } from "react";
import { useTheme } from "../theme";

// Mermaid is large: load it only when a page actually shows a diagram.
let loader: Promise<typeof import("mermaid")> | null = null;
const loadMermaid = () => (loader ??= import("mermaid"));

export function Mermaid({ code }: { code: string }) {
  const { theme } = useTheme();
  const id = `mmd-${useId().replace(/[^\w-]/g, "")}`;
  const [svg, setSvg] = useState("");
  const [error, setError] = useState("");
  const [zoomed, setZoomed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    loadMermaid()
      .then(async (module) => {
        const mermaid = module.default;
        mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: theme === "dark" ? "dark" : "default" });
        const result = await mermaid.render(`${id}-${theme}`, code);
        if (!cancelled) {
          setSvg(result.svg);
          setError("");
        }
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [code, theme, id]);

  if (error) {
    return (
      <div className="mermaid-error">
        <p className="small muted">Diagram could not be drawn: {error}</p>
        <pre className="code">{code}</pre>
      </div>
    );
  }
  return svg ? (
    <div
      className={`mermaid${zoomed ? " is-zoomed" : ""}`}
      title={zoomed ? "Click to fit the page" : "Click to see at full size"}
      onClick={() => setZoomed((z) => !z)}
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  ) : (
    <div className="mermaid pane-empty">Drawing diagram…</div>
  );
}
