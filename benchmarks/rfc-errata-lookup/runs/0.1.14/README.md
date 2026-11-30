# Pre-registered run on section-anything 0.1.14 (30 Nov 2026)

The benchmark's first run, kept as it was published: five arms (L, N0, B0, S9, S9g) on trees built by
section-anything 0.1.14 in Free mode, with the targets mapped to those trees. The pre-registration, the pass bars and
the results are described in the benchmark's [README](../../README.md); [`../../runners/`](../../runners/) built the
trees and ran the arms, and [`../../gold/`](../../gold/) made the answer key (`mapping_decisions.json` there holds the
one mapping decided by hand, for the 0.1.14 trees).

```
python score.py              # rescore: standard library only, writes results/; byte for byte on Python 3.12
```

| Path | What |
|---|---|
| `targets.jsonl` | the 1,999 targets, mapped to the 0.1.14 trees (`gold` is a section index in the 0.1.14 tree) |
| `outputs/<arm>.jsonl` | each arm's answer per target, as an index into the 0.1.14 tree |
| `results/` | `tables.txt` and `results.json` from `score.py`; `miss_classes.jsonl`, the 36 misses classed by hand |
| `score.py` | the scorer as published with this run |
| `requirements/` | pip freeze of the 0.1.14 environment (rendering and the model arms: `../../requirements/`) |
