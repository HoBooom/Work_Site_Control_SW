"""MIC(Orin Nano)에서 이음선 모델을 TensorRT로 바꿔 정밀도별(FP32·FP16·INT8) 정확도와 지연을 잰다(ADR 0015).

MIC의 python3(3.8, JetPack 5.1.1, TensorRT 8.5)로 돈다. pycuda가 없어 CUDA 메모리는 libcudart를 ctypes로 부른다.

    python3 bench_trt.py --onnx seam_unet.onnx --data seam_val.npz --out bench.json
      --data: images uint8 N×H×W×3, masks uint8 N×H×W (Spark에서 떼어 온 검증 자료)
      INT8 보정은 --data의 앞 --calib장으로 한다(엔트로피 보정). 정확도는 나머지로 잰다.

결과: 정밀도마다 IoU, 경로 오차(픽셀), 놓침, FP32 대비 출력 차이, trtexec GPU 계산 시간(평균·중앙·p99 ms), 엔진 크기.

메모리(3.3GB, 팔 서비스와 나눠 쓴다) 때문에 엔진 만들기와 평가를 다른 프로세스로 나눈다: FP32·FP16은 trtexec가,
INT8은 이 스크립트를 --build-int8로 따로 띄워(보정 영상만 읽는다) 만든다. 한 프로세스에서 다 하면 커널이 죽인다.
"""
import argparse
import ctypes
import gc
import json
import os
import re
import subprocess
import sys
import time

import numpy as np
import tensorrt as trt

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from perception import path_from_prob  # noqa: E402  같은 저장소의 sim/perception.py(numpy만 쓴다)

MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)
TRTEXEC = "/usr/src/tensorrt/bin/trtexec"

cuda = ctypes.CDLL("libcudart.so")
H2D, D2H = 1, 2


def check(err, what):
    if err != 0:
        raise RuntimeError("CUDA %s 실패: %d" % (what, err))


def dmalloc(nbytes):
    p = ctypes.c_void_p()
    check(cuda.cudaMalloc(ctypes.byref(p), ctypes.c_size_t(nbytes)), "cudaMalloc")
    return p


def h2d(dst, arr):
    arr = np.ascontiguousarray(arr)
    check(cuda.cudaMemcpy(dst, arr.ctypes.data_as(ctypes.c_void_p), ctypes.c_size_t(arr.nbytes), H2D), "H2D")


def d2h(arr, src):
    check(cuda.cudaMemcpy(arr.ctypes.data_as(ctypes.c_void_p), src, ctypes.c_size_t(arr.nbytes), D2H), "D2H")


def prep(img):
    x = (img.astype(np.float32) / 255 - MEAN) / STD
    return x.transpose(2, 0, 1)[None].astype(np.float32)


class Calib(trt.IInt8EntropyCalibrator2):
    def __init__(self, images, cache):
        trt.IInt8EntropyCalibrator2.__init__(self)
        self.images, self.cache, self.i = images, cache, 0
        self.buf = dmalloc(prep(images[0]).nbytes)

    def get_batch_size(self):
        return 1

    def get_batch(self, names):
        if self.i >= len(self.images):
            return None
        h2d(self.buf, prep(self.images[self.i]))
        self.i += 1
        return [int(self.buf.value)]

    def read_calibration_cache(self):
        return open(self.cache, "rb").read() if os.path.exists(self.cache) else None

    def write_calibration_cache(self, data):
        open(self.cache, "wb").write(data)


WORKSPACE_MB = 256


