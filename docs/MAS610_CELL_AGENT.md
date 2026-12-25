# MAS610 Cell Explainer agent: the knowledge-layer base study

Written for: the people who will use and review the MAS610 assistant (regulatory reporting, data and engineering),
to show the thinking behind it before it is built.

Source brief: [MAS610_SEMANTIC_CONTEXT.md](MAS610_SEMANTIC_CONTEXT.md) (the development context; a copy of
`mas610-semantic-context.md` from the project root, taken on 25 Dec 2026).
This document turns that brief into an agent for this app, checks it against the data we already hold, and lists the
build steps. Diagrams are Mermaid: they render on GitHub, in VS Code with a Mermaid preview extension, and on the
React app's Design page (plan.md, P1.7).

Labels used below, as in the brief: **[MAS]** from MAS documents, **[EXAMPLE]** invented for illustration,
**[TODO]** not yet known. An [EXAMPLE] or [TODO] is never presented as a fact.

---

## 1. The idea in one picture

For any report cell, the agent answers four questions, and each comes from a different layer of knowledge.

```mermaid
flowchart LR
    Q(["Question about a cell"]) --> T
    subgraph L1["① Taxonomy · which box?"]
        T["Form, table, row, column<br/>XML element and dimensions"]
    end
    subgraph L2["② Ontology · what does it mean?"]
        O["Definitions and rules<br/>Notice, FAQ, Guidelines"]
    end
    subgraph L3["③ Semantic layer · how is it calculated?"]
        S["Certified metric<br/>approved SQL"]
    end
    subgraph L4["④ Knowledge graph · which facts?"]
        K["Contracts and customers<br/>that make up the number"]
    end
    T --> O --> S --> K --> A(["Answer with cell, rule source,<br/>metric and report date"])
```

| Layer | Question | Changes | What we hold today | Status |
| --- | --- | --- | --- | --- |
| ① Taxonomy | Which box does it go in? | Rarely | `taxonomy.parquet`: 11,292 cells with row, column, XML element, data type, dimensions, rule ids. `report_overview`, XSD types. | **Have** |
| ② Ontology | What does it mean, what are the rules? | Rarely | Notice 610, FAQ and Guidelines as Markdown, one question or guideline per section. Rules R1–R6 not yet stored as linked records. | **Partial** |
| ③ Semantic layer | How is it calculated? | Sometimes | Form arithmetic (`template_formulas`: 6,666 formulas). Free-form text-to-SQL over metadata. No certified metrics over bank data. | **Gap** |
| ④ Knowledge graph | What are the actual facts? | Every period | Nothing from bank records. A lineage sample (SQL levels) exists. | **Gap** |

```mermaid
flowchart LR
    classDef have fill:#d9f2e3,stroke:#2e7d4f,color:#123
    classDef part fill:#fff2cc,stroke:#b38f00,color:#321
    classDef gap fill:#f8d7da,stroke:#a33,color:#311
    A["① Taxonomy<br/>have"]:::have --> B["② Ontology<br/>partial"]:::part --> C["③ Semantic layer<br/>gap"]:::gap --> D["④ Knowledge graph<br/>gap"]:::gap
```

**Why the layers matter:** the MAS XML is a *schema*. A file can be valid XML and still hold a wrong number. Meaning
lives in the ontology, the number in the semantic layer, and the proof in the graph.

---

## 2. The pilot cell, checked against our data

The brief starts with one cell. Our taxonomy already identifies it exactly.

```mermaid
flowchart TB
    F["Form · Appendix B2 Annex 2 Part I<br/>Deposits and Balances by Type and by Source<br/>of Non-Bank Customers · S$'000 [MAS]"]
    F --> TB1["Table · Residents in Singapore<br/>All currencies"]
    F --> TB2["Table · Residents in Singapore<br/>Singapore dollar"]
    TB1 --> C1["<b>B2_2_I · J9</b><br/>Fixed deposits × Natural persons (Total)"]
    TB2 --> C2["B2_2_I · J20<br/>same cell, SGD only"]
    C1 --> X["XML element B2_2_I_NatPersons_Amount<br/>type Bk_Number 19 - 9"]
    C1 --> D["Dimensions<br/>Deposits: Fixed Deposits<br/>Residency: Singapore Resident<br/>OtherCurrencies: All Currencies"]
    C1 --> N["Feeds row total N9<br/>=SUM(B9, D9:F9, H9:I9, J9, L9:M9)"]
    K9["K9 · of which Singapore Citizens"] -. "not in the total<br/>(an 'of which' column)" .-> N
```

