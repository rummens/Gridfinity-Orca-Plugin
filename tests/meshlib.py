"""Tiny numpy-only mesh toolkit for the bin tests (no shapely/rtree needed).

The plugin emits a set of closed solids whose union is the bin, with coincident
interior faces back to back.  Everything here is therefore defined on the
*oriented surface* (signed volume, signed section area, winding number), where
coincident opposite faces cancel exactly -- no boolean union required.
"""
import numpy as np


def load_stl(path):
    raw = open(path, "rb").read()
    n = int(np.frombuffer(raw, "<u4", 1, 80)[0])
    if 84 + 50 * n == len(raw):                       # binary
        a = np.frombuffer(raw, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), n, 84)
        return a["v"].astype(np.float64)
    import re                                         # ascii (OpenSCAD)
    v = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", raw)
    return np.array(v, dtype=np.float64).reshape(-1, 3, 3)


def normals(t):
    return np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])


def volume(t):
    return float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6)


def bbox(t):
    p = t.reshape(-1, 3)
    return p.min(0), p.max(0)


def unbalanced_edges(t, q=1e-4):
    """Directed edges without a matching reverse edge (0 == watertight, oriented)."""
    p = np.round(t.reshape(-1, 3) / q).astype(np.int64)
    _, idx = np.unique(p, axis=0, return_inverse=True)
    idx = idx.reshape(-1, 3)
    e = np.concatenate([idx[:, [0, 1]], idx[:, [1, 2]], idx[:, [2, 0]]])
    e = e[e[:, 0] != e[:, 1]]                         # collapsed edges
    fwd = e[:, 0].astype(np.int64) * (idx.max() + 1) + e[:, 1]
    rev = e[:, 1].astype(np.int64) * (idx.max() + 1) + e[:, 0]
    fu, fc = np.unique(fwd, return_counts=True)
    ru, rc = np.unique(rev, return_counts=True)
    cnt = dict(zip(ru.tolist(), rc.tolist()))
    return int(sum(1 for k, c in zip(fu.tolist(), fc.tolist()) if cnt.get(k, 0) != c))


def degenerate(t, tol=1e-9):
    return int((np.linalg.norm(normals(t), axis=1) < tol).sum())


def section_segments(t, z):
    """Oriented segments (interior on the left) of the plane z=const. -> (m,2,2)."""
    d = t[:, :, 2] - z
    n = normals(t)
    segs = []
    for k in range(3):                                # k = the lone vertex on its side
        a, b, c = k, (k + 1) % 3, (k + 2) % 3
        m = (np.sign(d[:, b]) == np.sign(d[:, c])) & (np.sign(d[:, a]) != np.sign(d[:, b])) \
            & (d[:, a] != 0) & (d[:, b] != 0) & (d[:, c] != 0)
        if not m.any():
            continue
        A, B, C, dd = t[m, a], t[m, b], t[m, c], d[m]
        P = A + (B - A) * (dd[:, [a]] / (dd[:, [a]] - dd[:, [b]]))
        Q = A + (C - A) * (dd[:, [a]] / (dd[:, [a]] - dd[:, [c]]))
        s = (Q - P)[:, :2]
        left = np.stack([-s[:, 1], s[:, 0]], 1)
        flip = (left * n[m, :2]).sum(1) > 0           # left must point against the outward normal
        P2, Q2 = np.where(flip[:, None], Q, P), np.where(flip[:, None], P, Q)
        segs.append(np.stack([P2[:, :2], Q2[:, :2]], 1))
    return np.concatenate(segs) if segs else np.zeros((0, 2, 2))


def section_area(t, z):
    s = section_segments(t, z)
    return float(0.5 * (s[:, 0, 0] * s[:, 1, 1] - s[:, 1, 0] * s[:, 0, 1]).sum())


def scan_x(t, z, y):
    """Material intervals [(x0,x1),...] along the line (x, y, z)."""
    return scan_segs(section_segments(t, z), y)


def scan_segs(s, y):
    y1, y2 = s[:, 0, 1], s[:, 1, 1]
    m = ((y1 <= y) & (y2 > y)) | ((y2 <= y) & (y1 > y))
    s, y1, y2 = s[m], y1[m], y2[m]
    x = s[:, 0, 0] + (s[:, 1, 0] - s[:, 0, 0]) * (y - y1) / (y2 - y1)
    w = np.where(y2 > y1, -1, 1)                      # +y going segment: interior at -x => exit
    o = np.argsort(x, kind="stable")
    x, w = x[o], w[o]
    out, c, start = [], 0, None
    for xi, wi in zip(x, w):
        prev = c
        c += wi
        if prev <= 0 < c:
            start = xi
        elif prev > 0 >= c and start is not None:
            if xi - start > 1e-6:
                out.append((start, xi))
            start = None
    return out


