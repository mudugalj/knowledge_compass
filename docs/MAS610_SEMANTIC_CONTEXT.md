# MAS 610 Knowledge Layer: Development Context

## 1. Goal

Build an assistant that can explain and trace MAS Notice 610 report cells. For any cell it should answer:

1. What does this cell mean?
2. How is the number calculated?
3. Which contracts and customers make up the number?
4. Which definition or rule supports it?

Start with **one cell**, prove it, then expand.

## 2. Status of the information here

| Label | Meaning |
|---|---|
| **[MAS]** | Taken from MAS published documents. Text was machine-extracted, so check it against the original |
| **[EXAMPLE]** | Invented for illustration. Replace with real bank metadata |
| **[TODO]** | Not yet known. Do not guess |

Do not turn an [EXAMPLE] or [TODO] item into a fact.

## 3. The four layers

| Layer | Question it answers | Source | How often it changes |
|---|---|---|---|
| Taxonomy | Which box does it go in? | MAS form rows and columns, XML mapping | Rarely |
| Ontology | What does it mean, and what are the rules? | MAS definitions, instruction notes, FAQ | Rarely |
| Semantic layer | How is it calculated? | Bank tables and approved SQL | Sometimes |
| Knowledge graph | What are the actual facts? | Bank records and lineage | Every reporting period |

The MAS XML file is a **schema**. It defines the submission format and does not carry the full business meaning. A file can be valid XML and still contain a wrong number.

## 4. Pilot cell

- **Form:** Appendix B2 Annex 2 Part I, Deposits and Balances by Type and by Source of Non-Bank Customers [MAS]
- **Unit:** S$'000 [MAS]
- **Table:** Residents in Singapore, All Currencies [MAS]
- **Row:** Fixed deposits [MAS]
- **Column:** Natural persons [MAS]
- **Official XML metric and dimension labels:** [TODO] get from the mapping file
- **Internal cell ID:** `B2_A2_P1.RES.ALL.FIXED.NATURAL_PERSON` [EXAMPLE]

## 5. Taxonomy

```yaml
deposit_type:            # [MAS] row labels
  - Demand deposits
  - Fixed deposits
  - Savings deposits
  - Savings with checking facility
  - Other deposits
  - Balances

residency:               # [MAS]
  - Resident in Singapore
  - Non-resident

currency_view:           # [MAS]
  - All currencies
  - Singapore dollar

counterparty_type:       # [MAS] resident table, order not confirmed
  - Monetary Authority of Singapore
  - Singapore Government
  - Public Sector Entities
  - Non-Bank Financial Institutions
  - Central Banks and Official Monetary Authorities
  - Non-financial Corporates
  - Unincorporated enterprises held by natural persons
  - Natural persons
  - Non-profit institutions serving individuals and families
  - Others
```

The form also has "of which" columns, including Singapore Statutory Boards and Singapore Citizens. [MAS]

## 6. Ontology

### Relationships [EXAMPLE]

```text
Customer    holds               Deposit
Customer    has_residency       Residency
Customer    classified_as       CounterpartyType
Deposit     has_type            DepositType
Deposit     denominated_in      Currency
Deposit     contributes_to      ReportCell
ReportCell  defined_by          Metric
ReportCell  governed_by         Definition
Metric      sourced_from        Table
Definition  documented_in       SourceDocument
```

### Business rules (paraphrased) [MAS]

| ID | Rule | Source |
|---|---|---|
| R1 | A fixed deposit has a fixed period and an interest rate, and cannot be withdrawn by cheque | B2 instruction notes |
| R2 | A natural person can be resident through centre of economic interest, main source of income, or living in Singapore for over one year | Appendix A1 Annex 1, item 2 |
| R3 | A company or body with a registered address in Singapore is resident, including local branches and subsidiaries of overseas companies | Appendix A1 Annex 1, item 2 |
| R4 | Classify international organisations, banks, central banks and NBFIs first. Remaining entities go to the non-financial types | Appendix A1 Annex 1, item 14 |
| R5 | Balances with head office and its branches outside Singapore are reported under demand deposits, whatever the deposit type | FAQ, 3 Dec 2024 |
| R6 | Use the same counterparty classification across all forms unless stated otherwise | FAQ, 3 Dec 2024 |

**Main trap:** residency is not nationality. A foreign citizen can be a resident. Nationality matters only where the form asks for it, such as the Singapore Citizens column.

## 7. Semantic layer [EXAMPLE]

```yaml
metric: deposit_balance_sgd_thousand
description: Deposit balances converted to SGD, in thousands
expression: SUM(d.balance * fx.rate_to_sgd) / 1000
base_table: deposits d
joins:
  - customers c ON c.customer_id = d.customer_id
  - fx_rates fx ON fx.currency = d.currency
              AND fx.rate_date = d.report_date
dimensions:
  - d.report_date
  - d.deposit_type
  - c.counterparty_type
  - c.residency
cell_filters:
  deposit_type: FIXED
  counterparty_type: NATURAL_PERSON
  residency: RESIDENT
status: draft            # draft -> reviewed -> certified
owner: TODO
```

