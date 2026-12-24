"""Trusted table of the estimator classes a TSFM model card may name.

This module is code, not catalogue data. A catalogue selects an adapter by class path; it
cannot add one, change how its weights are bound, or name anything that is not listed here.
Operators can extend the list with TSFM_EXTRA_ESTIMATOR_CLASSES (comma-separated exact paths).

It uses the standard library only, so the CouchDB loader can validate a catalogue without
importing sktime, Torch or the TSFM server.
"""

from __future__ import annotations

import os
from typing import Dict, FrozenSet, NamedTuple, Tuple

# How a provisioned checkpoint reaches the constructor:
#   snapshot  path_param is replaced by the local snapshot directory of the pinned revision
#   file      path_param is replaced by one named file inside that snapshot
#   hub_ref   the wrapper only accepts a hub id, so the offline cache must hold the pinned
#             revision as that repository's `main` ref
SNAPSHOT, FILE, HUB_REF = "snapshot", "file", "hub_ref"


class Checkpoint(NamedTuple):
    path_param: str
    binding: str = SNAPSHOT
    revision_param: str | None = None
    # Constructor parameter that places the model, "config.x" for a key of its config dict. None
    # when the wrapper offers none; FlowState, TSPulse detection, TiRex-2 and Toto-2 pick a GPU themselves.
    device_param: str | None = None


# Classes that load pretrained weights, and the parameter that names them.
CHECKPOINT_ADAPTERS: Dict[str, Checkpoint] = {
    "sktime.forecasting.ttm.TinyTimeMixerForecaster": Checkpoint("model_path", revision_param="revision", device_param="device"),
    "sktime.forecasting.chronos.ChronosForecaster": Checkpoint("model_path", device_param="config.device_map"),
    "sktime.forecasting.chronos2.Chronos2Forecaster": Checkpoint("model_path", device_param="config.device_map"),
    "sktime.forecasting.timesfm2.TimesFM2Forecaster": Checkpoint("model_path", device_param="device_map"),
    "sktime.forecasting.flowstate.FlowStateForecaster": Checkpoint("model_path", revision_param="revision"),
    "sktime.forecasting.tirex2.TiRex2Forecaster": Checkpoint("model_path", revision_param="revision", device_param="device"),
    "sktime.forecasting.toto2.Toto2Forecaster": Checkpoint("model_path", device_param="device"),
    "sktime.forecasting.moirai.MOIRAIForecaster": Checkpoint("checkpoint_path", HUB_REF, device_param="map_location"),
    "sktime.forecasting.moirai2.Moirai2Forecaster": Checkpoint("checkpoint_path", HUB_REF, device_param="map_location"),
    "sktime.detection.tspulse.TSPulseAnomalyDetector": Checkpoint("model_path", revision_param="revision"),
    "servers.tsfm.adapters.forecasting.Chronos3Forecaster": Checkpoint("model_path", device_param="device"),
    "servers.tsfm.adapters.forecasting.PatchTSTFMForecaster": Checkpoint("model_path", device_param="device"),
    "servers.tsfm.adapters.forecasting.TimestralForecaster": Checkpoint("model_path", device_param="device"),
    "servers.tsfm.adapters.detection.TimeRCDDetector": Checkpoint("checkpoint_path", FILE, device_param="device"),
    "servers.tsfm.adapters.embedding.TSPulseEmbedding": Checkpoint("model_path", device_param="device"),
    "servers.tsfm.adapters.embedding.MantisEmbedding": Checkpoint("model_path", device_param="device"),
    "servers.tsfm.adapters.embedding.SaturnEmbedding": Checkpoint("model_path", device_param="device"),
}

# Panel transforms: they turn series into features and need a downstream estimator.
EMBEDDING_CLASSES: FrozenSet[str] = frozenset(
    c for c in CHECKPOINT_ADAPTERS if c.startswith("servers.tsfm.adapters.embedding.")
)

