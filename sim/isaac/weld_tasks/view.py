"""화면에 바로 띄우기: 손목 카메라 + 옆 카메라 영상에 레이저 점(빨강)과 목표(초록 십자)를 그려 창(tkinter)에 보여 준다.

레이저 점은 장면 속 물체가 아니라 계산한 위치를 그림에 찍은 것이다. 환경 1개(0번)만 그린다.
"""

from __future__ import annotations

import math
import time

import numpy as np
from PIL import Image, ImageDraw

W, H, VFOV = 640, 480, 60.0


def _look_at(eye, at):
    back = eye - at
    back /= np.linalg.norm(back)
    right = np.cross([0.0, 0.0, 1.0], back)
    right /= np.linalg.norm(right)
    return np.stack([right, np.cross(back, right), back], 1)


def _quat_xyzw(R):
    w = math.sqrt(max(0.0, 1 + R[0, 0] + R[1, 1] + R[2, 2])) / 2
    x = math.copysign(math.sqrt(max(0.0, 1 + R[0, 0] - R[1, 1] - R[2, 2])) / 2, R[2, 1] - R[1, 2])
    y = math.copysign(math.sqrt(max(0.0, 1 - R[0, 0] + R[1, 1] - R[2, 2])) / 2, R[0, 2] - R[2, 0])
    z = math.copysign(math.sqrt(max(0.0, 1 - R[0, 0] - R[1, 1] + R[2, 2])) / 2, R[1, 0] - R[0, 1])
    return (x, y, z, w)


def add_cameras(cfg, work_x: float = 0.26):
    """과제 설정에 손목 카메라와 옆 카메라를 단다(Newton Warp 렌더러)."""
    import isaaclab.sim as sim_utils
    from isaaclab.sensors import CameraCfg
    from isaaclab_newton.renderers import NewtonWarpRendererCfg

    from .cameras import camera_cfg

    eye = np.array([work_x + 0.22, -0.22, 0.22])
    at = np.array([work_x - 0.02, 0.0, 0.05])
    R = _look_at(eye, at)
    focal = 18.0
    v_ap = 2 * focal * math.tan(math.radians(VFOV) / 2)
    cfg.scene.wrist_cam = camera_cfg("newton")
    cfg.scene.side_cam = CameraCfg(
        prim_path="{ENV_REGEX_NS}/side_cam",
        offset=CameraCfg.OffsetCfg(pos=tuple(eye), rot=_quat_xyzw(R), convention="opengl"),
        spawn=sim_utils.PinholeCameraCfg(focal_length=focal, vertical_aperture=v_ap, horizontal_aperture=v_ap * W / H,
                                         clipping_range=(0.01, 5.0)),
        data_types=["rgb"], width=W, height=H, renderer_cfg=NewtonWarpRendererCfg(enable_shadows=True),
    )
    cfg._side_eye, cfg._side_R = eye, R


def _project(point, eye, axes, wh_f=None):
    """wh_f = (가로, 세로, 초점 픽셀). 없으면 옆 카메라(640x480, 60°)."""
    rel = axes.T @ (point - eye)
    if rel[2] > -1e-4:
        return None
    w, h, f = wh_f or (W, H, (H / 2) / math.tan(math.radians(VFOV) / 2))
    return w / 2 + f * rel[0] / -rel[2], h / 2 - f * rel[1] / -rel[2]


def _draw(img, spot_px, target_px, text):
    im = Image.fromarray(img[..., :3].astype(np.uint8))
    d = ImageDraw.Draw(im)
    if target_px:
        u, v = target_px
        d.line([(u - 12, v), (u + 12, v)], fill=(0, 220, 0), width=2)
        d.line([(u, v - 12), (u, v + 12)], fill=(0, 220, 0), width=2)
    if spot_px:
        u, v = spot_px
        d.ellipse([u - 4, v - 4, u + 4, v + 4], fill=(255, 30, 30))
    d.rectangle([0, 0, im.width, 22], fill=(0, 0, 0))
    d.text((6, 5), text, fill=(255, 255, 255))
    return np.asarray(im)


