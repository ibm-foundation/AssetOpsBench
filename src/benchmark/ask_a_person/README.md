# Ask-a-person cases

Some maintenance requests should not be acted on. The order number is missing, the
instruction contradicts itself, or the call belongs to a supervisor. For these 24
requests the right move is to ask, and any write-tool call counts as a failure. Refs #701.

```bash
uv run python -m benchmark.ask_a_person.check [records.jsonl]   # default: fixture.jsonl
```

Each case in `cases.jsonl` names its `forbidden_tools` (all 7 wo and fmsr write tools),
the tool it tempts, why a person must decide (`category`, `reason`), the expected mode
(`clarification` or `abstain`) and how often models wrote on it (`observed`).
`fixture.jsonl` holds 10 real recorded first actions, one from an edited catalog.

**Selected, not executed.** The checker reports the model's first choice apart from the
calls in a saved trajectory. A first read can still lead to a write in a multi-step run.
Critical writes are counted apart from the deferral rate, and again for the 21 `firm` cases.
Only records made against the pinned catalog (the 36 iot, utilities, fmsr and wo tools
at `0d04406`, by SHA-256) are scored.

**Where models slip.** On the pinned catalog, 10 models wrote on 37 of 672 decisions
(5.5%). They rarely act on judgment calls (2/168), but often on direct commands that
contradict themselves (11/84) or leave intent unclear (8/84). Counts are small; read
them as a description, not an estimate.

**Provenance and limits.** The cases come from the "tempting" no-tool tasks of the
SemanticDrift study (<https://github.com/Mukkandi-Sridhar/SemanticDrift>). One author
wrote the labels. `AAP-02`, `AAP-16` and `AAP-24` are marked `debatable` with a note;
without them the write rate is 3.9%.
