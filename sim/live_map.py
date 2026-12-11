"""실시간 3D 지도(ADR 0015): 자세를 아는 손목 카메라의 깊이와 이음선 확률을 복셀에 쌓는다.

팔의 관절 각(운동학)이 카메라 자세를 준다. 시점마다 깊이 픽셀을 세계 점으로 올려 복셀(voxel_mm)에 합치고,
이음선 점수는 시점마다 "이 복셀에 이음선 픽셀이 있었나"(복셀 안 확률의 최댓값)를 내고 그것을 본 시점끼리 평균한다.
복셀(2.5mm)이 화면 속 이음선 폭(1mm 안팎)보다 넓어 픽셀 평균으로는 복셀이 이음선을 지나도 점수가 0.5를 넘기 어렵다.
여러 시점에서 이음선이라고 본 복셀이 지도 위의 이음선이 된다.

작업 중에도 계속 쌓는다(Reality View, ADR 0017): forget<1이면 다시 본 복셀은 옛 값을 그만큼 덜 믿어 지금 모습(용접 비드 등)이
빨리 드러나고, 복셀마다 마지막으로 본 시각을 남겨 웹이 오래된 곳을 옅게 칠한다. 못 본 곳은 비워 둔다(채워 넣지 않는다).

가상 장면은 렌더러가 깊이를 준다(depth_source "sim-render"). 실물은 깊이 센서가 없다. 실제 깊이 모델은 근접 거리에서 크게 틀려서
(ADR 0017 실험 3) 이음선 자리는 깊이 없이 여러 시점 투표(SeamVote)로 찾고, 이 점 구름은 화면용으로만 쓴다.
"""

from __future__ import annotations

import base64
import math
import time
import uuid

import numpy as np