def build(onnx, mode, data, calib_n, workdir):
    """엔진 파일을 만든다(이미 있으면 그대로). (경로, 걸린 초)"""
    path = os.path.join(workdir, "seam_%s.engine" % mode)
    if os.path.exists(path):
        return path, 0.0
    t = time.time()
    if mode in ("fp32", "fp16"):
        cmd = [TRTEXEC, "--onnx=" + onnx, "--saveEngine=" + path, "--workspace=%d" % WORKSPACE_MB, "--iterations=1", "--warmUp=0", "--duration=0"]
        if mode == "fp16":
            cmd.append("--fp16")
        out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True).stdout
    else:
        out = subprocess.run([sys.executable, os.path.abspath(__file__), "--build-int8", "--onnx", onnx, "--data", data,
                              "--calib", str(calib_n), "--engine", path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             universal_newlines=True).stdout
    if not os.path.exists(path):
        raise RuntimeError("엔진 만들기 실패(%s): %s" % (mode, out[-600:]))
    return path, time.time() - t


def build_int8(onnx, calib_images, path):
    workdir = os.path.dirname(os.path.abspath(path))
    mode = "int8"
    logger = trt.Logger(trt.Logger.WARNING)
    builder = trt.Builder(logger)
    net = builder.create_network(1 << int(trt.NetworkDefinitionCreationFlag.EXPLICIT_BATCH))
    parser = trt.OnnxParser(net, logger)
    with open(onnx, "rb") as f:
        if not parser.parse(f.read()):
            raise RuntimeError("ONNX 읽기 실패: %s" % parser.get_error(0))
    cfg = builder.create_builder_config()
    cfg.set_memory_pool_limit(trt.MemoryPoolType.WORKSPACE, WORKSPACE_MB << 20)
    cfg.set_flag(trt.BuilderFlag.INT8)
    cfg.set_flag(trt.BuilderFlag.FP16)  # INT8로 안 되는 층은 FP16으로
    cfg.int8_calibrator = Calib(calib_images, os.path.join(workdir, "seam_int8.cache"))
    data = builder.build_serialized_network(net, cfg)
    if data is None:
        raise RuntimeError("엔진 만들기 실패: %s" % mode)
    with open(path, "wb") as f:
        f.write(data)


def run_engine(path, images):
    logger = trt.Logger(trt.Logger.WARNING)
    rt = trt.Runtime(logger)
    eng = rt.deserialize_cuda_engine(open(path, "rb").read())
    ctx = eng.create_execution_context()
    x0 = prep(images[0])
    out_shape = tuple(eng.get_binding_shape(1))
    dx, dy = dmalloc(x0.nbytes), dmalloc(int(np.prod(out_shape)) * 4)
    out = np.empty(out_shape, np.float32)
    logits = []
    for img in images:
        h2d(dx, prep(img))
        ctx.execute_v2([int(dx.value), int(dy.value)])
        d2h(out, dy)
        logits.append(out[0, 0].astype(np.float16))  # 메모리: 380장 × float32면 117MB씩이다
    cuda.cudaFree(dx)
    cuda.cudaFree(dy)
    return logits


def path_err(pred, gt):
    a, _ = path_from_prob(pred.astype(np.float32), min_px=15, bins=16)
    b, _ = path_from_prob(gt.astype(np.float32), min_px=15, bins=16)
    if not a or not b:
        return None
    a, b = np.array(a), np.array(b)
    return float(np.linalg.norm(b[:, None, :] - a[None], axis=-1).min(1).mean())


def score(logits, masks, ref=None):
    ious, errs, miss, diff = [], [], 0, []
    for k, (lg, m) in enumerate(zip(logits, masks)):
        p, g = lg > 0, m > 0
        if ref is not None:
            a, b = lg.astype(np.float32), ref[k].astype(np.float32)
            diff.append(float(np.mean(np.abs(1 / (1 + np.exp(-a)) - 1 / (1 + np.exp(-b))))))
        if g.sum() == 0:
            continue
        miss += int(p.sum() < 15)
        ious.append((p & g).sum() / max(1, (p | g).sum()))
        e = path_err(p, g)
        if e is not None:
            errs.append(e)
    out = {"iou": round(float(np.mean(ious)), 4), "path_err_px": round(float(np.mean(errs)), 3),
           "miss_rate": round(miss / max(1, len(ious)), 4), "n": len(ious)}
    if diff:
        out["prob_mad_vs_fp32"] = round(float(np.mean(diff)), 5)
    return out


def latency(path):
    txt = subprocess.run([TRTEXEC, "--loadEngine=" + path, "--warmUp=500", "--duration=8", "--useSpinWait"],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True).stdout
    m = re.search(r"GPU Compute Time: min = ([\d.]+) ms, max = ([\d.]+) ms, mean = ([\d.]+) ms, median = ([\d.]+) ms, "
                  r"percentile\(90%\) = ([\d.]+) ms, percentile\(95%\) = ([\d.]+) ms, percentile\(99%\) = ([\d.]+) ms", txt)
    thr = re.search(r"Throughput: ([\d.]+) qps", txt)
    if not m:
        return {"error": txt[-400:]}
    v = [float(x) for x in m.groups()]
    return {"gpu_ms_mean": v[2], "gpu_ms_median": v[3], "gpu_ms_p99": v[6], "qps": float(thr.group(1)) if thr else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default="bench.json")
    ap.add_argument("--calib", type=int, default=200)
    ap.add_argument("--modes", default="fp32,fp16,int8")
    ap.add_argument("--build-int8", action="store_true", help="(안에서 쓴다) INT8 엔진만 만들고 끝낸다")
    ap.add_argument("--engine", default=None)
    a = ap.parse_args()
    z = np.load(a.data)
    if a.build_int8:
        build_int8(a.onnx, z["images"][:a.calib], a.engine)
        return
    work = os.path.dirname(os.path.abspath(a.out))
    builds = {}
    for mode in a.modes.split(","):
        print("엔진:", mode, flush=True)
        builds[mode] = build(a.onnx, mode, a.data, a.calib, work)
    imgs = z["images"]
    calib, ev_i, ev_m = imgs[:a.calib], imgs[a.calib:], z["masks"][a.calib:]
    power = subprocess.run(["nvpmodel", "-q"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True).stdout.split("\n")[0]
    res = {"device": "MIC-711D (Jetson Orin Nano)", "tensorrt": trt.__version__, "power": power, "eval_images": len(ev_i),
           "calib_images": len(calib), "input": list(prep(imgs[0]).shape), "modes": {}}
    ref = None
    for mode in a.modes.split(","):
        path, secs = builds[mode]
        logits = run_engine(path, ev_i)
        r = score(logits, ev_m, ref)
        if mode == "fp32":
            ref = logits
        del logits
        gc.collect()
        r.update(latency(path))
        r["build_s"] = round(secs, 1)
        r["engine_mb"] = round(os.path.getsize(path) / 1e6, 2)
        res["modes"][mode] = r
        print(mode, json.dumps(r), flush=True)
    with open(a.out, "w") as f:
        json.dump(res, f, indent=1, ensure_ascii=False)
    print("저장:", a.out)


if __name__ == "__main__":
    main()
