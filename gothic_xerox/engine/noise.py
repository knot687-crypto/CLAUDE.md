"""Vectorised procedural noise (numpy only).

All functions accept numpy arrays (any shape) or scalars and return float32
arrays of the broadcast shape.  Integer hashing uses wrapping uint32
arithmetic so results are deterministic across platforms.
"""
from __future__ import annotations

import numpy as np

_U = np.uint32


def _u32(a):
    return np.asarray(a).astype(np.int64).astype(np.uint32)


def hash2(ix, iy, seed=0):
    """uint32 hash of integer lattice coordinates."""
    with np.errstate(over="ignore"):
        return _hash2(ix, iy, seed)


def _hash2(ix, iy, seed):
    h = _u32(ix) * _U(0x8DA6B343) ^ _u32(iy) * _U(0xD8163841) ^ _U((seed * 0x9E3779B1) & 0xFFFFFFFF)
    h ^= h >> _U(15)
    h *= _U(0x2C1B3C6D)
    h ^= h >> _U(12)
    h *= _U(0x297A2D39)
    h ^= h >> _U(15)
    return h


def hash3(ix, iy, iz, seed=0):
    with np.errstate(over="ignore"):
        return _hash3(ix, iy, iz, seed)


def _hash3(ix, iy, iz, seed):
    h = (
        _u32(ix) * _U(0x8DA6B343)
        ^ _u32(iy) * _U(0xD8163841)
        ^ _u32(iz) * _U(0xCB1AB31F)
        ^ _U((seed * 0x9E3779B1) & 0xFFFFFFFF)
    )
    h ^= h >> _U(15)
    h *= _U(0x2C1B3C6D)
    h ^= h >> _U(12)
    h *= _U(0x297A2D39)
    h ^= h >> _U(15)
    return h


def rand2(ix, iy, seed=0):
    """Uniform [0,1) float per integer lattice point."""
    return (hash2(ix, iy, seed) >> _U(8)).astype(np.float32) * np.float32(1.0 / 16777216.0)


def rand3(ix, iy, iz, seed=0):
    return (hash3(ix, iy, iz, seed) >> _U(8)).astype(np.float32) * np.float32(1.0 / 16777216.0)


def _fade(t):
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


_G2 = np.array(
    [[1, 0], [-1, 0], [0, 1], [0, -1], [0.7071, 0.7071], [-0.7071, 0.7071], [0.7071, -0.7071], [-0.7071, -0.7071]],
    dtype=np.float32,
)
_G3 = np.array(
    [
        [1, 1, 0], [-1, 1, 0], [1, -1, 0], [-1, -1, 0],
        [1, 0, 1], [-1, 0, 1], [1, 0, -1], [-1, 0, -1],
        [0, 1, 1], [0, -1, 1], [0, 1, -1], [0, -1, -1],
        [1, 1, 0], [-1, 1, 0], [0, -1, 1], [0, -1, -1],
    ],
    dtype=np.float32,
)


def perlin2(x, y, seed=0):
    """2D gradient noise, roughly in [-1, 1]."""
    x = np.asarray(x, dtype=np.float32)
    y = np.asarray(y, dtype=np.float32)
    x0 = np.floor(x)
    y0 = np.floor(y)
    fx = x - x0
    fy = y - y0
    ix = x0.astype(np.int64)
    iy = y0.astype(np.int64)
    u = _fade(fx)
    v = _fade(fy)

    def g(ox, oy):
        h = hash2(ix + ox, iy + oy, seed) & _U(7)
        gv = _G2[h]
        return gv[..., 0] * (fx - ox) + gv[..., 1] * (fy - oy)

    n00 = g(0, 0)
    n10 = g(1, 0)
    n01 = g(0, 1)
    n11 = g(1, 1)
    a = n00 + (n10 - n00) * u
    b = n01 + (n11 - n01) * u
    return ((a + (b - a) * v) * 1.414).astype(np.float32)


def perlin3(x, y, z, seed=0):
    """3D gradient noise, roughly in [-1, 1]."""
    x = np.asarray(x, dtype=np.float32)
    y = np.asarray(y, dtype=np.float32)
    z = np.asarray(z, dtype=np.float32)
    x0, y0, z0 = np.floor(x), np.floor(y), np.floor(z)
    fx, fy, fz = x - x0, y - y0, z - z0
    ix, iy, iz = x0.astype(np.int64), y0.astype(np.int64), z0.astype(np.int64)
    u, v, w = _fade(fx), _fade(fy), _fade(fz)

    def g(ox, oy, oz):
        h = hash3(ix + ox, iy + oy, iz + oz, seed) & _U(15)
        gv = _G3[h]
        return gv[..., 0] * (fx - ox) + gv[..., 1] * (fy - oy) + gv[..., 2] * (fz - oz)

    x00 = g(0, 0, 0) + (g(1, 0, 0) - g(0, 0, 0)) * u
    x10 = g(0, 1, 0) + (g(1, 1, 0) - g(0, 1, 0)) * u
    x01 = g(0, 0, 1) + (g(1, 0, 1) - g(0, 0, 1)) * u
    x11 = g(0, 1, 1) + (g(1, 1, 1) - g(0, 1, 1)) * u
    y0_ = x00 + (x10 - x00) * v
    y1_ = x01 + (x11 - x01) * v
    return ((y0_ + (y1_ - y0_) * w) * 1.1).astype(np.float32)