def winding(t, pts, chunk=256):
    """Generalised winding number at pts (+z ray); 1 inside, 0 outside."""
    n = normals(t)
    keep = np.abs(n[:, 2]) > 1e-12
    t, n = t[keep], n[keep]
    sgn = np.sign(n[:, 2])
    a, b, c = t[:, 0], t[:, 1], t[:, 2]
    d = (b[:, 1] - c[:, 1]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 1] - c[:, 1])
    out = np.zeros(len(pts), int)
    for i in range(0, len(pts), chunk):
        p = pts[i:i + chunk]
        px, py, pz = p[:, 0:1], p[:, 1:2], p[:, 2:3]
        l1 = ((b[:, 1] - c[:, 1]) * (px - c[:, 0]) + (c[:, 0] - b[:, 0]) * (py - c[:, 1])) / d
        l2 = ((c[:, 1] - a[:, 1]) * (px - c[:, 0]) + (a[:, 0] - c[:, 0]) * (py - c[:, 1])) / d
        l3 = 1 - l1 - l2
        hit = (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
        zt = l1 * a[:, 2] + l2 * b[:, 2] + l3 * c[:, 2]
        out[i:i + chunk] = ((hit & (zt > pz)) * sgn).sum(1)
    return out


def exposed_overhang(t, max_deg=45.0, min_z=0.02, off=0.03):
    """Area of outward-facing downward faces steeper than max_deg from vertical
    (i.e. needing support) that sit above the bed.  Returns (area, flat_area)."""
    n = normals(t)
    ln = np.linalg.norm(n, axis=1)
    ok = ln > 1e-12
    nz = np.where(ok, n[:, 2] / np.where(ok, ln, 1), 0)
    cen = t.mean(1)
    lo, hi = t.reshape(-1, 3).min(0), t.reshape(-1, 3).max(0)
    inner = (np.abs(cen[:, 0]) < hi[0] - 0.05) & (np.abs(cen[:, 1]) < hi[1] - 0.05)   # skip the outer seam
    cand = ok & inner & (nz < -np.cos(np.radians(max_deg)) - 1e-3) & (cen[:, 2] > min_z)
    idx = np.where(cand)[0]
    if not len(idx):
        return 0.0, 0.0
    # sample inside each triangle (long fan triangles can span supported and
    # unsupported ground), weight its area by the exposed fraction
    g = np.array([(i + 0.5, j + 0.5) for i in range(6) for j in range(6 - i)]) / 6.0
    bary = np.column_stack([1 - g.sum(1), g[:, 0], g[:, 1]])
    pts = np.einsum("sk,ikd->isd", bary, t[idx]).reshape(-1, 3)
    jit = np.array([1.3e-3, 0.7e-3, 0])               # keep rays off shared edges
    above = winding(t, pts + [0, 0, off] + jit) > 0
    below = winding(t, pts - [0, 0, off] + jit) <= 0
    edge = (np.abs(pts[:, 0]) > hi[0] - 0.05) | (np.abs(pts[:, 1]) > hi[1] - 0.05)   # ray test unreliable on the skin
    frac = ((above & below) & ~edge).reshape(len(idx), -1).mean(1)
    area = 0.5 * ln[idx] * frac
    flat_a = area[nz[idx] < -0.99]
    return float(area.sum()), float(flat_a.sum())



def _subtract(a, b):
    """Parts of intervals a not covered by intervals b."""
    out = []
    for x0, x1 in a:
        cur = x0
        for y0, y1 in sorted(b):
            if y1 <= cur or y0 >= x1:
                continue
            if y0 > cur:
                out.append((cur, y0))
            cur = max(cur, y1)
        if cur < x1:
            out.append((cur, x1))
    return out


def max_bridge_span(t, step=0.2, eps=0.03, min_z=0.02):
    """Widest unsupported flat roof (mm): diameter of the largest disc that fits
    inside "material just above a downward-facing flat level, none just below".
    A 0.5 mm groove under a slab scores 0.5; a 6.5 mm magnet pocket scores 6.5.
    Returns (diameter, z_of_that_level)."""
    from scipy.ndimage import distance_transform_edt
    n = normals(t)
    ln = np.linalg.norm(n, axis=1)
    nz = np.where(ln > 1e-12, n[:, 2] / np.where(ln > 1e-12, ln, 1), 0)
    cen = t.mean(1)
    levels = np.unique(np.round(cen[(nz < -0.99) & (cen[:, 2] > min_z)][:, 2], 2))
    lo, hi = bbox(t)
    xs = np.arange(lo[0], hi[0], step) + step / 2
    ys = np.arange(lo[1], hi[1], step) + step / 2
    best, at = 0.0, None
    for z in levels:
        sa, sb = section_segments(t, z + eps), section_segments(t, z - eps)
        mask = np.zeros((len(ys), len(xs)), bool)
        for r, y in enumerate(ys):
            for a, b in _subtract(scan_segs(sa, float(y) + 1.3e-3), scan_segs(sb, float(y) + 1.3e-3)):
                mask[r, (xs >= a) & (xs <= b)] = True
        if mask.any():
            d = 2 * distance_transform_edt(mask).max() * step
            if d > best:
                best, at = d, float(z)
    return best, at
