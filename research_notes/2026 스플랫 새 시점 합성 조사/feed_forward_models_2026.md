# 2026 feed-forward 3D reconstruction models that output Gaussian splats (pose- and depth-conditioned)

All sources were read on 2026-12-09. Dates in the text are publication or release dates given by the source. "Lineage" marks 2024–2025 models that are not candidates. Nothing was downloaded or run; every number is the source's own, measured on the source's hardware (never on a DGX Spark).

## Q1. What are the leading 2026 feed-forward Gaussian models, and which accept 50+ views and pose/depth priors?

### Takeaway
The 2026 models that both take known camera poses and have been evaluated at 64 or more input views are SplatAnything (InfiniSplat v3, Nov 2026), WorldMirror 2.0 (Apr 2026), ReSplat (ECCV 2026), tttLRM (CVPR 2026) and TokenGS (CVPR 2026); YoNoSplat (ICLR 2026) reports 100 views but has no code. Only WorldMirror 2.0 documents taking external depth maps as an input prior; SplatAnything's pose mode explicitly ignores external depth.

### Cited Findings

#### Catalogue (2026 candidates)

| Model | Venue / date | arXiv | Code | Poses / intrinsics in | Depth in | Max views shown | Output |
| --- | --- | --- | --- | --- | --- | --- | --- |
| SplatAnything (InfiniSplat v3) | preprint, 2026-11-05; code release 2026-11-09 | 2611.08264 | github.com/zju3dv/InfiniSplat (`InfiniSplat_v3/`) | Yes (`--mode pose`, `prior_camera.json`) | No | 150 (rig example at 504×504); benchmark to 64 | per-pixel 3DGS, voxel-merged `gaussians.ply` |
| InfiniSplat v2 | preprint, Oct 2026 | 2610.20341 | same repo (`InfiniSplat_v2/`) | Yes (`--cameras` npz or `--colmap`) | not documented | 2–32 recommended, `--max-views 50` | 3DGS |
| WorldMirror 2.0 (HY-World 2.0) | preprint 2026-04-15; weights 2026-04-16 | 2604.14268 | github.com/Tencent-Hunyuan/HY-World-2.0 | Yes (c2w + K) | Yes (per-view depth files) | default cap 32 frames for video; 64 in third-party benchmark | per-pixel 3DGS + depth, normals, points, cameras |
| ReSplat | ECCV 2026 Spotlight (arXiv first posted Oct 2025) | 2510.08575 | github.com/cvg/resplat | Required | No | checkpoints for 8/16/32 views; 64 in third-party benchmark | compact 3DGS (16× subsampled) |
| tttLRM | CVPR 2026 Highlight, 2026-02-23 | 2602.20160 | github.com/cwchenwang/tttLRM | Required | No | 64 | 3DGS from virtual tokens |
| TokenGS | CVPR 2026, 2026-04-16 | 2604.15239 | github.com/nv-tlabs/TokenGS | Required | No | released checkpoints 2/4/6 views; 64 in third-party benchmark | token-decoded 3DGS |
| YoNoSplat | ICLR 2026 (arXiv 2025-11-10) | 2511.07321 | none found | Optional | No | 100 | per-view local Gaussians |
| QuerySplat | preprint 2026-08-02 | 2608.01186 | not verified | No (pose-free) | No | 64 in third-party benchmark | query-decoded 3DGS |
| ForeSplat | preprint 2026-05-21 | 2605.22020 | not verified | depends on backbone | No | 12 train views tested | 3DGS tuned for post-optimization |