```sql
SELECT SUM(d.balance * fx.rate_to_sgd) / 1000 AS cell_value
FROM deposits d
JOIN customers c
  ON c.customer_id = d.customer_id
JOIN fx_rates fx
  ON fx.currency = d.currency
 AND fx.rate_date = d.report_date
WHERE d.report_date = :report_date
  AND d.deposit_type = 'FIXED'
  AND c.counterparty_type = 'NATURAL_PERSON'
  AND c.residency = 'RESIDENT';
```

`fx_rates` must include an SGD row with rate 1. Otherwise the join drops SGD deposits.

## 8. Test data [EXAMPLE]

Assumed rate: 1 USD = 1.30 SGD.

| Deposit | Customer | Counterparty type | Residency | Type | Currency | Balance | S$'000 |
|---|---|---|---|---|---|---|---|
| D1 | Mei | Natural person | Resident | Fixed | SGD | 50,000 | 50 |
| D2 | Raj (Indian citizen, 3 years in Singapore) | Natural person | Resident | Fixed | USD | 20,000 | 26 |
| D3 | Raj | Natural person | Resident | Savings | SGD | 10,000 | 10 |
| D4 | John (lives in London) | Natural person | Non-resident | Fixed | SGD | 100,000 | 100 |
| D5 | ABC Pte Ltd | Non-financial corporate | Resident | Fixed | SGD | 500,000 | 500 |

### Expected results

| Test | Expected |
|---|---|
| Pilot cell, all currencies | **76** (D1 + D2) |
| Same cell, Singapore dollar table | **50** (D1 only) |
| Savings, resident natural persons | 10 (D3) |
| Fixed, non-resident natural persons | 100 (D4) |
| Fixed, resident non-financial corporates | 500 (D5) |
| Nationality wrongly used as residency | Gives 50 for the pilot cell. **Test must fail** |
| FX rate missing | Raise an error. Never drop the row silently |
| Residency missing | Send to an exception list. Never default it |

## 9. Knowledge graph [EXAMPLE]

```text
(Raj)-[HOLDS]->(D2)
(Raj)-[HAS_RESIDENCY]->(Resident)
(Raj)-[CLASSIFIED_AS]->(Natural person)
(D2)-[HAS_TYPE]->(Fixed)
(D2)-[CONTRIBUTES_TO {amount: 26, report_date}]->(PilotCell)
(PilotCell)-[DEFINED_BY]->(deposit_balance_sgd_thousand)
(PilotCell)-[GOVERNED_BY]->(R1), (R2), (R4)
```

Every node and link should store its source, effective date, version, and whether it was **extracted**, **inferred** or **confirmed by a person**.

## 10. How a question is answered

```text
User question
  -> identify the cell          (taxonomy)
  -> get definition and rules   (ontology + document search)
  -> get the number             (semantic layer runs approved SQL)
  -> get contributing records   (knowledge graph)
  -> LLM explains, with sources
```

Give the LLM tools instead of pasting everything into the prompt. Suggested tools:

- `find_cell(form, row, column, table)`
- `get_definition(cell_id)`
- `get_cell_value(cell_id, report_date)`
- `get_lineage(cell_id, report_date)`
- `search_documents(query, filters)`

## 11. Rules for the build

1. The database calculates numbers. The LLM never does.
2. The LLM may only run certified metrics, not free-form SQL, for reported figures.
3. Every answer shows its cell, definition source, metric and report date.
4. If information is missing, say so. Do not guess.
5. Keep the original MAS text. The graph points to it and does not replace it.
6. Version all definitions by effective date.
7. Enforce user access rights before retrieval. Mask customer data where needed.
8. Use synthetic data in development.
9. A person reviews anything going to the regulator.

## 12. Build order

1. Load the MAS mapping file and validation rules.
2. Build the pilot cell with the test data above.
3. Pass all tests in section 8.
4. Add document search over the notes and FAQ, filtered by form and version.
5. Add lineage from cell to contract.
6. Test with about 20 real questions with known answers.
7. Expand to the full form, then other appendices.

**Done for the pilot means:** the value matches, every contributing deposit is traceable, each rule links to its source, and wrong-residency cases are caught.

## 13. Open items

- [ ] Official XML metric, data type and dimension labels for the pilot cell
- [ ] MAS validation rules for this form
- [ ] Confirm column order and "of which" columns against the published form
- [ ] Real table and column names
- [ ] How the bank stores residency, and who owns it
- [ ] Approved FX rate source and rounding rule
- [ ] Choice of graph store, search tool and LLM
- [ ] Regulatory reporting team sign-off on R1 to R6
- [ ] Check for MAS updates later than the documents below

## 14. Sources

- [MAS Notice 610 page](https://www.mas.gov.sg/regulation/notices/notice-610): schema, mapping, validation rules, sample XML
- [MAS Notice 610 (Amendment) 2024](https://www.mas.gov.sg/-/media/mas-media-library/regulation/notices/bd/notice-610/mas-notice-610-amendment-2024.pdf): form and definitions
- [MAS Notice 610 FAQ, 3 Dec 2024](https://www.mas.gov.sg/-/media/mas-media-library/regulation/notices/bd/notice-610/frequently-asked-questions-3-dec-2024.pdf)
- [Reporting template effective 1 July 2024](https://www.mas.gov.sg/-/media/mas-media-library/regulation/notices/bd/notice-610/mas-610-reporting-form-2024--clean.pdf)
