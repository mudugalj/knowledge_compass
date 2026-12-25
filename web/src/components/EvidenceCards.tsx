import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { fmtNum } from "../format";
import type { EvidenceCard } from "../types";
import { safeComponents } from "./safeMarkdown";

export const evidenceAnchor = (id: string) => `ev-${id.replace(/[^\w-]/g, "_")}`;

const SIGNALS: { key: "semantic" | "lexical" | "acronym" | "rerank"; label: string; hint: string }[] = [
  { key: "semantic", label: "meaning", hint: "Dense similarity: how close the meaning is" },
  { key: "lexical", label: "keywords", hint: "BM25: shared words, weighted by rarity" },
  { key: "acronym", label: "acronym", hint: "Acronyms in the question found in the passage" },
  { key: "rerank", label: "rerank", hint: "Cross-encoder rerank score" },
];

function ScoreBars({ card }: { card: EvidenceCard }) {
  const shown = SIGNALS.filter((s) => card[s.key] !== null && card[s.key] !== undefined);
  if (!shown.length) return null;
  return (
    <div className="scores">
      {shown.map((s) => {
        const v = card[s.key] as number;
        return (
          <div key={s.key} className="score" title={`${s.hint}: ${fmtNum(v)}`}>
            <span className="score-label">{s.label}</span>
            <span className="score-track">
              <span className={`score-fill sig-${s.key}`} style={{ width: `${Math.max(0, Math.min(1, v)) * 100}%` }} />
            </span>
            <span className="score-value">{fmtNum(v, 2)}</span>
          </div>
        );
      })}
    </div>
  );
}

interface Props {
  evidence: EvidenceCard[];
  checked: Set<string>;
  editable: boolean; // the run is waiting for a person
  approved: string[] | null;
  highlighted: string | null;
  onToggle: (id: string) => void;
}

export function EvidenceCards({ evidence, checked, editable, approved, highlighted, onToggle }: Props) {
  const kept = approved ? new Set(approved) : null;
  return (
    <div className="evidence-grid">
      {evidence.map((card, i) => {
        const isChecked = editable ? checked.has(card.id) : kept ? kept.has(card.id) : true;
        return (
          <article
            key={card.id}
            id={evidenceAnchor(card.id)}
            className={`evidence-card${isChecked ? "" : " is-dropped"}${highlighted === card.id ? " is-highlighted" : ""}`}
          >
            <header>
              <label className="evidence-check">
                <input
                  type="checkbox"
                  checked={isChecked}
                  disabled={!editable}
                  onChange={() => onToggle(card.id)}
                  aria-label={`Use evidence ${i + 1}`}
                />
                <span className="evidence-num">S{i + 1}</span>
              </label>
              <span className={`chip kind-chip ev-${card.kind}`}>{card.kind}</span>
              <span className="evidence-loc" title={card.location}>
                {card.location}
              </span>
              {card.score !== null && <span className="evidence-score">{fmtNum(card.score, 2)}</span>}
            </header>
            <ScoreBars card={card} />
            {card.sql && <pre className="code small-code">{card.sql}</pre>}
            {card.kind === "sql" && card.text.includes("|") ? (
              <div className="evidence-text prose">
                <Markdown remarkPlugins={[remarkGfm]} components={safeComponents}>{card.text}</Markdown>
              </div>
            ) : (
              <p className="evidence-text">{card.text}</p>
            )}
            <footer className="muted small">
              {card.source}
              {card.page !== null && card.page !== undefined && card.page !== "" ? ` · page ${card.page}` : ""}
              {card.chunking ? ` · ${card.chunking} chunks` : ""}
            </footer>
          </article>
        );
      })}
    </div>
  );
}