ALLOWED_CLASSES: FrozenSet[str] = frozenset(CHECKPOINT_ADAPTERS) | frozenset({
    "sktime.forecasting.compose.RecursiveTabularRegressionForecaster",
    "sktime.forecasting.timesfm.TimesFMForecaster",
    "sktime.forecasting.kronos.KronosForecaster",
    "sktime.forecasting.momentfm.MomentFMForecaster",
    "sktime.forecasting.timemoe.TimeMoEForecaster",
    "sktime.forecasting.patch_tst.PatchTSTForecaster",
    "sktime.forecasting.patch_tsmixer.PatchTSMixerForecaster",
    "sktime.forecasting.naive.NaiveForecaster",
    "sktime.forecasting.theta.ThetaForecaster",
    "sktime.forecasting.arima.ARIMA",
    "sktime.forecasting.arima.AutoARIMA",
    "sktime.forecasting.conformal.ConformalIntervals",
    "sktime.detection.hampel.HampelDetector",
    "sktime.detection.lof.SubLOF",
    "sktime.detection.adapters._pyod.PyODDetector",
    "sktime.detection.dummy._zero_an.ZeroAnomalies",
    "pyod.models.iforest.IForest",
    "sktime.classification.foundation_models.tspulse.TSPulseClassifier",
    "sklearn.ensemble.RandomForestClassifier",
    "sktime.clustering.k_means.TimeSeriesKMeans",
    "sktime.clustering.k_medoids.TimeSeriesKMedoids",
    "sktime.clustering.dbscan.TimeSeriesDBSCAN",
    "sktime.clustering.kernel_k_means.TimeSeriesKernelKMeans",
    "sktime.clustering.agglomerative.TimeSeriesAgglomerativeClustering",
    # forecasting `transforms` (TransformedTargetForecaster steps) and their nested parts
    "sktime.transformations.series.detrend.Detrender",
    "sktime.transformations.series.detrend.Deseasonalizer",
    "sktime.transformations.series.detrend.ConditionalDeseasonalizer",
    "sktime.transformations.series.difference.Differencer",
    "sktime.transformations.series.boxcox.LogTransformer",
    "sktime.transformations.series.boxcox.BoxCoxTransformer",
    "sktime.transformations.series.exponent.ExponentTransformer",
    "sktime.transformations.series.exponent.SqrtTransformer",
    "sktime.transformations.series.impute.Imputer",
    "sktime.transformations.series.outlier_detection.HampelFilter",
    "sktime.transformations.series.adapt.TabularToSeriesAdaptor",
    "sktime.forecasting.trend.PolynomialTrendForecaster",
    "sktime.forecasting.trend.TrendForecaster",
    "sklearn.preprocessing.StandardScaler",
    "sklearn.preprocessing.MinMaxScaler",
    "sklearn.preprocessing.RobustScaler",
    # run_tabular_recipe transforms
    "sktime.transformations.series.summarize.SummaryTransformer",
    "sktime.transformations.panel.catch22.Catch22",
    "sktime.transformations.panel.rocket.Rocket",
    "sktime.transformations.panel.rocket.MiniRocket",
    "sktime.transformations.panel.rocket.MiniRocketMultivariate",
    # run_tabular_recipe estimators: regression / classification / clustering
    "sklearn.ensemble.RandomForestRegressor",
    "sklearn.ensemble.ExtraTreesRegressor",
    "sklearn.ensemble.GradientBoostingRegressor",
    "sklearn.linear_model.LinearRegression",
    "sklearn.linear_model.Ridge",
    "sklearn.linear_model.Lasso",
    "sklearn.neighbors.KNeighborsRegressor",
    "sklearn.ensemble.ExtraTreesClassifier",
    "sklearn.ensemble.GradientBoostingClassifier",
    "sklearn.linear_model.LogisticRegression",
    "sklearn.neighbors.KNeighborsClassifier",
    "sklearn.cluster.KMeans",
})


def extra_classes() -> FrozenSet[str]:
    """Exact class paths the operator allowed through the environment."""
    raw = os.environ.get("TSFM_EXTRA_ESTIMATOR_CLASSES", "")
    return frozenset(p.strip() for p in raw.split(",") if p.strip())


def is_allowed(path: str) -> bool:
    return path in ALLOWED_CLASSES or path in extra_classes()


def path_params() -> Tuple[str, ...]:
    """Every constructor parameter that can name a checkpoint or an auxiliary model."""
    return tuple(sorted({c.path_param for c in CHECKPOINT_ADAPTERS.values()}
                        | {"checkpoint", "pretrained_model_name_or_path", "repo_id",
                           "tokenizer_path", "transformer_backbone"}))