| Brief item | Brief status | What our data says |
| --- | --- | --- |
| Official XML metric and dimension labels | [TODO] | `B2_2_I_NatPersons_Amount`, `Bk_Number 19 - 9`; dimensions as above. **Resolved** (from the MAS mapping, via `taxonomy.parquet`; check against the published mapping file). |
| Internal cell ID | [EXAMPLE] `B2_A2_P1.RES.ALL.FIXED.NATURAL_PERSON` | Use MAS's own coordinate `B2_2_I!J9` as the key; keep the readable ID as an alias. |
| Column order and "of which" columns | [TODO] | Columns B–M confirmed in the taxonomy; K is "of which Singapore Citizens", G is "of which Singapore Statutory Boards". Both are excluded from the row total. |
| Validation rules for this form | [TODO] | None of the 244 `B2_2_I` cells has a rule id in our data. **Still open.** |
| Frequency | not in brief | Monthly (`report_overview`). |

### A rule the FAQ changes

Rule **R2** in the brief says a natural person is resident through *centre of economic interest, main source of
income, or living in Singapore for over a year* (Appendix A1 Annex 1). The **FAQ of 3 Dec 2024** narrows this:

> "The residency of a person should be determined by where they live (or intend to live) and not the place of work
> or source of income." [MAS, FAQ page with the residency questions]

So R2 must be stored with the FAQ as a later, more specific source, and the agent must cite both. The brief's test
customer Raj (lives in Singapore for 3 years) is resident under either reading, so the expected value 76 does not
change, but a new test is needed: *works in Singapore, lives in Johor → non-resident*.

---

## 3. The agent

A new assistant in the MAS610 workspace, invoked when a question names a cell, a form position, or asks "how is …
calculated / what makes up …".

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant R as Router
    participant FC as find_cell
    participant GD as get_definition
    participant GV as get_cell_value
    participant GL as get_lineage
    participant SD as search_documents
    participant M as Answer model
    participant C as Checks
    U->>R: "What makes up fixed deposits of resident natural persons in B2 Annex 2?"
    R->>FC: form B2 Annex 2, row Fixed deposits, column Natural persons, table Residents All
    FC-->>R: B2_2_I!J9 (and J20 for SGD)
    R->>GD: B2_2_I!J9
    GD->>SD: rules for deposit type, residency, counterparty (filtered to form and version)
    SD-->>GD: R1, R2 + FAQ, R4 with page references
    GD-->>R: meaning + rules with sources
    R->>GV: B2_2_I!J9, report date
    GV-->>R: 76 (certified metric, SQL shown, never computed by the model)
    R->>GL: B2_2_I!J9, report date
    GL-->>R: D1 (50), D2 (26) with customers, masked if needed
    R->>M: approved evidence only
    M-->>C: explanation with citations
    C-->>U: answer · cell · rule sources · metric · report date
```

### Tools: what the brief asks for, what we have

| Brief tool | Today | Gap to close |
| --- | --- | --- |
| `find_cell(form, row, column, table)` | `cell_logic` finds a cell by report and address (`B2_2_I C9`). | Resolve by **labels** too (row, column, table words → cell), deterministic over the taxonomy. |
| `get_definition(cell_id)` | Taxonomy dimensions and rule ids; `search_documents`. | An **ontology file** of rules (R1–R6 and more) with source, page, effective date, reviewed flag; filtered search by form and version. |
| `get_cell_value(cell_id, report_date)` | `query_data` writes free-form SQL. | A **certified metric registry** (YAML as in the brief): the model picks a metric and parameters, never writes SQL for a reported figure. |
| `get_lineage(cell_id, report_date)` | `trace_lineage` walks SQL levels (sample data). | Contract-level contributors from the facts graph, with masking. |
| `search_documents(query, filters)` | On. | Filters by form and document version (plan UC-02). |

### Rules the agent enforces (from the brief)

```mermaid
flowchart LR
    classDef rule fill:#eef3fb,stroke:#3a5da8,color:#123
    R1["Database calculates.<br/>The model never does."]:::rule
    R2["Reported figures use<br/>certified metrics only"]:::rule
    R3["Every answer shows cell,<br/>definition source, metric, date"]:::rule
    R4["Missing information<br/>is said, never guessed"]:::rule
    R5["MAS text is kept;<br/>the graph points to it"]:::rule
    R6["Definitions versioned<br/>by effective date"]:::rule
    R7["Access rights before retrieval;<br/>customer data masked"]:::rule
    R8["Synthetic data<br/>in development"]:::rule
    R9["A person reviews anything<br/>going to the regulator"]:::rule
