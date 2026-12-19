"""
Baseline detectors for DK-RMM.

What does DK-RMM add over ordinary change and anomaly detection? This package
holds four standard detectors that read exactly what
DK-RMM reads: the 56 v2 indicator values of every assessment, on the same
reading clock (every 20 ticks). They are calibrated on the same healthy runs
by the same rule DK-RMM v2 uses for its thresholds (the largest value seen on
the healthy calibration runs; an alarm is strictly above it), so the
comparison changes the method and nothing else.

- `StaticThreshold`: an alarm whenever any indicator is above its v2
  threshold. No layers, no persistence, no breadth: DK-RMM's thresholds
  without DK-RMM's rules.
- `CUSUM`: a one-sided cumulative-sum chart per indicator on the
  standardised value (Page 1954); the statistic is the largest chart.
- `EWMA`: an exponentially weighted moving-average chart per indicator on the
  standardised value (Roberts 1959); the statistic is the largest chart.
- `IsolationForest`: a multivariate anomaly detector on the standardised
  indicator vector (Liu, Ting and Zhou 2008), scikit-learn's implementation.

Every detector is an observer: it is fed recorded or live readings and never
touches the facility. See docs/baselines.md.
"""

from .detectors import (DETECTORS, CUSUM, EWMA, Detector, IsolationForestDetector,
                        StaticThreshold, build_detectors, feature_names)

__all__ = ["DETECTORS", "CUSUM", "EWMA", "Detector", "IsolationForestDetector",
           "StaticThreshold", "build_detectors", "feature_names"]
