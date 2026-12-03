"""Small math toolkit: easing, interpolation, rotations and a pinhole camera.

Conventions
-----------
* World space is right-handed, +y is up.
* A camera placed on +z looking at the origin sees +x to the right.
* Pixel buffers are indexed ``img[y, x]`` with y growing downward.
* ``aspect`` everywhere means *pixel* width / pixel height of the buffer
  (Frame.aspect).  It is 1.0 for the default 2x4 supersampling.
"""
from __future__ import annotations

import math

import numpy as np

TAU = 2.0 * math.pi
F32 = np.float32


# ----------------------------------------------------------------- scalar-ish
def clamp(x, lo=0.0, hi=1.0):
    return np.clip(x, lo, hi)


def lerp(a, b, t):
    return a + (b - a) * t


def fract(x):
    return x - np.floor(x)


def smoothstep(e0, e1, x):
    t = np.clip((np.asarray(x, dtype=np.float32) - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def smootherstep(e0, e1, x):
    t = np.clip((np.asarray(x, dtype=np.float32) - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def remap(x, a, b, c=0.0, d=1.0, clip=True):
    t = (np.asarray(x, dtype=np.float32) - a) / (b - a)
    if clip:
        t = np.clip(t, 0.0, 1.0)
    return c + (d - c) * t


def ease_in_out(t):
    """Cubic ease in/out on [0, 1]."""
    t = np.clip(t, 0.0, 1.0)
    return np.where(t < 0.5, 4 * t * t * t, 1 - (-2 * t + 2) ** 3 / 2)


def ease_out_cubic(t):
    t = np.clip(t, 0.0, 1.0)
    return 1 - (1 - t) ** 3


def ease_in_cubic(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * t


def ease_out_expo(t):
    t = np.clip(t, 0.0, 1.0)
    return np.where(t >= 1.0, 1.0, 1 - 2.0 ** (-10 * t))


def ease_in_expo(t):
    t = np.clip(t, 0.0, 1.0)
    return np.where(t <= 0.0, 0.0, 2.0 ** (10 * t - 10))


def ease_out_back(t, s=1.70158):
    t = np.clip(t, 0.0, 1.0) - 1
    return t * t * ((s + 1) * t + s) + 1


def ease_out_elastic(t):
    t = np.clip(t, 0.0, 1.0)
    c4 = TAU / 3
    return np.where(
        t <= 0, 0.0, np.where(t >= 1, 1.0, 2.0 ** (-10 * t) * np.sin((t * 10 - 0.75) * c4) + 1)
    )


def envelope(t, t0, t1, fade_in=0.5, fade_out=0.5):
    """1 inside [t0, t1] with smooth ramps of the given lengths, else 0."""
    a = smoothstep(t0, t0 + max(fade_in, 1e-6), t)
    b = 1.0 - smoothstep(t1 - max(fade_out, 1e-6), t1, t)
    return a * b


def tri(x):
    """Triangle wave with period 1 in [0, 1]."""
    f = fract(x)
    return 1.0 - np.abs(2.0 * f - 1.0)


def hash01(*vals):
    """Deterministic pseudo-random float in [0, 1) from python numbers."""
    h = 0x811C9DC5
    for v in vals:
        for b in repr(v).encode():
            h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    h ^= h >> 15
    h = (h * 0x2C1B3C6D) & 0xFFFFFFFF
    h ^= h >> 12
    return (h & 0xFFFFFF) / float(0x1000000)


# -------------------------------------------------------------------- vectors
def normalize(v, axis=-1, eps=1e-12):
    v = np.asarray(v, dtype=np.float32)
    n = np.sqrt((v * v).sum(axis=axis, keepdims=True))
    return v / np.maximum(n, eps)


def length(v, axis=-1):
    v = np.asarray(v, dtype=np.float32)
    return np.sqrt((v * v).sum(axis=axis))


def dot(a, b, axis=-1):
    return (a * b).sum(axis=axis)


def rot_x(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=F32)


def rot_y(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=F32)


def rot_z(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=F32)


def rot_axis(axis, a):
    """Rotation matrix about an arbitrary axis (Rodrigues)."""
    x, y, z = normalize(np.asarray(axis, dtype=F32))
    c, s = math.cos(a), math.sin(a)
    C = 1 - c
    return np.array(
        [
            [c + x * x * C, x * y * C - z * s, x * z * C + y * s],
            [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
            [z * x * C - y * s, z * y * C + x * s, c + z * z * C],
        ],
        dtype=F32,
    )


def euler(yaw=0.0, pitch=0.0, roll=0.0):
    """R = Ry(yaw) @ Rx(pitch) @ Rz(roll)."""
    return rot_y(yaw) @ rot_x(pitch) @ rot_z(roll)


# --------------------------------------------------------------------- camera
class Camera:
    """Pinhole camera.  ``fov`` is the vertical field of view in degrees."""

    def __init__(self, eye=(0.0, 0.0, 5.0), target=(0.0, 0.0, 0.0), up=(0.0, 1.0, 0.0), fov=45.0):
        self.fov = float(fov)
        self.look_at(eye, target, up)

    def look_at(self, eye, target=(0.0, 0.0, 0.0), up=(0.0, 1.0, 0.0)):
        eye = np.asarray(eye, dtype=F32)
        target = np.asarray(target, dtype=F32)
        f = normalize(target - eye)
        r = np.cross(f, np.asarray(up, dtype=F32))
        if float(np.linalg.norm(r)) < 1e-6:  # looking straight up/down
            r = np.cross(f, np.array([0.0, 0.0, 1.0], dtype=F32))
        r = normalize(r)
        u = np.cross(r, f)
        self.eye = eye
        self.right, self.up, self.forward = r.astype(F32), u.astype(F32), f.astype(F32)
        self.R = np.stack([self.right, self.up, self.forward]).astype(F32)  # world -> cam
        return self

    def focal(self, h):
        return 0.5 * h / math.tan(math.radians(self.fov) * 0.5)

    def to_camera(self, P):
        return (np.asarray(P, dtype=F32) - self.eye) @ self.R.T

    def project(self, P, w, h, aspect=1.0, near=0.05):
        """World points (N,3) -> (x_px, y_px, depth, visible_mask)."""
        C = self.to_camera(P)
        z = C[:, 2]
        vis = z > near
        zi = 1.0 / np.where(vis, z, 1.0)
        f = self.focal(h)
        x = 0.5 * w + C[:, 0] * zi * (f / aspect)
        y = 0.5 * h - C[:, 1] * zi * f
        return x.astype(F32), y.astype(F32), z.astype(F32), vis

    def rays(self, w, h, aspect=1.0):
        """Primary rays for a w x h buffer -> (origin (3,), dirs (h*w, 3))."""
        f = self.focal(h)
        xs = (np.arange(w, dtype=F32) + 0.5 - 0.5 * w) * (aspect / f)
        ys = -(np.arange(h, dtype=F32) + 0.5 - 0.5 * h) / f
        d = (
            xs[None, :, None] * self.right[None, None, :]
            + ys[:, None, None] * self.up[None, None, :]
            + self.forward[None, None, :]
        )
        d = d.reshape(-1, 3)
        return self.eye.copy(), normalize(d)


def orbit_eye(target, radius, yaw, pitch):
    """Eye position orbiting ``target`` (yaw around +y, pitch up from horizon)."""
    cp = math.cos(pitch)
    return np.asarray(target, dtype=F32) + radius * np.array(
        [math.sin(yaw) * cp, math.sin(pitch), math.cos(yaw) * cp], dtype=F32
    )