```

How these map onto the app: rules 1 and 4 already hold (SQL computes, the ungrounded check flags invented
numbers, the model is told to say what is missing). Rule 9 is the evidence-approval checkpoint, plus the answer
review checkpoint in UC-10. Rule 2 changes one thing: **text-to-SQL stays for questions about the taxonomy
itself** (counts of cells, lists of reports), while **figures in a return** come only from certified metrics.

---

## 4. The facts graph, with provenance

Built from bank records (synthetic in development), not extracted by a model. This is the graph the brief means,
and it is different from an LLM-built "semantic graph" (plan.md 3.1): every link is a record or a rule a person
can check.

```mermaid
flowchart LR
    Raj((Raj)) -- HOLDS --> D2[D2 · USD 20,000]
    Raj -- HAS_RESIDENCY --> Res[Resident]
    Raj -- CLASSIFIED_AS --> NP[Natural person]
    D2 -- HAS_TYPE --> Fx[Fixed]
    D2 -- "CONTRIBUTES_TO<br/>26 · report date" --> J9{{B2_2_I!J9}}
    Mei((Mei)) -- HOLDS --> D1[D1 · SGD 50,000]
    D1 -- "CONTRIBUTES_TO<br/>50" --> J9
    J9 -- DEFINED_BY --> Met[deposit_balance_sgd_thousand]
    J9 -- GOVERNED_BY --> Rules[R1 · R2 + FAQ · R4]
```

Every node and link stores: **source**, **effective date**, **version**, and **how it is known**: *extracted*,
*inferred* or *confirmed by a person*. [EXAMPLE data from the brief]

Store: start with DuckDB tables (nodes, edges) inside the dataset, the same engine the app already uses; move to a
graph database only if traversal queries become slow. That keeps one engine and one backup.

---

## 5. Tests that define "done" for the pilot

From the brief, with the FAQ test added. Assumed rate 1 USD = 1.30 SGD. [EXAMPLE]

| Test | Expected |
| --- | --- |
| Pilot cell J9, all currencies | **76** (D1 + D2) |
| Same cell, Singapore dollar table (J20) | **50** (D1) |
| Savings, resident natural persons | 10 (D3) |
| Fixed, non-resident natural persons | 100 (D4) |
| Fixed, resident non-financial corporates | 500 (D5) |
| Nationality used as residency | gives 50 for J9: **the test must fail** |
| FX rate missing | an error, never a silently dropped row |
| Residency missing | an exception list, never a default |
| **New:** works in Singapore, lives in Johor (FAQ, Dec 2024) | non-resident: not in J9 |

Done means: the value matches, every contributing deposit is traceable, each rule links to its source, and
wrong-residency cases are caught.

---

## 6. Build order

```mermaid
flowchart TB
    classDef done fill:#d9f2e3,stroke:#2e7d4f
    classDef next fill:#fff2cc,stroke:#b38f00
    classDef later fill:#eceff3,stroke:#778
    K1["KL-1 · Mapping file and taxonomy<br/>(already loaded: taxonomy.parquet)"]:::done
    K2["KL-2 · find_cell by labels<br/>+ pilot cell J9 resolved"]:::next
    K3["KL-3 · Ontology file R1–R6 + FAQ,<br/>sources and effective dates"]:::next
    K4["KL-4 · Synthetic bank tables + certified metric<br/>+ the 9 tests in section 5"]:::next
    K5["KL-5 · Facts graph and get_lineage<br/>cell → deposit → customer"]:::later
    K6["KL-6 · Cell Explainer agent in the app<br/>trace shows each layer as a node"]:::later
    K7["KL-7 · 20 real questions with known answers,<br/>then the full B2 form, then other appendices"]:::later
    K1 --> K2 --> K3 --> K4 --> K5 --> K6 --> K7
```

Each step shows up in the live trace of the React app as its own node (`find_cell`, `get_definition`,
`get_cell_value`, `get_lineage`), so a reviewer sees which layer produced which part of the answer.

---

## 7. Open items

| Item | Owner | Status |
| --- | --- | --- |
| Official XML metric and dimensions for the pilot cell | — | **Resolved** from the taxonomy (verify against the mapping file) |
| MAS validation rules for B2 Annex 2 Part I | regulatory reporting | open: none in our data |
| R2 wording after the Dec 2024 FAQ | regulatory reporting | open: needs sign-off |
| Real table and column names; how residency is stored and who owns it | data | open |
| Approved FX source and rounding rule | finance | open |
| Graph store | engineering | proposed: DuckDB tables first |
| Sign-off on R1–R6 | regulatory reporting | open |
| MAS updates after the documents we hold | — | open |
