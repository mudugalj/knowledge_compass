import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Mermaid } from "./Mermaid";

/** A design document: GFM tables, code blocks, and ```mermaid blocks drawn as diagrams. */
export function MarkdownDoc({ markdown, onLink }: { markdown: string; onLink?: (href: string) => boolean }) {
  return (
    <div className="prose doc">
      <Markdown
        remarkPlugins={[remarkGfm]}
        components={{
          pre: ({ children }) => <>{children}</>,
          code: ({ className, children }) => {
            const lang = /language-(\w+)/.exec(className ?? "")?.[1];
            const text = String(children ?? "").replace(/\n$/, "");
            if (lang === "mermaid") return <Mermaid code={text} />;
            if (lang || text.includes("\n")) return <pre className="code">{text}</pre>;
            return <code>{children}</code>;
          },
          a: ({ href, children }) => (
            <a
              href={href}
              onClick={(e) => {
                if (href && onLink?.(href)) e.preventDefault();
              }}
              target={href?.startsWith("http") ? "_blank" : undefined}
              rel="noreferrer"
            >
              {children}
            </a>
          ),
          table: ({ children }) => (
            <div className="table-wrap">
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {markdown}
      </Markdown>
    </div>
  );
}