- SplatAnything takes N images plus optional intrinsics and extrinsics; a frozen WorldMirror 2.0 estimates depth, intrinsics and poses, and a fine-tuned Gaussian backbone plus a light head predicts per-pixel Gaussians. It was trained for 20,000 iterations on 64 NVIDIA H20 GPUs with 4–32 input views at resolutions 504–1024. — [SplatAnything paper, 2026-11](https://arxiv.org/html/2611.08264)
- SplatAnything's pose mode reads known poses and intrinsics from `prior_camera.json`; "depth is always predicted by the geometry model" (pose and ray conditions `[1, 0, 1]`). Default input resolution is 756×756 (multiples of 14, "1K and above" supported), and the bundled rig example runs all 150 views at 504×504. — [InfiniSplat v3 inference reference](https://raw.githubusercontent.com/zju3dv/InfiniSplat/main/InfiniSplat_v3/docs/inference.md); [InfiniSplat v3 README, 2026-11-13](https://raw.githubusercontent.com/zju3dv/InfiniSplat/main/InfiniSplat_v3/README.md)
- SplatAnything writes `gaussians.ply` (voxel-merged, standard 3DGS PLY with SH DC only), `points.ply`, per-view depth, and `cameras.json` in a spacing-normalized frame; `--no_cam_align` keeps the supplied camera frame orientation and origin, but "spacing normalization still applies". — [InfiniSplat v3 inference reference](https://raw.githubusercontent.com/zju3dv/InfiniSplat/main/InfiniSplat_v3/docs/inference.md)
- InfiniSplat v2 (arXiv 2610.20341) reconstructs "with or without camera poses"; supplying `--cameras` or `--colmap` selects provided-pose mode; it recommends 2–32 images at a default long side of 518 px and says "`--max-views 50` supports larger input sets when memory permits". It builds on Depth Anything 3 and ships an optional learned refiner. — [InfiniSplat v2 README](https://raw.githubusercontent.com/zju3dv/InfiniSplat/main/InfiniSplat_v2/README.md)
- WorldMirror 2.0 outputs, in one forward pass, point clouds, per-view depth, normals, camera poses, intrinsics and 3DGS attributes (N = views × H × W Gaussians, SH degree 0, voxel-pruned to a 5,000,000-point cap on export). It accepts any combination of camera pose (4×4 c2w, OpenCV), intrinsics (3×3 px) and per-view depth maps (`.npy`, `.exr`, 16-bit `.png`) as priors; default `target_size` is 952 px on the long edge and `video_max_frames` defaults to 32. — [HY-World 2.0 DOCUMENTATION.md](https://raw.githubusercontent.com/Tencent-Hunyuan/HY-World-2.0/main/DOCUMENTATION.md)
- WorldMirror 2.0 point-map error drops sharply when all priors are given: 7-Scenes accuracy/completeness 0.037/0.040 → 0.012/0.016, NRGBD 0.046/0.053 → 0.015/0.016, DTU 0.845/1.904 → 0.554/0.771. — [HY-World 2.0 DOCUMENTATION.md](https://raw.githubusercontent.com/Tencent-Hunyuan/HY-World-2.0/main/DOCUMENTATION.md)
- ReSplat requires camera poses, builds a compact initial set of Gaussians in a 16× subsampled space, then applies a weight-shared recurrent refinement driven by rendering error (no gradients at test time), saturating after about 4 iterations. — [ReSplat paper](https://arxiv.org/abs/2510.08575); [ReSplat code](https://github.com/cvg/resplat)
- tttLRM requires posed images, uses test-time-training layers with linear complexity in the number of tokens, and decodes virtual tokens into 3DGS; an autoregressive variant consumes 4 views per chunk. Its README warns the model "doesn't trained with multiple resolutions and intrinsics, so it might not work well on custom data". — [tttLRM paper, 2026-02-23](https://arxiv.org/abs/2602.20160); [tttLRM code](https://github.com/cwchenwang/tttLRM)
- TokenGS decouples the Gaussian count from resolution and view count with learnable Gaussian tokens, regresses 3D means directly, and supports test-time token tuning; released checkpoints cover 2, 4 and 6 views on DL3DV. — [TokenGS project page](https://research.nvidia.com/labs/toronto-ai/tokengs/); [TokenGS code](https://github.com/nv-tlabs/TokenGS)
- YoNoSplat is one model for posed or unposed, calibrated or uncalibrated input and reports 100 views at 280×518 in 2.69 s on an NVIDIA GH200. — [YoNoSplat project page](https://botaoye.github.io/yonosplat/)
- QuerySplat is pose-free, uses a dual-branch query decoder on a pretrained geometry model, and reports +2.30 dB PSNR over the best pose-free and +1.04 dB over the best pose-required baselines on DL3DV. — [QuerySplat, 2026-08-02](https://arxiv.org/abs/2608.01186)

#### Head-to-head numbers (one independent-of-each-author table)

SplatAnything's paper benchmarks all of the above on extrapolated target views (input–target overlap 0.2–0.6) with 4 to 64 input views. Average over view counts, DISTS / LPIPS (lower is better):

| Method (with poses) | ScanNet | NRGBD | DL3DV | Tanks&Temples | Mip-NeRF 360 | DTU |
| --- | --- | --- | --- | --- | --- | --- |
| DepthSplat (2024, lineage) | 0.288 / 0.278 | 0.323 / 0.272 | 0.329 / 0.191 | 0.397 / 0.353 | 0.561 / 0.656 | 0.370 / 0.598 |
| TokenGS | 0.369 / 0.272 | 0.333 / 0.277 | 0.375 / 0.211 | 0.515 / 0.346 | 0.502 / 0.716 | 0.593 / 0.828 |
| tttLRM | 0.292 / 0.300 | 0.320 / 0.292 | 0.323 / 0.196 | 0.390 / 0.342 | 0.350 / 0.531 | 0.382 / 0.599 |
| ReSplat | 0.272 / 0.240 | 0.284 / 0.232 | 0.304 / 0.159 | 0.396 / 0.275 | 0.349 / 0.525 | 0.441 / 0.664 |
| DA3-GS, pose-conditioned (2025, lineage) | 0.274 / 0.291 | 0.238 / 0.227 | 0.311 / 0.219 | 0.425 / 0.368 | 0.362 / 0.556 | 0.368 / 0.596 |
| WorldMirror 2.0 GS, pose-conditioned | 0.195 / 0.223 | 0.231 / 0.226 | 0.239 / 0.180 | 0.304 / 0.346 | 0.272 / 0.506 | 0.315 / 0.532 |
| SplatAnything, pose-conditioned | 0.185 / 0.206 | 0.186 / 0.162 | 0.215 / 0.148 | 0.251 / 0.290 | 0.219 / 0.440 | 0.184 / 0.364 |

- Source for the table above. — [SplatAnything paper, Table 1](https://arxiv.org/html/2611.08264)
- Average PSNR at 4/8/16/32/64 views in the same benchmark: ReSplat 19.03/19.52/19.67/19.44/18.23; SplatAnything pose-conditioned 18.39/18.82/19.12/18.39/18.50; TokenGS 17.65/18.42/18.77/18.33/17.95; WorldMirror 2.0 GS pose-conditioned 17.53/18.00/18.36/17.56/17.43; tttLRM 15.35/16.68/17.61/17.13/16.94; DepthSplat 15.60/16.89/17.24/17.68/16.35. The paper notes PSNR does not always follow perceptual quality. — [SplatAnything paper, Table 10](https://arxiv.org/html/2611.08264)
- Median forward-pass latency in milliseconds on one NVIDIA H20, BF16, 448×896, for 16 / 32 / 64 views: DepthSplat 541 / 1,045 / 2,087; ReSplat 855 / 2,041 / 5,568; WorldMirror 2.0 GS (pose-conditioned) 968 / 2,288 / 6,131; tttLRM 1,681 / 3,271 / 6,465; SplatAnything (pose-conditioned) 1,651 / 4,007 / 11,045; DA3-GS (pose-conditioned) 3,791 / 10,953 / 35,892; TokenGS 3,460 / 11,447 / 41,480; QuerySplat 6,092 / 14,009 / 39,583. — [SplatAnything paper, Table 11](https://arxiv.org/html/2611.08264)
- tttLRM's own numbers on one A100, DL3DV-140: 64 views in 14.8 s at PSNR 25.95 / SSIM 0.844 / LPIPS 0.195; 32 views in 7.2 s at 25.07; 16 views in 3.6 s at 23.60. — [tttLRM paper, Table 2](https://arxiv.org/abs/2602.20160)
- ReSplat's own numbers on DL3DV, 8 views at 512×960: PSNR 26.21 at 0.311 s with 246K Gaussians (no refinement) rising to 27.70 at 0.816 s (4 refinement steps); DepthSplat 24.17 with 3,932K Gaussians. — [ReSplat paper, Table 1](https://arxiv.org/abs/2510.08575)

#### Geometry backbones and other 2026 work

- VGGT-Ω (CVPR 2026 Oral, arXiv 2605.15195, released 2026-05-18) predicts cameras and depth for static and dynamic scenes; no Gaussian head is described on its page. — [VGGT-Ω project page](https://vggt-omega.github.io/)
- Depth Anything 3 (lineage: arXiv 2511.10647, Nov 2025; ICLR 2026) lists "Pose-Conditioned Depth Estimation" and "3D Gaussian Estimation" as tasks; only the Giant and Nested checkpoints have the GS head. — [Depth Anything 3 README](https://github.com/ByteDance-Seed/Depth-Anything-3)
- MapAnything (lineage: 2025, 3DV 2026) checkpoints on Hugging Face have 1,228,492,758 parameters; no Gaussian output was found in its model card. — [facebook/map-anything-apache](https://huggingface.co/facebook/map-anything-apache)
- AnchorSplat (CVPR 2026, arXiv 2604.07053) places anchor-aligned Gaussians guided by 3D geometric priors (sparse points, voxels, RGB-D point clouds) and refines them with a few forward passes. — [AnchorSplat](https://arxiv.org/abs/2604.07053)
- Other 2026 feed-forward Gaussian papers seen: Diff3R (2604.01030, differentiable optimization layer), DeltaSplat (2610.09853, pose-free refinement module, 6–24 views), Anchor3DGS (NeurIPS 2026, 2610.21634), LoCoSplat (2610.04351, 6/12/24 views), CrossPressor (2611.06258, training-free anchor fusion for long sequences), WildAnySplat (SIGGRAPH Asia 2026, 2611.31023), 4K4World (2612.01299, fewer than 10 forward-facing 4K images), SurfSplat (ICLR 2026, 2602.02000, feed-forward 2DGS), StereoGaussians (2609.38592, one calibrated stereo pair, metric), AnyPrune (2611.32735, optimization-free pruning). — [Diff3R](https://arxiv.org/abs/2604.01030); [DeltaSplat](https://arxiv.org/abs/2610.09853); [Anchor3DGS](https://arxiv.org/abs/2610.21634); [LoCoSplat](https://arxiv.org/abs/2610.04351); [CrossPressor](https://arxiv.org/abs/2611.06258); [WildAnySplat](https://arxiv.org/abs/2611.31023); [4K4World](https://arxiv.org/abs/2612.01299); [SurfSplat](https://arxiv.org/abs/2602.02000); [StereoGaussians](https://arxiv.org/abs/2609.38592); [AnyPrune](https://arxiv.org/abs/2611.32735)
- The closest thing found to a "Tesla-style" production model is NVIDIA Instant NuRec (arXiv 2607.14203, 2026-07-15): feed-forward 3DGS from a calibrated driving camera rig with static and dynamic layers, reconstructing a 10–20 s multi-camera scene in about 1.5 s. — [Instant NuRec project page](https://research.nvidia.com/labs/sil/projects/instant-nurec/)
- Lineage (not candidates): pixelSplat (Dec 2023), MVSplat (Mar 2024), GS-LRM (Apr 2024), Splatt3R (Aug 2024), DepthSplat (Oct 2024), NoPoSplat (Oct 2024, ICLR 2025), VGGT (Mar 2025), AnySplat (2025), Depth Anything 3 (Nov 2025), WorldMirror 1.0 (Oct 2025). — [Feed-forward 3DGS course overview](https://www.3dgaussiansplattingcourse.com/feed-forward-3d-gaussian-splatting.html)
- A 2026 survey of the field exists: "Advances in Feed-Forward 3D Reconstruction and View Synthesis: A Survey", Computer Graphics Forum, 2026-05-06. — [Survey repository](https://github.com/Inception3D/awesome-Feedforward-3D-and-NVS)

### Inferences
- For 59 posed views, the realistic shortlist is SplatAnything (pose mode), WorldMirror 2.0 (pose + depth priors), ReSplat and tttLRM. TokenGS and QuerySplat are roughly 40 s at 64 views on an H20 and would likely miss a one-minute budget on a slower GPU.
- WorldMirror 2.0 is the only verified route for feeding the project's existing metric depth into the network. SplatAnything would use the project's poses but re-predict depth itself, so the existing triangulation-aligned depth would be unused.
- SplatAnything leads the one third-party-style benchmark on perceptual metrics, but that benchmark was built by its own authors; ReSplat leads on PSNR in the same table. The ranking therefore depends on the metric.
- Per-pixel models at 59 views emit tens of millions of Gaussians before merging (59 × 448 × 896 ≈ 23.7 million), so the export-time voxel merge or pruning step decides whether a three.js viewer can draw the result.
- SplatAnything exports in a spacing-normalized frame, so the output must be rescaled back to millimetres using the known poses before it can sit in the project's map.

### Gaps
- GPU memory at 59–64 views was not found for any candidate; sources give latency only.
- No source reports results at 960×600 with 59 views; the nearest are 64 views at 448×896 (H20) and 64 views at 540×960 (A100, tttLRM).
- Code and weights could not be verified for YoNoSplat, QuerySplat, ForeSplat, Diff3R and AnchorSplat.
- Whether InfiniSplat v2 or DA3's pose-conditioned mode accept external depth is not documented in the pages read.
- No public "Tesla-style" generative Gaussian model with code was found; Instant NuRec is driving-specific and its code status was not checked.

## Q2. How well do they handle close-range tabletop scenes (camera 5–25 cm from the surface) and metric scale?

### Takeaway
No 2026 feed-forward Gaussian model was found that targets 5–25 cm macro or wrist-camera capture, and the general geometry backbones still show large errors on robot-manipulation data (absolute relative depth error 0.14–0.23). The only direct evidence about small scenes is SplatAnything's finding that the usual scale normalization leaves holes in small object-centric scenes, which its spacing normalization is designed to fix.

### Cited Findings
- On DROID robot-manipulation video, depth error (AbsRel / mean absolute error / δ1) is 0.2279 / 224.10 mm / 66.19% for VGGT-Ω, 0.2271 / 224.35 mm / 64.98% for DA3-Giant, 0.1994 / 187.42 mm / 71.90% for MapAnything, against 0.0330 / 31.27 mm / 97.74% for a model trained on robot data (TCP4D). — [TCP4D, 2026-11-17](https://arxiv.org/html/2611.23143v1)
- On the unseen RoboLab set the same models score 0.1742 / 114.29 mm (VGGT-Ω), 0.1625 / 104.68 mm (DA3-Giant), 0.1426 / 93.13 mm (MapAnything) and 0.1718 / 92.61 mm (TCP4D). — [TCP4D, 2026-11-17](https://arxiv.org/html/2611.23143v1)
- Radial distance normalization leaves up to 4.5× variation in median Gaussian spacing across scenes and "tends to produce holes in small object-centric scenes and over-smoothed results in large outdoor scenes"; SplatAnything normalizes by median(depth / sqrt(fx·fy)) instead. — [SplatAnything paper](https://arxiv.org/html/2611.08264)
- SplatAnything's stated limits: it "may degrade when reliable geometry cannot be recovered from extremely sparse or challenging inputs" and "primarily reconstructs regions visible in the input views, which can leave holes in unobserved areas". — [SplatAnything paper](https://arxiv.org/html/2611.08264)
- On the object-scale DTU set, pose-conditioned SplatAnything scores 0.184 / 0.364 (DISTS / LPIPS) against 0.315 / 0.532 for WorldMirror 2.0 GS and 0.441 / 0.664 for ReSplat. — [SplatAnything paper, Table 1](https://arxiv.org/html/2611.08264)
- WorldMirror 2.0's DTU point-map error stays far above its indoor error even with all priors (0.554 / 0.771 on DTU against 0.012 / 0.016 on 7-Scenes). — [HY-World 2.0 DOCUMENTATION.md](https://raw.githubusercontent.com/Tencent-Hunyuan/HY-World-2.0/main/DOCUMENTATION.md)
- SurfSplat's authors state that earlier feed-forward models "reveal severe artifacts under close-up views" and propose 2D Gaussian surfels with a surface-continuity prior. — [SurfSplat, ICLR 2026](https://arxiv.org/abs/2602.02000)
- DA3's metric output comes from pairing the any-view model with a monocular metric model (the "Nested" series), whose output "is already in meters". — [Depth Anything 3 README](https://github.com/ByteDance-Seed/Depth-Anything-3)
- A practitioner report on egocentric hand video notes VGGT-Ω can choose a different global scale per window, and measures 90.73 mm action error at 25.01 FPS for VGGT-Ω against 61.86 mm at 1.59 FPS for MapAnything. — [macrodata blog](https://macrodata.co/blog/turning-egocentric-video-into-3d-hand-actions)
- Robot workspace Gaussian work in 2026 that renders wrist-camera views uses per-scene optimization, not a feed-forward model. — [Robot-Aligned 3DGS, 2026-10-26](https://arxiv.org/abs/2610.35626)
- tttLRM was trained at fixed resolutions (144×256 up to 540×960) and its README warns it may not work well on custom intrinsics. — [tttLRM code](https://github.com/cwchenwang/tttLRM)

### Inferences
- The project's earlier observation (DA3 and MapAnything putting close-range depth 3–7× too far) is consistent with the 2026 robot-data benchmarks: general backbones have not closed this gap, so network-predicted depth should not set scale. Poses from the arm must fix the scale.
- Pose-conditioned models that re-predict depth (SplatAnything) still depend on the backbone's relative depth being right at 5–25 cm; nothing read shows this has been tested. A model that accepts the project's own depth (WorldMirror 2.0) removes that dependence.
- DTU (object on a table, camera roughly half a metre away) is the nearest benchmark to the target scene, and on it the spread between models is the widest of any dataset, so results on indoor-room benchmarks should not be assumed to carry over.
- A chase camera behind and above the arm looks at regions the downward wrist scan never saw; by the authors' own statement these models leave holes there instead of inventing content.

### Gaps
- No benchmark, paper or issue was found that tests any 2026 feed-forward Gaussian model at camera distances of 5–25 cm or on wrist-camera scans.
- TCP4D's appendix reports native metric depth without ground-truth alignment for DA3 Nested, MapAnything and others; those numbers were not extracted.
- No evidence was found on how these models handle a 180° rolled camera, strong lens distortion, or a visible laser spot.

## Q3. Which models support feed-forward initialization plus N seconds of optimization, and what does that buy?

### Takeaway
Reported gains are front-loaded: one to two seconds of refinement on a feed-forward result adds roughly 2–4 dB PSNR, and gains flatten by 10–20 s. With sparse views (8–16) feed-forward-plus-refine beats a minute of plain 3DGS optimization, but at 64 views a full 13-minute 3DGS run still edges out the best feed-forward result.

### Cited Findings
- ForeSplat fine-tunes only the Gaussian head so the output is a better starting point for optimization. PSNR at inference / +1 s / +2 s / +5 s / +10 s / +20 s: AnySplat vanilla 21.66 / 24.85 / 25.56 / 26.56 / 26.97 / 27.02 and with ForeSplat 20.70 / 24.98 / 25.81 / 26.92 / 27.43 / 27.61; Pi3X vanilla 21.29 / 23.48 / 23.88 / 24.47 / 24.87 / 24.97 and with ForeSplat 18.84 / 23.28 / 23.92 / 24.92 / 25.55 / 25.81. Setup: 50 scenes, 12 training and 4 test images each, fixed Gaussian count. — [ForeSplat, 2026-05-21](https://arxiv.org/html/2605.22020v2)
- ReSplat against plain 3DGS optimization on DL3DV with 8 views at 512×960: 3DGS reaches PSNR 20.36 after 1,000 iterations (15 s), 23.18 after 2,000 (31 s), 23.42 after 3,000 (50 s) and 23.46 after 4,000 (70 s); ReSplat reaches 26.21 in 0.311 s and 27.70 in 0.816 s. — [ReSplat paper, Table 1](https://arxiv.org/abs/2510.08575)
- At 256×448, 16 views: 3DGS with 4,000 iterations gives 27.38 in 70 s against ReSplat 29.01 in 0.34 s; the paper adds that the "quality gap becomes smaller when given 32 views" and that 3DGS on sparse views "can lead to overfitting". — [ReSplat paper, supplementary Table S1](https://arxiv.org/abs/2510.08575)
- At 64 views on DL3DV-140, 3DGS with 30,000 iterations (13 minutes) reaches PSNR 26.55 / LPIPS 0.164 against tttLRM's 25.95 / 0.195 in 14.8 s; at 32 views tttLRM (25.07, 7.2 s) beats 3DGS-30k (23.60). — [tttLRM paper, Table 2](https://arxiv.org/abs/2602.20160)
- Lineage example of init-plus-optimize: Long-LRM (2024) at 32 views goes from 24.10 in 1 s to 24.99 after 12 s of optimization. — [tttLRM paper, Table 2](https://arxiv.org/abs/2602.20160)
- TokenGS supports test-time token tuning through an evaluation flag. — [TokenGS code](https://github.com/nv-tlabs/TokenGS)
- InfiniSplat v2 ships an optional learned refiner (`refiner/refiner.safetensors`). — [InfiniSplat v2 README](https://raw.githubusercontent.com/zju3dv/InfiniSplat/main/InfiniSplat_v2/README.md)
- Diff3R trains the network through a differentiable 3DGS optimization layer so its output is suited to later optimization, for both posed and pose-free input. — [Diff3R, 2026-04-01](https://arxiv.org/abs/2604.01030)
- DeltaSplat adds about 2.2% parameters as a refinement module for pose-free models and reports 26.64 dB on DL3DV (+1.75 dB) with 6–24 views. — [DeltaSplat, 2026-10-07](https://arxiv.org/abs/2610.09853)
- GIFSplat (CVPR 2026) does iterative residual refinement in a purely feed-forward way with a generative prior, for sparse views. — [GIFSplat, CVPR 2026](https://openaccess.thecvf.com/content/CVPR2026/papers/Chen_GIFSplat_Generative_Prior-Guided_Iterative_Feed-Forward_3D_Gaussian_Splatting_from_Sparse_CVPR_2026_paper.pdf)
- Flash-Mono (ICLR 2026), a feed-forward 2D-Gaussian SLAM, reports 23.1 dB after 20 refinement iterations and 24.1 dB after 40 on KITTI, with 62 ms per frame for the front end. — [Flash-Mono, ICLR 2026](https://proceedings.iclr.cc/paper_files/paper/2026/file/5fcacc84d87c97bee5baecb3fb8f6e88-Paper-Conference.pdf)

### Inferences
- For a one-minute budget, the supported pattern is a few seconds of feed-forward inference followed by 10–20 s of standard optimization with a fixed Gaussian count; the ForeSplat curve suggests little is gained past 20 s.
- The advantage of feed-forward over plain optimization shrinks as views increase. At 59 views with accurate poses and dense metric depth, a depth-initialized 3DGS run is a strong baseline, and the feed-forward model's main contribution is good initial scale, opacity and colour rather than geometry.
- All of the above measure held-out views near the input trajectory. None measures a far extrapolated view such as a chase camera, where optimization on the input views can overfit and make extrapolation worse (the ReSplat authors' overfitting remark points the same way).
- A learned refiner (ReSplat, InfiniSplat v2) avoids writing an optimization loop but ties the pipeline to that model's checkpoint and licence.

### Gaps
- No source compares "feed-forward init + N seconds" against "init from an accurate metric point cloud + N seconds" at 50+ views; ReSplat's 3DGS baseline initialization was not confirmed.
- No timing for optimization on a DGX Spark; all iteration-per-second figures come from x86 data-centre or desktop GPUs.
- Extrapolated-view quality after short optimization is unmeasured in every source read.
- ForeSplat and Diff3R code availability is unverified, so their benefit may not be obtainable today.

## Q4. Hardware fit: do they run on ARM64 Linux with CUDA (NVIDIA DGX Spark GB10)?

### Takeaway
No source reports any of these models running on a DGX Spark. The known obstacles are packaging: flash-attn and xformers have no aarch64 wheels and must be built from source or replaced with PyTorch's built-in attention, and each model adds a compiled CUDA piece (gsplat, a k-nearest-neighbour extension, or a custom gsplat fork).

### Cited Findings
- On DGX Spark, flash-attn 2.8.3.post2 (2026-10-14) ships no aarch64 wheel and xformers 0.0.35 (2026-02-20) ships x86_64 and Windows wheels only; both need a source build with the CUDA architecture list set to 12.1. "Triton, bitsandbytes and torchaudio install from wheels; flash-attn and xformers do not." — [gpuwerk PyTorch on DGX Spark guide, Nov 2026](https://gpuwerk.com/dgx-spark/guides/pytorch-on-dgx-spark/)
- A community guide confirms flash_attn has no ARM64 CUDA wheel, says the "PyTorch SDPA fallback works fine", and notes decord is unavailable on ARM64. — [dgx-spark-ml-guide](https://github.com/martimramos/dgx-spark-ml-guide)
- A community-built flash-attn wheel for DGX Spark exists on Hugging Face. — [N8Programs/dgx-flash-attn-wheel](https://huggingface.co/N8Programs/dgx-flash-attn-wheel)
- The Spark's stock environment is reported as PyTorch 2.10 (NVIDIA build 25.11), CUDA 13.0, GPU capability 12.1, 121 GB unified memory. — [unsloth issue 4867](https://github.com/unslothai/unsloth/issues/4867)
- CUDA 13.0 toolkit installs on Spark's Ubuntu 24.04 ARM64; CUDA 12.2 fails to compile there. — [NVIDIA developer forum](https://forums.developer.nvidia.com/t/dgx-spark-cuda-install-pitfalls-on-ubuntu-24-04-arm64-fixed/349881)
- WorldMirror 2.0 asks for CUDA 12.8, Python 3.11+, a gsplat variant, and "one FlashAttention backend". — [HY-World 2.0 DOCUMENTATION.md](https://raw.githubusercontent.com/Tencent-Hunyuan/HY-World-2.0/main/DOCUMENTATION.md)
- SplatAnything asks for Python 3.10+ and PyTorch 2.4+ "with a CUDA build compatible with your NVIDIA driver" and a `requirements.txt`; it offers `--device cpu` for smoke runs. The monorepo is 4.9% CUDA source. — [InfiniSplat v3 README](https://raw.githubusercontent.com/zju3dv/InfiniSplat/main/InfiniSplat_v3/README.md); [InfiniSplat repository](https://github.com/zju3dv/InfiniSplat)
- tttLRM pins PyTorch 2.5.1 with CUDA 11.8, xformers and flash_attn 2.5.9.post1. — [tttLRM code](https://github.com/cwchenwang/tttLRM)
- ReSplat pins PyTorch 2.7.0, CUDA 12.8, gsplat 1.5.3 and a custom `pointops` CUDA extension built with `setup.py`. — [ReSplat code](https://github.com/cvg/resplat)
- TokenGS needs Python 3.11, CUDA 12.6+, gsplat and fused-ssim; its README does not mention flash-attn or xformers. — [TokenGS code](https://github.com/nv-tlabs/TokenGS)
- Depth Anything 3's install line is `pip install xformers torch>=2 torchvision`, with a pinned gsplat commit for the Gaussian head; a workaround for GPUs without xformers is tracked in its issue 11. — [Depth Anything 3 README](https://github.com/ByteDance-Seed/Depth-Anything-3)
- gsplat is Apache-2.0 and was last pushed on 2026-12-03. — [gsplat repository](https://github.com/nerfstudio-project/gsplat)

### Inferences
- TokenGS and SplatAnything have the lightest stated dependency lists for ARM64; tttLRM is the hardest fit because it pins an old PyTorch and CUDA 11.8 build that predates the GB10.
- Models that hard-require flash-attn (WorldMirror 2.0, tttLRM) need either the source build, the community wheel, or a code patch to PyTorch's scaled-dot-product attention.
- Since the project already runs MapAnything, MoGe-2 and RoMa v2 on the Spark, the PyTorch and CUDA base is in place; the new risk is confined to gsplat and per-model CUDA extensions compiling for the GB10's capability level.
- Latencies quoted on an H20 or A100 will not transfer directly; a 6–11 s forward pass at 64 views leaves margin inside a minute only if the Spark is not several times slower.

### Gaps
- No report of gsplat, pointops, or any listed model built and run on aarch64 with GB10 was found.
- SplatAnything's `requirements.txt` contents and whether it needs flash-attn were not read.
- Memory use at 59 views on unified memory is unknown for every candidate.

## Q5. Licenses and checkpoint sizes

### Takeaway
Only ReSplat (MIT) and TokenGS code (Apache-2.0) are cleanly permissive among the 2026 Gaussian models. The two strongest pose-conditioned options, WorldMirror 2.0 and SplatAnything (which bundles WorldMirror 2.0 weights), fall under a Tencent licence that excludes South Korea, the EU and the UK.

### Cited Findings

| Model | Code licence | Weights licence | Weights (Hugging Face id, size) | Commercial use |
| --- | --- | --- | --- | --- |
| SplatAnything | Project Registration License v1.0 | HF card says Apache-2.0; bundle includes WorldMirror 2.0 weights | `ritianyu/SplatAnything`, about 16.6 GB for three files | Free after registering each project; WorldMirror part restricted (see below) |
| InfiniSplat v2 | Project Registration License v1.0, third-party parts keep their own | "other" | `Edisoneh/InfiniSplat-v2`, 1,649,014,290 parameters, about 6.7 GB | Registration required; built on DA3 |
| WorldMirror 2.0 | Tencent HY-World 2.0 Community License | same | `tencent/HY-World-2.0` (subfolder `HY-WorldMirror-2.0`), about 1.2B parameters | Not licensed in EU, UK, South Korea; over 1M monthly users needs a separate licence |
| ReSplat | MIT | MIT | `haofeixu/resplat`, about 10.1 GB for all checkpoints | Yes |
| tttLRM | "Other" on GitHub | Adobe Research License | `chenwang/tttLRM`, about 3.56 GB | No (research licence) |
| TokenGS | Apache-2.0 | no licence field on the HF card | `jiaweir/tokengs`, about 30.3 GB for all checkpoints | Code yes; weights unclear |
| VGGT-Ω | "Other" | FAIR Noncommercial Research License, gated | `facebook/VGGT-Omega`, about 23.7 GB for three files | No |
| DA3 Giant / Nested (lineage) | Apache-2.0 | CC BY-NC 4.0 | `depth-anything/DA3-GIANT-1.1` about 5.4 GB; `DA3NESTED-GIANT-LARGE-1.1` about 6.76 GB | No |
| MapAnything (lineage) | Apache-2.0 | CC BY-NC 4.0, plus an Apache-2.0 variant | `facebook/map-anything`, `facebook/map-anything-apache`, 1.23B parameters each | Apache variant yes; geometry only |
| AnySplat (lineage, 2025) | MIT | MIT | `lhjiang/anysplat`, 1.19B parameters, about 2.9 GB | Yes |

- The InfiniSplat licence allows research, education and personal use without registration; use by a company or organization in any project, commercial or not, is free "provided that the Project Use is registered before such use begins", and permission is automatic on submission. — [InfiniSplat LICENSE](https://raw.githubusercontent.com/zju3dv/InfiniSplat/main/LICENSE)
- The SplatAnything weights repository contains `SplatAnything.ckpt`, `worldmirror2.safetensors` and `skyseg.onnx`, is tagged Apache-2.0, and totals 16,564,154,446 bytes. — [ritianyu/SplatAnything on Hugging Face](https://huggingface.co/ritianyu/SplatAnything)
- The Tencent HY-World 2.0 licence states it "does not apply in the European Union, United Kingdom and South Korea", defines the territory as worldwide excluding those regions, bars using outputs to improve other AI models, and requires a separate licence above one million monthly active users. — [HY-World 2.0 License.txt](https://raw.githubusercontent.com/Tencent-Hunyuan/HY-World-2.0/main/License.txt)
- Conflict: the SplatAnything Hugging Face repository is tagged Apache-2.0 while it redistributes WorldMirror 2.0 weights whose upstream licence excludes South Korea, and the code repository uses a registration licence. — [ritianyu/SplatAnything](https://huggingface.co/ritianyu/SplatAnything); contradicted by [HY-World 2.0 License.txt](https://raw.githubusercontent.com/Tencent-Hunyuan/HY-World-2.0/main/License.txt) and [InfiniSplat LICENSE](https://raw.githubusercontent.com/zju3dv/InfiniSplat/main/LICENSE)
- InfiniSplat v2 weights: licence field "other", 1,649,014,290 parameters, 6,687,433,888 bytes including the refiner. — [Edisoneh/InfiniSplat-v2 on Hugging Face](https://huggingface.co/Edisoneh/InfiniSplat-v2)
- ReSplat code and weights are MIT; checkpoints include 8-, 16- and 32-view models at 256×448 and 8- and 16-view models near 540×960. — [ReSplat code](https://github.com/cvg/resplat); [haofeixu/resplat](https://huggingface.co/haofeixu/resplat)
- tttLRM: "The checkpoints are licensed under Adobe Research License". — [tttLRM code](https://github.com/cwchenwang/tttLRM)
- TokenGS code is Apache-2.0; the weights repository shows no licence field. — [TokenGS code](https://github.com/nv-tlabs/TokenGS); [jiaweir/tokengs](https://huggingface.co/jiaweir/tokengs)
- VGGT-Ω weights are gated under the FAIR Noncommercial Research License. — [facebook/VGGT-Omega](https://huggingface.co/facebook/VGGT-Omega)
- DA3: Giant, Large and Nested checkpoints are CC BY-NC 4.0; Base, Small, Metric-Large and Mono-Large are Apache-2.0, and none of the Apache checkpoints has the Gaussian head. — [Depth Anything 3 README](https://github.com/ByteDance-Seed/Depth-Anything-3)
- Conflict on DA3 size: the README lists 1.15B (Giant) and 1.40B (Nested) parameters; the Hugging Face repositories for the 1.1 checkpoints report 1,355,674,125 and 1,689,845,519. — [Depth Anything 3 README](https://github.com/ByteDance-Seed/Depth-Anything-3); contradicted by [depth-anything/DA3-GIANT-1.1](https://huggingface.co/depth-anything/DA3-GIANT-1.1)
- MapAnything publishes a CC BY-NC checkpoint and a separate Apache-2.0 checkpoint. — [facebook/map-anything-apache](https://huggingface.co/facebook/map-anything-apache)

### Inferences
- If the system is used or shown in South Korea, WorldMirror 2.0 is unlicensed there, and SplatAnything inherits the problem because its geometry stage is the WorldMirror 2.0 checkpoint. This removes the two best-scoring pose-conditioned models unless Tencent grants a separate licence.
- That leaves ReSplat as the only 2026 posed model that is permissive for both code and weights, with TokenGS as a second option if its weights licence is clarified. ReSplat's largest released configurations are 32 views at 256×448 and 16 views at 540×960, below the target of 59 views at 960×600.
- For research and a demo, CC BY-NC and research licences (DA3, tttLRM, VGGT-Ω) are usable, but they would have to be replaced before any commercial deployment.
- A permissive fallback that needs no model licence at all is gsplat (Apache-2.0) initialized from the project's own depth and poses.

### Gaps
- Individual file sizes inside `ritianyu/SplatAnything` and `tencent/HY-World-2.0` (WorldMirror part only) were not listed; only repository totals were read.
- The full text of the Adobe Research License and the FAIR Noncommercial Research License was not read; "no commercial use" is taken from their names and the model cards.
- Whether registering under the InfiniSplat licence cures the WorldMirror 2.0 territory restriction is a legal question no source answers.
- Licences for YoNoSplat, QuerySplat, ForeSplat, Diff3R and AnchorSplat are unknown because no code was found.