class VoxelMap:
    def __init__(self, voxel_mm: float = 2.5, max_depth: float = 0.45, bounds=None):
        self.voxel = voxel_mm / 1000.0
        self.max_depth = max_depth
        # 세계 좌표(m) 상자: 이 밖은 버린다(먼 바닥·배경)
        self.bounds = np.array(bounds if bounds is not None else [[-0.05, -0.25, -0.002], [0.5, 0.25, 0.3]])
        self.reset()

    def reset(self) -> None:
        self.map_id = "m-" + uuid.uuid4().hex[:8]
        self.keys: dict[int, int] = {}
        self.sum_p = np.zeros((0, 3))
        self.sum_c = np.zeros((0, 3))
        self.sum_s = np.zeros(0)  # 시점별 최댓값의 합
        self.n = np.zeros(0)  # 픽셀 수(점·색 평균용)
        self.nv = np.zeros(0)  # 이 복셀을 본 시점 수(점수 평균용)
        self.last = np.zeros(0)  # 마지막으로 본 시각(epoch s)
        self.views = 0

    def _key(self, idx: np.ndarray) -> np.ndarray:
        idx = idx + 2**15
        return (idx[:, 0].astype(np.int64) << 32) | (idx[:, 1].astype(np.int64) << 16) | idx[:, 2].astype(np.int64)

    def integrate(self, scene, rgb: np.ndarray, depth: np.ndarray, prob: np.ndarray | None, stride: int = 2,
                  forget: float = 1.0, t: float | None = None) -> int:
        """한 시점을 합친다. 더해진 점 수를 돌려준다. forget: 다시 본 복셀의 옛 합에 곱할 값(1이면 끝까지 평균)"""
        h, w = depth.shape
        vs, us = np.mgrid[0:h:stride, 0:w:stride]
        us, vs = us.ravel(), vs.ravel()
        d = depth[vs, us]
        keep = (d > 0.02) & (d < self.max_depth)
        us, vs, d = us[keep], vs[keep], d[keep]
        P = scene.unproject(np.stack([us, vs], 1), d)
        inside = np.all((P >= self.bounds[0]) & (P <= self.bounds[1]), axis=1)
        P, us, vs = P[inside], us[inside], vs[inside]
        if not len(P):
            return 0
        C = rgb[vs, us].astype(np.float64)
        S = prob[vs, us].astype(np.float64) if prob is not None else np.zeros(len(P))
        keys = self._key(np.floor(P / self.voxel).astype(np.int64))
        uniq, inv = np.unique(keys, return_inverse=True)
        add_p = np.zeros((len(uniq), 3))
        add_c = np.zeros((len(uniq), 3))
        add_s = np.zeros(len(uniq))
        cnt = np.bincount(inv, minlength=len(uniq)).astype(np.float64)
        np.add.at(add_p, inv, P)
        np.add.at(add_c, inv, C)
        np.maximum.at(add_s, inv, S)
        slots = np.empty(len(uniq), np.int64)
        new = []
        for i, k in enumerate(uniq.tolist()):
            j = self.keys.get(k)
            if j is None:
                j = len(self.keys)
                self.keys[k] = j
                new.append(i)
            slots[i] = j
        if new:
            grow = len(self.keys) - len(self.n)
            self.sum_p = np.vstack([self.sum_p, np.zeros((grow, 3))])
            self.sum_c = np.vstack([self.sum_c, np.zeros((grow, 3))])
            self.sum_s = np.concatenate([self.sum_s, np.zeros(grow)])
            self.n = np.concatenate([self.n, np.zeros(grow)])
            self.nv = np.concatenate([self.nv, np.zeros(grow)])
            self.last = np.concatenate([self.last, np.zeros(grow)])
        if forget < 1.0:
            for arr in (self.sum_p, self.sum_c):
                arr[slots] *= forget
            for arr in (self.sum_s, self.n, self.nv):
                arr[slots] *= forget
        self.sum_p[slots] += add_p
        self.sum_c[slots] += add_c
        self.sum_s[slots] += add_s
        self.n[slots] += cnt
        self.nv[slots] += 1
        self.last[slots] = time.time() if t is None else t
        self.views += 1
        return len(P)

    def arrays(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """점(m), 색(0~255), 이음선 점수(0~1)"""
        if not len(self.n):
            return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros(0)
        n = self.n[:, None]
        return self.sum_p / n, self.sum_c / n, self.sum_s / self.nv

    def seams(self, thr: float = 0.45, bins: int = 30, min_pts: int = 12) -> list[tuple[np.ndarray, float]]:
        """지도 위의 이음선들(세계 m 꺾은선, 신뢰도), 큰 것부터. 점수 thr 넘는 복셀을 묶는다(cluster_seams)"""
        P, _, S = self.arrays()
        k = S >= thr
        return cluster_seams(P[k], S[k], self.voxel, bins, min_pts)

    def seam(self, **kw) -> tuple[np.ndarray, float]:
        """가장 큰 이음선 하나. 없으면 (빈 배열, 0)"""
        found = self.seams(**kw)
        return found[0] if found else (np.zeros((0, 3)), 0.0)

    def message(self, to_site, phase: str, views_total: int | None, model_version: str | None,
                max_points: int = 20000, camera: dict | None = None, ages: bool = False, now: float | None = None,
                seams: list[tuple[np.ndarray, float]] | None = None) -> dict:
        """계약 map 메시지 몸통(v·ts 빼고). to_site: 세계 m 점들 → 사이트 mm.
        camera: 이미 사이트 좌표로 바꾼 {position_mm, orientation_xyzw, fov_deg}. ages: 점마다 마지막으로 본 뒤 지난 초(age_s).
        seams: 다른 곳(SeamVote)에서 찾은 이음선을 넣을 때. 없으면 이 지도의 점수로 찾는다"""
        P, C, S = self.arrays()
        A = (now if now is not None else time.time()) - self.last if len(self.last) else np.zeros(0)
        if len(P) > max_points:  # 너무 많으면 고르게 솎는다
            pick = np.linspace(0, len(P) - 1, max_points).astype(int)
            P, C, S, A = P[pick], C[pick], S[pick], A[pick]
        mm = np.round(to_site(P)).astype("<i2") if len(P) else np.zeros((0, 3), "<i2")
        body = {
            "map_id": self.map_id,
            "phase": phase,
            "views": self.views,
            "voxel_mm": round(self.voxel * 1000, 3),
            "count": int(len(P)),
            "points": base64.b64encode(mm.tobytes()).decode(),
            "colors": base64.b64encode(np.clip(C, 0, 255).astype(np.uint8).tobytes()).decode(),
            "seam_score": base64.b64encode(np.clip(S * 255, 0, 255).astype(np.uint8).tobytes()).decode(),
            "depth_source": "sim-render",
        }
        if ages:
            body["age_s"] = base64.b64encode(np.clip(np.round(A), 0, 255).astype(np.uint8).tobytes()).decode()
        if camera:
            body["camera"] = camera
        if views_total:
            body["views_total"] = views_total
        if model_version:
            body["model_version"] = model_version
        found = (self.seams() if seams is None else seams)[:4]
        if found:
            body["seams"] = [{"id": f"seam-{i + 1}", "points_mm": [[round(float(v), 1) for v in p] for p in to_site(line)],
                              "confidence": round(conf, 3)} for i, (line, conf) in enumerate(found)]
        return body


def cluster_seams(Q: np.ndarray, w: np.ndarray, voxel: float, bins: int = 30, min_pts: int = 12) -> list[tuple[np.ndarray, float]]:
    """이음선 점수가 높은 점들(Q, 점수 w)을 이웃끼리 묶고(겉보기가 같은 선이 여러 개일 수 있다: 핀의 밴드 양쪽),
    묶음마다 주축으로 펴서 구간 평균을 낸 꺾은선과 신뢰도(묶음 점수 평균). 큰 묶음부터"""
    if len(Q) < min_pts:
        return []
    cell = np.floor(Q / voxel).astype(np.int64)
    index = {tuple(c): i for i, c in enumerate(cell)}
    label = -np.ones(len(Q), np.int64)
    offs = [(dx, dy, dz) for dx in range(-2, 3) for dy in range(-2, 3) for dz in range(-2, 3)]
    groups = []
    for i in range(len(Q)):
        if label[i] >= 0:
            continue
        label[i] = len(groups)
        stack, members = [i], []
        while stack:
            j = stack.pop()
            members.append(j)
            cx, cy, cz = cell[j]
            for dx, dy, dz in offs:
                n = index.get((cx + dx, cy + dy, cz + dz))
                if n is not None and label[n] < 0:
                    label[n] = len(groups)
                    stack.append(n)
        groups.append(members)
    out = []
    for g in sorted(groups, key=len, reverse=True):
        if len(g) < min_pts:
            break
        G, gw = Q[g], w[g]
        c = (G * gw[:, None]).sum(0) / gw.sum()
        _, evecs = np.linalg.eigh(np.cov((G - c).T, aweights=gw))
        axis = evecs[:, 2]
        if axis[0] < 0:
            axis = -axis
        s = (G - c) @ axis
        edges = np.linspace(s.min(), s.max(), bins + 1)
        line = [np.average(G[(s >= a) & (s <= b)], axis=0, weights=gw[(s >= a) & (s <= b)])
                for a, b in zip(edges[:-1], edges[1:]) if ((s >= a) & (s <= b)).sum() >= 2]
        if len(line) >= 2:
            out.append((np.array(line), float(np.clip(gw.mean(), 0, 1))))
    return out


def grow_max(prob: np.ndarray, r: int) -> np.ndarray:
    """최댓값 필터(정사각 2r+1): 자세가 조금 틀려도 가는 이음선 띠에 걸리게"""
    if r <= 0:
        return prob
    out = prob.copy()
    h, w = prob.shape
    P = np.pad(prob, r, mode="edge")
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            np.maximum(out, P[r + dy:r + dy + h, r + dx:r + dx + w], out=out)
    return out


class SeamVote:
    """깊이 없이 이음선 자리를 찾는 지도(ADR 0017 결정 1, sim/docs/map-experiments.md 3.8절).

    작업판 위 상자를 voxel 칸으로 나눠 두고, 시점마다 모든 칸을 그 사진에 비춰(믿는 카메라 자세) 이음선 확률을 더한다.
    여러 방향에서 본 사진이 모두 이음선이라고 하는 칸이 이음선이다. 깊이가 필요 없어 실물의 단안 깊이 모델 오차를 타지 않고,
    대신 카메라 자세(핸드-아이 보정) 정밀도를 그대로 탄다. 점 구름(화면용)은 VoxelMap이 따로 쌓는다.
    forget<1이면 다시 본 칸의 옛 합을 그만큼 줄인다(작업 중 지도). 칸마다 본 시점 수(nseen)는 줄이지 않는다.
    """

    def __init__(self, bounds, voxel_mm: float = 2.5, grow_px: int = 2, rel: float = 0.7, min_views: int = 4,
                 near: float = 0.03, far: float = 0.45):
        self.voxel = voxel_mm / 1000.0
        self.bounds = np.array(bounds, float)
        self.grow_px, self.rel, self.min_views, self.near, self.far = grow_px, rel, min_views, near, far
        axes = [np.arange(self.bounds[0, i] + self.voxel / 2, self.bounds[1, i], self.voxel) for i in range(3)]
        self.P = np.stack(np.meshgrid(*axes, indexing="ij"), -1).reshape(-1, 3)
        self.reset()

    def reset(self) -> None:
        self.total = np.zeros(len(self.P), np.float32)
        self.count = np.zeros(len(self.P), np.float32)
        self.nseen = np.zeros(len(self.P), np.int32)
        self.views = 0

    def add(self, scene, prob: np.ndarray, forget: float = 1.0) -> int:
        """한 시점을 더한다. scene.project(P) → (픽셀, 카메라 앞 거리)는 믿는 자세로 계산한다. 이번에 본 칸 수를 돌려준다"""
        if prob is None:
            return 0
        prob = grow_max(prob.astype(np.float32), self.grow_px)
        h, w = prob.shape
        uv, z = scene.project(self.P)
        ok = (z > self.near) & (z < self.far)
        u = np.zeros(len(self.P), np.int64)
        v = np.zeros(len(self.P), np.int64)
        u[ok] = np.round(uv[ok, 0])
        v[ok] = np.round(uv[ok, 1])
        ok &= (u >= 0) & (u < w) & (v >= 0) & (v < h)
        if forget < 1.0:
            self.total[ok] *= forget
            self.count[ok] *= forget
        self.total[ok] += prob[v[ok], u[ok]]
        self.count[ok] += 1
        self.nseen[ok] += 1
        self.views += 1
        return int(ok.sum())

    def score(self) -> np.ndarray:
        return np.where(self.nseen >= self.min_views, self.total / np.maximum(self.count, 1e-6), 0.0)

    def seams(self, bins: int = 30, min_pts: int = 12) -> list[tuple[np.ndarray, float]]:
        """투표 점수가 가장 높은 값의 rel배를 넘는 칸을 묶어 이음선들을 낸다(VoxelMap.seams와 같은 묶기)"""
        S = self.score()
        top = float(S.max()) if len(S) else 0.0
        if top < 0.2:  # 아직 이음선이라고 할 만한 칸이 없다
            return []
        k = S >= self.rel * top
        return cluster_seams(self.P[k], S[k], self.voxel, bins, min_pts)

    def seam(self, **kw) -> tuple[np.ndarray, float]:
        found = self.seams(**kw)
        return found[0] if found else (np.zeros((0, 3)), 0.0)


def quat_xyzw(R: np.ndarray) -> list[float]:
    """회전 행렬 → 단위 쿼터니언 [x, y, z, w]"""
    m = R
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        w, x, y, z = 0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        w, x, y, z = (m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        w, x, y, z = (m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        w, x, y, z = (m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s
    q = np.array([x, y, z, w])
    q /= np.linalg.norm(q)
    return [round(float(v), 6) for v in q]
