import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useTheme } from "../theme";

// Mermaid is large: load it only when a page actually shows a diagram.
let loader: Promise<typeof import("mermaid")> | null = null;
const loadMermaid = () => (loader ??= import("mermaid"));

// Below this scale Mermaid's 16 px labels drop under about 11 px. A wider diagram keeps this scale and scrolls
// sideways in its box instead of shrinking; a click opens it full screen, fitted to the window.
const MIN_SCALE = 0.7;

export function Mermaid({ code }: { code: string }) {
  const { theme } = useTheme();
  const id = `mmd-${useId().replace(/[^\w-]/g, "")}`;
  const [svg, setSvg] = useState("");
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const [wide, setWide] = useState(false);
  const box = useRef<HTMLDivElement>(null);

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

  // Size the drawing: fit the box when that keeps labels readable, otherwise keep MIN_SCALE and scroll.
  useLayoutEffect(() => {
    const el = box.current;
    const drawing = el?.querySelector("svg");
    if (!el || !drawing) return;
    const size = () => {
      const natural = drawing.viewBox.baseVal?.width || drawing.getBoundingClientRect().width;
      const room = el.clientWidth - 32;  // the box's padding
      const tooWide = natural * MIN_SCALE > room;
      drawing.style.maxWidth = tooWide ? "none" : "100%";
      drawing.style.width = tooWide ? `${Math.round(natural * MIN_SCALE)}px` : "";
      setWide(tooWide);
    };
    size();
    const observer = new ResizeObserver(size);
    observer.observe(el);
    return () => observer.disconnect();
  }, [svg]);

  useEffect(() => {
    if (!open) return;
    const close = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);

  if (error) {
    return (
      <div className="mermaid-error">
        <p className="small muted">Diagram could not be drawn: {error}</p>
        <pre className="code">{code}</pre>
      </div>
    );
  }
  if (!svg) return <div className="mermaid pane-empty">Drawing diagram…</div>;
  return (
    <>
      <figure className="mermaid-figure">
        <div
          ref={box}
          className={`mermaid${wide ? " is-wide" : ""}`}
          title="Click to open full screen"
          onClick={() => setOpen(true)}
          dangerouslySetInnerHTML={{ __html: svg }}
        />
        {wide && <figcaption className="small muted">Scroll sideways, or click to open full screen.</figcaption>}
      </figure>
      {open &&
        createPortal(
          <div className="mermaid-lightbox" role="dialog" aria-label="Diagram, full screen" onClick={() => setOpen(false)}>
            <div className="mermaid-lightbox-body" dangerouslySetInnerHTML={{ __html: svg }} />
            <span className="mermaid-lightbox-hint">Click or press Esc to close</span>
          </div>,
          document.body,
        )}
    </>
  );
}
