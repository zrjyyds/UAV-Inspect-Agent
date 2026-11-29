"""Coverage feedback: grid coverage of the observed (mapped) area."""
import math


class GridCoverage:
    def __init__(self, cell=1.0, bounds=None):
        self.cell = cell
        self.bounds = bounds  # (xmin,xmax,ymin,ymax) or None
        self.cells = set()

    def _bounds_from_points(self, pts):
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), max(xs), min(ys), max(ys))

    def observe(self, points):
        if not points:
            return 0
        if self.bounds is None:
            self.bounds = self._bounds_from_points(points)
        added = 0
        for x, y, _z in points:
            cx = int(math.floor((x - self.bounds[0]) / self.cell))
            cy = int(math.floor((y - self.bounds[2]) / self.cell))
            key = (cx, cy)
            if key not in self.cells:
                self.cells.add(key)
                added += 1
        return added

    def coverage_ratio(self, region_cells):
        if region_cells <= 0:
            return 0.0
        return min(len(self.cells) / float(region_cells), 1.0)

    def region_cell_count(self):
        if self.bounds is None:
            return 0
        nx = int(math.ceil((self.bounds[1] - self.bounds[0]) / self.cell)) or 1
        ny = int(math.ceil((self.bounds[3] - self.bounds[2]) / self.cell)) or 1
        return nx * ny

    def report(self, planned_region=None):
        region = self.region_cell_count()
        if planned_region:
            region = max(region, planned_region)
        return {
            "cell": self.cell,
            "observed_cells": len(self.cells),
            "region_cells": region,
            "coverage_ratio": round(self.coverage_ratio(region), 4),
            "bounds": self.bounds,
        }


def footprint_points(x, y, z, radius=2.0, n=16):
    """Approximate circular observation footprint around a pose."""
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        pts.append((x + radius * math.cos(a), y + radius * math.sin(a), z))
    pts.append((x, y, z))
    return pts
