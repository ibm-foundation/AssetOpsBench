# Author's notes: choose-weekend-repairs

Nothing in this folder is copied into a container.

**Data.** 7 invented fans, 7 work orders and 2,352 hourly readings, made by [`generate.py`](../environment/seed/generate.py) with a fixed seed. No real plant data and no records from any AssetOpsBench scenario are used.

**Checks without Docker.** [`test_examples.py`](../../../../test_examples.py) confirms the stored answer, the accepted answers and the rejected ones.

**Ideas.** Loosely based on the theme of turning time-series data into a decision under a limit, in Tire, Zhang, Taga and Oymak, [Covariance-Aware Transformers for Quadratic Programming and Decision Making](https://arxiv.org/abs/2602.14506) (2026). The question and data are new; nothing was copied from the paper.
