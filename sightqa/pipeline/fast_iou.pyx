# cython: language_level=3
"""Cython-accelerated Intersection-over-Union (IoU) calculation for bounding boxes."""


cpdef double compute_iou_fast(
    double x1, double y1, double w1, double h1,
    double x2, double y2, double w2, double h2,
):
    """Compute IoU between two (x, y, w, h) bounding boxes at C speed."""
    cdef double ax1 = x1
    cdef double ay1 = y1
    cdef double ax2 = x1 + w1
    cdef double ay2 = y1 + h1

    cdef double bx1 = x2
    cdef double by1 = y2
    cdef double bx2 = x2 + w2
    cdef double by2 = y2 + h2

    cdef double inter_x1 = ax1 if ax1 > bx1 else bx1
    cdef double inter_y1 = ay1 if ay1 > by1 else by1
    cdef double inter_x2 = ax2 if ax2 < bx2 else bx2
    cdef double inter_y2 = ay2 if ay2 < by2 else by2

    cdef double inter_w = inter_x2 - inter_x1
    cdef double inter_h = inter_y2 - inter_y1
    if inter_w <= 0.0 or inter_h <= 0.0:
        return 0.0

    cdef double inter_area = inter_w * inter_h
    cdef double union_area = (w1 * h1) + (w2 * h2) - inter_area
    if union_area <= 0.0:
        return 0.0
    return inter_area / union_area
