import type { ReactNode } from "react";
import type { RetrievalOptions, RetrievalSettings } from "../types";

export const FALLBACK_OPTIONS: RetrievalOptions = {
  defaults: {
    dense: true,
    lexical: 0.35,
    acronym: 0.75,
    metadata: 0.8,
    rerank: "",
    diversify: true,
    supersede: true,
    decompose: "off",
    rewrite: "off",
    acronym_idf: false,
    keep_codes: false,
    bm25_scope: "file",
    synonyms: false,
  },
  decompose: ["off", "rules", "llm"],
  rewrite: ["off", "llm", "hyde"],
  reranker: "",
};

interface Props {
  options: RetrievalOptions;
  value: RetrievalSettings;
  onChange: (next: RetrievalSettings) => void;
  /** Render expanded, without its own toggle (inside a popover). */
  open?: boolean;
}

function Row({ title, hint, children }: { title: string; hint: string; children: ReactNode }) {
  return (
    <div className="setting">
      <div className="setting-text">
        <span className="setting-title">{title}</span>
        <span className="setting-hint">{hint}</span>
      </div>
      <div className="setting-control">{children}</div>
    </div>
  );
}

function Weight({ value, onChange }: { value: number; onChange: (v: number) => void }) {
  return (
    <span className="weight">
      <input type="range" min={0} max={1.5} step={0.05} value={value} onChange={(e) => onChange(Number(e.target.value))} />
      <output>{value === 0 ? "off" : value.toFixed(2)}</output>
    </span>
  );
}

function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <label className="toggle">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} aria-label={label} />
      <span className="toggle-track" />
    </label>
  );
}

function Choice({ value, options, onChange }: { value: string; options: string[]; onChange: (v: string) => void }) {
  return (
    <span className="segmented">
      {options.map((o) => (
        <button key={o} type="button" className={o === value ? "is-on" : ""} onClick={() => onChange(o)}>
          {o}
        </button>
      ))}
    </span>
  );
}

export function RetrievalPanel({ options, value, onChange, open }: Props) {
  const set = <K extends keyof RetrievalSettings>(key: K, v: RetrievalSettings[K]) => onChange({ ...value, [key]: v });
  const changed = (Object.keys(options.defaults) as (keyof RetrievalSettings)[]).filter(
    (k) => options.defaults[k] !== value[k],
  ).length;
  const base = options.source ?? "defaults";
  return (
    <details className="retrieval" open={open || undefined}>
      <summary>
        Retrieval techniques
        <span className="muted small">{changed ? ` · ${changed} changed from the ${base}` : ` · ${base}`}</span>
      </summary>
      <div className="settings-grid">
        <Row title="Dense similarity" hint="Compare meanings with embeddings, so different words for the same idea still match.">
          <Toggle label="Dense similarity" checked={value.dense} onChange={(v) => set("dense", v)} />
        </Row>
        <Row title="BM25 weight" hint="Reward passages that share the question's words, rare words counting more.">
          <Weight value={value.lexical} onChange={(v) => set("lexical", v)} />
        </Row>
        <Row title="Acronym weight" hint="Boost passages containing the acronyms in the question (e.g. MAS, FX, NBFI).">
          <Weight value={value.acronym} onChange={(v) => set("acronym", v)} />
        </Row>
        <Row
          title="Rarity weighting"
          hint="Acronyms count by how rare they are in the dataset: MAS (in 442 of 974 passages) counts far less than NBFI."
        >
          <Toggle label="Rarity weighting" checked={value.acronym_idf} onChange={(v) => set("acronym_idf", v)} />
        </Row>
        <Row title="Synonyms" hint="Treat listed phrases as the same word, e.g. MAS = the Authority = Monetary Authority of Singapore.">
          <Toggle label="Synonyms" checked={value.synonyms} onChange={(v) => set("synonyms", v)} />
        </Row>
        <Row title="Metadata weight" hint="Boost passages whose file, section or table name matches the question.">
          <Weight value={value.metadata} onChange={(v) => set("metadata", v)} />
        </Row>
        <Row
          title="Rerank"
          hint="A second model re-reads the top candidates and reorders them. Slower; measured on the Experiments page."
        >
          <Toggle
            label="Rerank"
            checked={!!value.rerank}
            onChange={(v) => set("rerank", v ? options.reranker || "BAAI/bge-reranker-base" : "")}
          />
        </Row>
        <Row title="Diversify" hint="Cap passages per file and rows per table, so one document cannot crowd out the rest.">
          <Toggle label="Diversify" checked={value.diversify} onChange={(v) => set("diversify", v)} />
        </Row>
        <Row title="Supersede" hint="When a complete SQL result answers the question, drop passages that only narrate it.">
          <Toggle label="Supersede" checked={value.supersede} onChange={(v) => set("supersede", v)} />
        </Row>
        <Row title="Decompose" hint="Split a compound question into parts and search each: by rules or with the model.">
          <Choice value={value.decompose} options={options.decompose} onChange={(v) => set("decompose", v)} />
        </Row>
        <Row
          title="Rewrite"
          hint="Add a reworded query: llm expands keywords, hyde writes a hypothetical answer passage to search with."
        >
          <Choice value={value.rewrite} options={options.rewrite} onChange={(v) => set("rewrite", v)} />
        </Row>
      </div>
      {changed > 0 && (
        <button type="button" className="link small" onClick={() => onChange({ ...options.defaults })}>
          Reset to the {base}
        </button>
      )}
    </details>
  );
}
