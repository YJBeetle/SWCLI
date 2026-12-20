"""Shared limits for the single verified 16 mm cross-drilled hub."""
import math

TARGET = "cross-drilled-hub-outer-rim"
# Native mass-property repeatability for this particular stock, not a
# theoretical volume or a tolerance for arbitrary intersecting cylinders.
STOCK_VOLUME_MM3 = 1810.7949771507087
# Pappus: area of the removed 2 x 2 triangle times its centroid travel.
REMOVAL_MM3 = 2 * (2 * math.pi * (8 - 2 / 3))
REMOVAL_TOLERANCE_MM3 = 1e-4
