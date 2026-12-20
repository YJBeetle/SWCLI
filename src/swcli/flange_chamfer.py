"""Limits for the observed R15 flange with a driven square grid and two cross bores."""
import math

TARGET = "flanged-hub-outer-rim"
# Native single-body mass properties, not the analytic approximation to the
# transverse cuts. Only the R15 -> R13 setback has an exact removal formula.
STOCK_VOLUME_MM3 = 4337.145311
REMOVAL_MM3 = 4 * math.pi * (15 - 2 / 3)
REMOVAL_TOLERANCE_MM3 = 1e-4
