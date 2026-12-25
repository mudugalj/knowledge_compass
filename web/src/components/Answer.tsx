import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { EvidenceCard } from "../types";
import { blockedImage } from "./safeMarkdown";

const CITATION = /\[([^[\]\n]+?::[^[\]\n]+?)\]/g;

/** Which evidence card a [file::location] citation points to. */
export function matchCitation(cite: string, evidence: EvidenceCard[]): EvidenceCard | undefined {
  const c = cite.trim();
  return (
    evidence.find((e) => e.location === c) ??
    evidence.find((e) => e.id === c) ??
    evidence.find((e) => e.location.toLowerCase() === c.toLowerCase()) ??
    evidence.find((e) => e.location.endsWith(c) || c.endsWith(e.location))
  );
}

interface Props {
  answer: string;
  evidence: EvidenceCard[];
  onCite: (evidenceId: string) => void;
}

export function Answer({ answer, evidence, onCite }: Props) {
  const cites: string[] = [];
  const text = answer.replace(CITATION, (_, cite: string) => {
    cites.push(cite);
    return `[${cites.length}](#cite-${cites.length - 1})`;
  });
  return (
    <div className="answer prose">
      <Markdown
        remarkPlugins={[remarkGfm]}
        components={{
          img: blockedImage,
          a: ({ href, children }) => {
            const m = href?.match(/^#cite-(\d+)$/);
            if (!m) {
              return (
                <a href={href} target="_blank" rel="noreferrer">
                  {children}
                </a>
              );
            }
            const cite = cites[Number(m[1])];
            const card = matchCitation(cite, evidence);
            const [file, location] = cite.split("::");
            return (
              <button
                type="button"
                className={`cite-chip${card ? "" : " is-missing"}`}
                title={card ? `Show evidence: ${cite}` : `${cite} (not among the evidence cards)`}
                onClick={() => card && onCite(card.id)}
              >
                <span className="cite-file">{file}</span>
                <span className="cite-loc">{location}</span>
              </button>
            );
          },
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}

export function Flags({ flags }: { flags: string[] }) {
  if (!flags.length) return null;
  return (
    <div className="callout warn" role="alert">
      <strong>Not found in the evidence:</strong> {flags.join(", ")}
      <p className="small">
        These values appear in the answer but in none of the approved passages. Check them before relying on the
        answer.
      </p>
    </div>
  );
}