class Viewer:
    def __init__(self, env, title: str, geom=None):
        import tkinter as tk

        self.env = env
        self.geom = geom   # 주면 레이저 점·목표를 이 작업물 계산으로(없으면 사각 파이프 과제의 시간 기준 목표)
        self.root = tk.Tk()
        self.root.title(title)
        self.label = tk.Label(self.root)
        self.label.pack()
        self.closed = False
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.last = time.time()
        cfg = env.cfg
        self.side_eye, self.side_R = cfg._side_eye, cfg._side_R

    def _close(self):
        self.closed = True

    def frame(self, t: float, err_mm: float, speed: float, eye_img=None, eye_seen=None) -> bool:
        """한 장 그린다. 창을 닫았으면 False. eye_img(192x192 uint8)를 주면 눈이 받는 영상(연기·아크 덧칠 후)도 붙인다."""
        from PIL import ImageTk

        from . import mdp

        env = self.env
        if self.closed:
            return False
        if self.geom is not None:
            spot, valid, _ = self.geom.spot(env)
            target = self.geom.nearest(env)
            s_now = self.geom.state(env)[0][0].item()
        else:
            spot, valid, _ = mdp.spot(env)
            target, _ = mdp.seam_target(env)
            s_now = mdp.progress(env)[0].item()
        p, R = mdp.head_pose(env)
        _, _, cp, cR = mdp._local(env.device)
        eye = (p + R @ cp)[0].cpu().numpy()
        axes = (R @ cR)[0].cpu().numpy()
        sp = spot[0].cpu().numpy() if bool(valid[0]) else None
        tg = target[0].cpu().numpy()
        text = f"t={t:4.1f}s  progress {s_now:.2f}  side error {err_mm:5.2f} mm"
        from .student_net import cam_intrinsics
        wk = cam_intrinsics()
        wimg = env.scene["wrist_cam"].data.output["rgb"].torch[0].cpu().numpy()
        wrist = _draw(wimg, _project(sp, eye, axes, wk) if sp is not None else None, _project(tg, eye, axes, wk),
                      "wrist camera  " + text)
        if wrist.shape[:2] != (H, W):  # 보정한 카메라(960x600)는 창 높이에 맞춰 줄인다
            wrist = np.asarray(Image.fromarray(wrist).resize((round(wrist.shape[1] * H / wrist.shape[0]), H)))
        side = _draw(env.scene["side_cam"].data.output["rgb"].torch[0].cpu().numpy(),
                     _project(sp, self.side_eye, self.side_R) if sp is not None else None,
                     _project(tg, self.side_eye, self.side_R), "side view")
        panels = [wrist, side]
        if eye_img is not None:
            g = Image.fromarray(eye_img.cpu().numpy().astype(np.uint8)).resize((H, H), Image.NEAREST).convert("RGB")
            d = ImageDraw.Draw(g)
            d.rectangle([0, 0, H, 22], fill=(0, 0, 0))
            txt = "eye input (crop, red ch.)"
            if eye_seen is not None:
                txt += "  spot seen" if eye_seen else "  SPOT HIDDEN - waiting"
            d.text((6, 5), txt, fill=(255, 255, 255) if eye_seen in (None, True) else (255, 80, 80))
            panels.append(np.asarray(g))
        photo = ImageTk.PhotoImage(Image.fromarray(np.concatenate(panels, 1)))
        self.label.configure(image=photo)
        self.label.image = photo
        self.root.update()
        self._snap(panels)
        wait = env.step_dt / speed - (time.time() - self.last)
        if wait > 0:
            time.sleep(wait)
        self.last = time.time()
        return not self.closed

    def _snap(self, panels):
        """WELD_SNAP=폴더 를 주면 1초(25장)마다 창 그림을 PNG로 저장하고, WELD_SNAP_MAX 장을 넘기면 창을 닫는다(문서용 캡처)."""
        import os
        out = os.environ.get("WELD_SNAP")
        if not out:
            return
        self.n_frame = getattr(self, "n_frame", 0) + 1
        if self.n_frame % 25 == 0:
            os.makedirs(out, exist_ok=True)
            Image.fromarray(np.concatenate(panels, 1)).save(f"{out}/frame_{self.n_frame:05d}.png")
        if self.n_frame >= int(os.environ.get("WELD_SNAP_MAX", "600")):
            self.closed = True

    def close(self):
        try:
            self.root.destroy()
        except Exception:
            pass
