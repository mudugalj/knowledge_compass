# Lab: from a folder to a project you can trust

About 30 minutes. You make a tiny project, ask it questions, measure it, then do the same with your own files.
First finish the [quick start](../README.md#quick-start). A [small model](SETUP_OPTIONS.md#b-small-machine-simple-files) is enough.

## 1. Make a project

Run this in the main folder. It creates one document and one table.

```bash
mkdir -p data/handbook
cat > data/handbook/travel_policy.md <<'EOF'
# Travel policy

## Booking
Book flights at least 14 days ahead. Trips over 2,000 SGD need approval from the department head.

## Hotels
The nightly limit is 250 SGD in Singapore and 180 SGD elsewhere.

## Claims
Submit claims within 30 days of the trip, with receipts for anything above 20 SGD.
EOF
cat > data/handbook/claims.csv <<'EOF'
claim_id,department,city,category,amount_sgd,status
C001,Sales,Singapore,Hotel,240,Approved
C002,Sales,Jakarta,Flight,410,Approved
C003,Finance,Singapore,Meals,35,Rejected
C004,Finance,Tokyo,Flight,980,Approved
C005,Sales,Tokyo,Hotel,520,Pending
C006,HR,Singapore,Meals,18,Approved
EOF
```

Start the app with `python -m backend` and open http://127.0.0.1:8010.

1. **Data** → `handbook`. The scan proposes *Database + passages* for the table and *Passages only* for the policy.
2. **Build**. It takes a few seconds: 1 table and 5 passages.
3. **Ask handbook**.

In the terminal, the same is `python -m rag.ingest data/handbook`.

## 2. Ask three kinds of questions

| Ask | Expect | Why |
| --- | --- | --- |
| How many days ahead must flights be booked? | 14 days, citing `travel_policy.md` | Found by meaning, in the text |
| What is the total approved amount for Sales? | 650 SGD, citing `claims.csv` | The model wrote SQL; the database did the sum |
| and for Finance? | 980 SGD | The follow-up was completed from the conversation |

Now ask **What is the parental leave policy?** The files do not say, and the answer should say so. That is a good answer.

## 3. Look inside

Open these under an answer:

- **Thought through … steps**: what was searched, and the SQL that ran.
- **Sources**: the passages the model saw. *If an answer is wrong, look here first.* A missing passage is a search problem
  (exercise 5). A passage that is there but was misread is a model problem.
- **Trace**: every step with its time.
- Tick **Review evidence** at the top and ask again. Now nothing reaches the model until you approve it.
- Tick **Judge** for a second opinion on the answer.

## 4. Measure it

Write down questions whose answers you know. Three are enough to start; 20 to 50 make a useful test.

```bash
cat > data/handbook_questions.json <<'EOF'
{"queries": [
  {"id": "h1", "query": "How many days ahead must flights be booked?",
   "expected_output": {"facts": ["14 days"], "sources": [{"document": "travel_policy.md"}]}},
  {"id": "h2", "query": "What is the total approved amount for Sales?",
   "expected_output": {"facts": ["650"], "sources": [{"document": "claims.csv"}]}},
  {"id": "h3", "query": "What is the parental leave policy?",
   "expected_output": {"negative": true}}
]}
EOF
python -m rag.evaluate handbook data/handbook_questions.json --answers
```

```text
Sources found 2/2 · answers correct 3/3
```

*Sources found* means the right file was in the evidence. `negative` marks a question the files cannot answer.
Add `--report report.md` to keep the details.

Now break something: change `14 days` to `21 days` in the policy, and run it again. It refuses, because the index is out of
date. Run `python -m rag.ingest data/handbook` and evaluate once more: question `h1` fails, as it should. Change it back
and build again.

## 5. Tune the search

Use the sample; it is large enough to show differences. Build it with `python -m rag.ingest data/mas610`, then try one
change at a time:

```bash
python -m rag.evaluate mas610 data/questions/mas610.json
python -m rag.evaluate mas610 data/questions/mas610.json --set lexical=0.35 acronym_idf=0 synonyms=0
```

The first uses the tuned settings of this sample and finds the source for 38 of 40 questions. The second goes back to the
general defaults and finds 37. (Measured with Qwen3 8B; about a minute each on an Apple Silicon Mac.)

| Try | When |
| --- | --- |
| `lexical=0.7` or `lexical=0` | Exact words matter more, or common words mislead the search |
| `acronym_idf=1` | Many codes and acronyms, some of them on every page |
| `synonyms=1` | People use other words than the files. List them in `rag/profiles.json` |
| `rewrite=llm` or `decompose=rules` | Vague or many-part questions. Slower |

The same switches are under **Techniques** in the chat. To keep a setting for one project, add it to `rag/profiles.json`.

Compare how documents are cut into passages:

```bash
python -m rag.evaluate mas610 data/questions/chunking_mas610.json --compare-chunking --files FAQ "Notice 610" Guidelines
```

| Strategy | Passages | Right passage in the top 3 | Build |
| --- | --- | --- | --- |
| `fixed` (default) | 429 | 82% | 14 s |
| `structure` | 434 | 82% | 14 s |
| `hierarchical` | 434 | 82% | 13 s |
| `semantic` | 1,969 | 73% | 69 s |

Here the default is good enough, and the slowest method is not the best. That is why you measure.

To use another strategy, choose it per file on the Data page.

## 6. Your own project

1. Put your files in `data/<name>/` ([formats](../data/README.md)). Git ignores them.
2. Scan and build it on the Data page. Set files you do not need to *Leave out*.
3. Tables with codes? Add a `glossary.md` next to them, in plain words, for example `status P = pending`.
4. Ask five real questions and check the sources.
5. Write 20 questions with known answers and measure. Then tune, one change at a time.
6. Several projects together: Data → **Search several projects together**.

Still not good enough? Try a [larger model](SETUP_OPTIONS.md#c-linux-server-with-an-nvidia-gpu).
[Fine-tuning](../fine_tuning/README.md) comes last.
