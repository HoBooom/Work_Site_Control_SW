"""실시간 3D 지도(ADR 0015): 자세를 아는 손목 카메라의 깊이와 이음선 확률을 복셀에 쌓는다.

팔의 관절 각(운동학)이 카메라 자세를 준다. 시점마다 깊이 픽셀을 세계 점으로 올려 복셀(voxel_mm)에 합치고,
이음선 점수는 시점마다 "이 복셀에 이음선 픽셀이 있었나"(복셀 안 확률의 최댓값)를 내고 그것을 본 시점끼리 평균한다.
복셀(2.5mm)이 화면 속 이음선 폭(1mm 안팎)보다 넓어 픽셀 평균으로는 복셀이 이음선을 지나도 점수가 0.5를 넘기 어렵다.
여러 시점에서 이음선이라고 본 복셀이 지도 위의 이음선이 된다.

가상 장면은 렌더러가 깊이를 준다(depth_source "sim-render"). 실물은 깊이 센서가 없어서 이 자리에 다시점 삼각측량이나
단안 깊이 모델이 들어간다(ADR 0015 남은 것).
"""

from __future__ import annotations

import base64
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
        self.views = 0

    def _key(self, idx: np.ndarray) -> np.ndarray:
        idx = idx + 2**15
        return (idx[:, 0].astype(np.int64) << 32) | (idx[:, 1].astype(np.int64) << 16) | idx[:, 2].astype(np.int64)

    def integrate(self, scene, rgb: np.ndarray, depth: np.ndarray, prob: np.ndarray | None, stride: int = 2) -> int:
        """한 시점을 합친다. 더해진 점 수를 돌려준다"""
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
        self.sum_p[slots] += add_p
        self.sum_c[slots] += add_c
        self.sum_s[slots] += add_s
        self.n[slots] += cnt
        self.nv[slots] += 1
        self.views += 1
        return len(P)

    def arrays(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """점(m), 색(0~255), 이음선 점수(0~1)"""
        if not len(self.n):
            return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros(0)
        n = self.n[:, None]
        return self.sum_p / n, self.sum_c / n, self.sum_s / self.nv

    def seams(self, thr: float = 0.45, bins: int = 30, min_pts: int = 12) -> list[tuple[np.ndarray, float]]:
        """지도 위의 이음선들(세계 m 꺾은선, 신뢰도), 큰 것부터. 점수 높은 복셀을 이웃끼리 묶고(겉보기가 같은 선이
        여러 개일 수 있다: 핀의 밴드 양쪽), 묶음마다 주축으로 펴서 구간 평균을 낸다"""
        P, _, S = self.arrays()
        k = S >= thr
        if k.sum() < min_pts:
            return []
        Q, w = P[k], S[k]
        cell = np.floor(Q / self.voxel).astype(np.int64)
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

    def seam(self, **kw) -> tuple[np.ndarray, float]:
        """가장 큰 이음선 하나. 없으면 (빈 배열, 0)"""
        found = self.seams(**kw)
        return found[0] if found else (np.zeros((0, 3)), 0.0)

    def message(self, to_site, phase: str, views_total: int | None, model_version: str | None,
                max_points: int = 20000) -> dict:
        """계약 map 메시지 몸통(v·ts 빼고). to_site: 세계 m 점들 → 사이트 mm"""
        P, C, S = self.arrays()
        if len(P) > max_points:  # 너무 많으면 고르게 솎는다
            pick = np.linspace(0, len(P) - 1, max_points).astype(int)
            P, C, S = P[pick], C[pick], S[pick]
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
        if views_total:
            body["views_total"] = views_total
        if model_version:
            body["model_version"] = model_version
        found = self.seams()[:4]
        if found:
            body["seams"] = [{"id": f"seam-{i + 1}", "points_mm": [[round(float(v), 1) for v in p] for p in to_site(line)],
                              "confidence": round(conf, 3)} for i, (line, conf) in enumerate(found)]
        return body
