# Author's notes: count-work-orders

Nothing in this folder is copied into a container.

**Data.** 224 invented work orders at two sites, made by [`generate.py`](../environment/seed/generate.py) with a fixed seed. No real plant data and no records from any AssetOpsBench scenario are used.

**Checks without Docker.** [`test_examples.py`](../../../../test_examples.py) confirms the stored answer, the accepted answers and the rejected ones.
