# Acknowledgments

AssetOpsBench builds on ideas from several prior benchmark and evaluation efforts. We acknowledge these works for shaping the design of trajectory-based evaluation, multi-metric reporting, deterministic scoring, and agent benchmark workflows.

## Evaluation and Benchmark Design

Harbor runs each task and invokes its [independent verifier](harbor-runtime.md#task-verification). Rechecking an outcome can require the generated files or persisted database state in addition to the agent trajectory.

The following benchmarks informed this separation of execution and evaluation.

* **SWE-bench: Can Language Models Resolve Real-World GitHub Issues?**
  Carlos E. Jimenez, John Yang, Alexander Wettig, Shunyu Yao, Kexin Pei, Ofir Press, and Karthik Narasimhan.
  SWE-bench motivates task-level evaluation from saved model outputs in realistic software engineering environments.
  https://arxiv.org/abs/2310.06770

* **HELM: Holistic Evaluation of Language Models**
  Percy Liang et al.
  HELM motivates standardized, multi-metric evaluation and transparent reporting across scenarios, models, and metrics.
  https://arxiv.org/abs/2211.09110

* **τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains**
  Shunyu Yao, Noah Shinn, Pedram Razavi, and Karthik Narasimhan.
  τ-bench motivates evaluating tool-using agents through realistic interaction traces and final-state/task-success scoring.
  https://arxiv.org/abs/2406.12045

## Static Structured-Answer Scoring

The [pre-Harbor evaluation pipeline](https://github.com/ibm-foundation/AssetOpsBench/blob/b63a5bc2bd426aedfb0b5e2fd8da6dd0327b2108/docs/evaluation.md) included a `static_json` scorer for saved trajectories. [DeepSynth’s static scorer](https://github.com/agentdeepsynthesis/deepsynth-bench/blob/main/scripts/evaluation/eval_static_score.py) inspired its structured-answer parsing, normalization, flattening, exact and partial matching, and precision, recall and F1 metrics.
