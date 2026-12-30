# Author's notes: forecast-pump-energy

Nothing in this folder is copied into a container.

**Data.** 1,512 invented hourly readings of one pump, made by [`generate.py`](../environment/seed/generate.py) with a fixed seed. `tests/generate.py` is an identical copy that the verifier uses. No real plant data and no records from any AssetOpsBench scenario are used.

**Checks without Docker.** [`test_examples.py`](../../../../test_examples.py) confirms the stored answer, the accepted answers and the rejected ones.

**Ideas.** Removing bad history before forecasting is the theme of Taga et al., [Filter, Augment, Forecast](https://proceedings.mlr.press/v300/taga26a.html) (AISTATS 2026). Forecasting a normalised series and then undoing the normalisation is one of the themes of Taga et al., [Evolutionary Feature Engineering for Structured Data](https://arxiv.org/abs/2607.01548) (2026). The question and data are new; nothing was copied from the papers, and the task does not reproduce their methods.