def value2(x, y, seed=0):
    """Smooth value noise in [0, 1]."""
    x = np.asarray(x, dtype=np.float32)
    y = np.asarray(y, dtype=np.float32)
    x0 = np.floor(x)
    y0 = np.floor(y)
    ix = x0.astype(np.int64)
    iy = y0.astype(np.int64)
    u = _fade(x - x0)
    v = _fade(y - y0)
    a = rand2(ix, iy, seed)
    b = rand2(ix + 1, iy, seed)
    c = rand2(ix, iy + 1, seed)
    d = rand2(ix + 1, iy + 1, seed)
    return (a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v).astype(np.float32)


def value1(x, seed=0):
    """Smooth 1D value noise in [0, 1] (handy for flicker / wobble)."""
    x = np.asarray(x, dtype=np.float32)
    x0 = np.floor(x)
    ix = x0.astype(np.int64)
    u = _fade(x - x0)
    a = rand2(ix, 0, seed)
    b = rand2(ix + 1, 0, seed)
    return (a + (b - a) * u).astype(np.float32)


def fbm2(x, y, octaves=4, lacunarity=2.0, gain=0.5, seed=0):
    """Fractal sum of perlin2, roughly in [-1, 1]."""
    x = np.asarray(x, dtype=np.float32)
    y = np.asarray(y, dtype=np.float32)
    total = np.zeros(np.broadcast(x, y).shape, dtype=np.float32)
    amp, freq, norm = 1.0, 1.0, 0.0
    for o in range(octaves):
        total += amp * perlin2(x * freq, y * freq, seed + o * 131)
        norm += amp
        amp *= gain
        freq *= lacunarity
    return total / norm


def fbm3(x, y, z, octaves=4, lacunarity=2.0, gain=0.5, seed=0):
    x = np.asarray(x, dtype=np.float32)
    y = np.asarray(y, dtype=np.float32)
    z = np.asarray(z, dtype=np.float32)
    total = np.zeros(np.broadcast(x, y, z).shape, dtype=np.float32)
    amp, freq, norm = 1.0, 1.0, 0.0
    for o in range(octaves):
        total += amp * perlin3(x * freq, y * freq, z * freq, seed + o * 131)
        norm += amp
        amp *= gain
        freq *= lacunarity
    return total / norm


def ridged2(x, y, octaves=4, lacunarity=2.0, gain=0.5, seed=0):
    """Ridged multifractal-ish noise in [0, 1] (veins, cracks, lightning)."""
    x = np.asarray(x, dtype=np.float32)
    y = np.asarray(y, dtype=np.float32)
    total = np.zeros(np.broadcast(x, y).shape, dtype=np.float32)
    amp, freq, norm = 1.0, 1.0, 0.0
    for o in range(octaves):
        n = 1.0 - np.abs(perlin2(x * freq, y * freq, seed + o * 71))
        total += amp * n * n
        norm += amp
        amp *= gain
        freq *= lacunarity
    return total / norm


def worley2(x, y, seed=0, jitter=1.0):
    """Cellular noise.  Returns (F1, F2, cell_id) where cell_id is a uint32 hash."""
    x = np.asarray(x, dtype=np.float32)
    y = np.asarray(y, dtype=np.float32)
    shape = np.broadcast(x, y).shape
    x = np.broadcast_to(x, shape)
    y = np.broadcast_to(y, shape)
    ix = np.floor(x).astype(np.int64)
    iy = np.floor(y).astype(np.int64)
    f1 = np.full(shape, 9.0, dtype=np.float32)
    f2 = np.full(shape, 9.0, dtype=np.float32)
    cid = np.zeros(shape, dtype=np.uint32)
    for oy in (-1, 0, 1):
        for ox in (-1, 0, 1):
            cx = ix + ox
            cy = iy + oy
            h = hash2(cx, cy, seed)
            px = cx + 0.5 + jitter * (((h & _U(0xFFFF)).astype(np.float32) / 65535.0) - 0.5)
            py = cy + 0.5 + jitter * (((h >> _U(16)).astype(np.float32) / 65535.0) - 0.5)
            d = np.sqrt((px - x) ** 2 + (py - y) ** 2).astype(np.float32)
            closer = d < f1
            f2 = np.where(closer, f1, np.minimum(f2, d))
            cid = np.where(closer, h, cid)
            f1 = np.where(closer, d, f1)
    return f1, f2, cid


def curl2(x, y, t=0.0, scale=1.0, seed=0, eps=0.01):
    """Divergence-free 2D flow field from the curl of perlin3(x, y, t)."""
    x = np.asarray(x, dtype=np.float32) * scale
    y = np.asarray(y, dtype=np.float32) * scale
    n1 = perlin3(x, y + eps, t, seed)
    n2 = perlin3(x, y - eps, t, seed)
    n3 = perlin3(x + eps, y, t, seed)
    n4 = perlin3(x - eps, y, t, seed)
    vx = (n1 - n2) / (2 * eps)
    vy = -(n3 - n4) / (2 * eps)
    return vx.astype(np.float32), vy.astype(np.float32)
