# 2026 advances in per-scene optimized Gaussian splatting (geometry, extrapolated viewpoints, training speed)

Research date: 2026-12-09. Only work published or released in 2026 is treated as a candidate; 2023–2025 work is named only as lineage and carries its year. Numbers are copied from the cited source; where I only saw a title and arXiv id (abstract not read in full) the entry says "id only". Nothing here was run; no method was tested on the target hardware (DGX Spark, GB10, ARM64) or on a 59-image 960×600 tabletop scan.

Reading guide for the target system (wrist camera 50–215 mm above a desk, all views oblique-down, chase-camera display viewpoint never captured, about 1 minute of compute, three.js viewer): the sections are ordered as the five key questions.

## 1. Surface-aligned representations in 2026: what succeeded 2DGS / GOF / PGSR / RaDe-GS / Gaussian surfels, and which give flat clean planes that hold up far from the training cameras?

### Takeaway
The 2026 surface line moved from "flatten the primitive" (2DGS 2024, Gaussian Surfels 2024) to "keep 3D Gaussians but define depth volumetrically and enforce multi-view patch consistency" (Geometry-Grounded GS, TGAM-GS, GSPrior); these give the flattest textureless planes reported, but they train in 15–45 minutes, none is integrated in gsplat/Brush/LichtFeld, and none reports results for viewpoints far from the training cameras. For a 1-minute budget the only toolkit-integrated surface-aligned option is still gsplat's 2DGS rasterizer (2024) plus normal/depth supervision.

### Cited Findings

Lineage (not 2026, for orientation only): 2DGS (SIGGRAPH 2024), Gaussian Opacity Fields (SIGGRAPH Asia 2024), PGSR (TVCG 2024), RaDe-GS (2024), Gaussian Surfels (2024), MILo and SOF (SIGGRAPH Asia 2025), GeoSVR (NeurIPS 2025, arXiv 2509.18090), MeshSplatting (arXiv 2512.06818, Dec 2025). The 2026 papers below use these as baselines.

Comparable table of 2026 surface methods (all numbers from the cited paper):

| Method | Venue / date | arXiv | Code / license | What changes | Inputs | Geometry numbers | Train time / hardware | Toolkit |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Geometry-Grounded Gaussian Splatting (GGGS) | arXiv, 2026-01-25 | 2601.17835 | "We will release our code" (not verified released) | Gaussians treated as stochastic solids; volumetric depth by binary search; reuses RaDe-GS peak estimate, Mip-Splatting 3D filter, GOF densification, PGSR exposure compensation and multi-view regularization | posed images | DTU CD 0.47 mm (20k it) / 0.48 (30k); T&T F1 0.60 | DTU 15.0 min (20k) / 25.3 min (30k); T&T 32.1 min | none found |
| TGAM-GS (Triangulation-Guided and Adaptive Matching) | arXiv, 2026-12-04 | 2612.08286 | github.com/rvp-group/tgam-gs, created 2026-12-03, no license file, repository size 0 kB on 2026-12-09 | On GGGS settings: picks multi-view neighbours by triangulation angle; wide bilateral NCC window for textureless surfaces; 30k iterations, multi-view loss from 7k | posed images | DTU 0.46; T&T F 0.64; ScanNet++ F@5cm 0.780 | 16.8 min on RTX 4080 SUPER (ScanNet++) | none found |
| GSPrior (3DGS with Self-Constrained Priors) | CVPR 2026 | 2603.19682 | github.com/takeshie/GSPrior, no license detected | TSDF fused from rendered depth acts as a band prior to remove or project Gaussians | posed images | DTU 0.50; T&T 0.51; Mip-NeRF360 indoor 30.56 dB | DTU 42 min | none found |
| Honeycomb-Surfels (Hexels) | arXiv, 2026-10-27 | 2610.37668 | project page only | planar hexagonal surfels with a first-order colour field; fewer, larger primitives on locally planar regions | posed images | 28.9% lower DTU error than memory-matched 2DGS; T&T F1 34.38% vs 31.72% (2DGS); +4.53–7.38 dB PSNR vs memory-matched 2DGS | not captured | none found |
| AmbiSuR | ICML 2026 | 2605.12494 | project page | surface reconstruction robust to photometric ambiguity | posed images | not captured | not captured | none found |

- GGGS reports T&T F1 0.60 in 32.1 min against 2DGS 0.30 (15.5 min), GOF 0.46 (71.6 min), RaDe-GS 0.45 (12.1 min), PGSR 0.52 (42.9 min), GeoSVR 0.56 (66.4 min) — [arXiv 2601.17835, 2026-01-25](https://arxiv.org/abs/2601.17835)
- TGAM-GS reports ScanNet++ F@5cm 0.780 in 16.8 min on an RTX 4080 SUPER against GGGS 0.710 (16.2 min), RaDe-GS 0.743 (11.9 min), PGSR 0.685 (33.4 min); GeoSVR with a monocular depth prior reaches 0.804 in 47.1 min — [arXiv 2612.08286, 2026-12-04](https://arxiv.org/abs/2612.08286)
- TGAM-GS on flatness: "On the textureless walls and ceilings of ScanNet++, our meshes stay flat where the baselines bulge or ripple"; it also notes that short-baseline neighbours along a camera path constrain depth poorly, which is why it selects neighbours by triangulation angle; Mip-NeRF360 indoor PSNR 30.85 — [arXiv 2612.08286, 2026-12-04](https://arxiv.org/abs/2612.08286)
- TGAM-GS repository exists but was empty (0 kB, no language, no license) when checked — [github.com/rvp-group/tgam-gs, checked 2026-12-09](https://github.com/rvp-group/tgam-gs)
- GSPrior: DTU 0.50 in 42 min, T&T 0.51, Mip-NeRF360 indoor 30.56 dB; code public, labelled CVPR 2026, no license detected by GitHub — [arXiv 2603.19682](https://arxiv.org/abs/2603.19682); [github.com/takeshie/GSPrior, checked 2026-12-09](https://github.com/takeshie/GSPrior)
- Honeycomb-Surfels: planar hexagonal surfels, numbers as in the table — [arXiv 2610.37668, 2026-10-27](https://arxiv.org/abs/2610.37668); [project page](https://honeycomb-surfels.github.io/)
- AmbiSuR (ICML 2026) — [arXiv 2605.12494](https://arxiv.org/abs/2605.12494); [project page](https://fictionarry.github.io/AmbiSuR-Proj/)
- PCAsplat: a differentiable local-PCA regularizer acting on Gaussian neighbourhoods; it updates Gaussians that are not visible in the current view, pulls them onto the local surface, aligns normals and suppresses floaters — [arXiv 2610.11011, Oct 2026](https://arxiv.org/abs/2610.11011)
- CoMVS-GS: dense MVS initialization with pre-flattened, normal-aligned Gaussians plus PatchMatch mutual supervision — [arXiv 2608.18413, Aug 2026](https://arxiv.org/abs/2608.18413)
- 2D-SuGaR: 2DGS (2024) plus monocular depth and normal priors, depth-guided initialization, clustering-based pruning — [arXiv 2605.00569, May 2026](https://arxiv.org/abs/2605.00569)
- GVGS: Gaussian-level visibility for multi-view consistency plus quadtree-calibrated monocular depth — [arXiv 2601.20331, Jan 2026](https://arxiv.org/abs/2601.20331)
- GOFish: Gaussian opacity fields for fisheye lenses beyond 180°, calibrated mip filtering, mesh extraction — [arXiv 2610.37818, Oct 2026](https://arxiv.org/abs/2610.37818)
- Other 2026 surface or alternative-primitive papers (id only, details not read): DepthGS (TPAMI) [2611.13628](https://arxiv.org/abs/2611.13628); TopoSurfel [2608.20687](https://arxiv.org/abs/2608.20687); Gaussian Sculpting [2608.10602](https://arxiv.org/abs/2608.10602); Geometry Gaussians [2606.05124](https://arxiv.org/abs/2606.05124); G²SR, few-view and robot-oriented [2607.14470](https://arxiv.org/abs/2607.14470); Neural Gabor Splatting (CVPR 2026) [2604.15941](https://arxiv.org/abs/2604.15941); sparse-view surfaces with normal priors (ECCV 2026) [2607.03765](https://arxiv.org/abs/2607.03765); Gaussian-Voxel Duet [2605.26616](https://arxiv.org/abs/2605.26616); Fourier Splatting [2603.19834](https://arxiv.org/abs/2603.19834); Power Foam [2604.24994](https://arxiv.org/abs/2604.24994); FlashVoro, 11.93 min training [2612.10391](https://arxiv.org/abs/2612.10391); Martine surface benchmark (NeurIPS 2026 Datasets and Benchmarks) [2611.11602](https://arxiv.org/abs/2611.11602)
- Toolkit support for surface-aligned primitives is still the 2024 generation: gsplat ships 2DGS (PR #208, v1.4.0; normal and median-depth fix PR #430; mask support PR #497) — [gsplat releases](https://github.com/nerfstudio-project/gsplat/releases)
- LichtFeld Studio v0.5.4 adds normal-guided training with automatically generated normal priors, and depth and normal supervision also for GUT and fisheye cameras — [lichtfeld.io, 2026-10-09](https://lichtfeld.io/blog/release-lichtfeld-studio-v0-5-4/)
- The geometry benefit of dense initialization is large independent of the primitive: "The Role of Initialization in 3DGS" (ACCV 2026) reports that dense initialization gives little on-trajectory image-quality gain but "a major jump in geometric accuracy" and "benefits in generalizing to off-trajectory views"; with SfM initialization the densifiers with the best image quality were often the worst geometrically — [arXiv 2603.20714](https://arxiv.org/abs/2603.20714); [code, ACCV 2026](https://github.com/deivse/ivd_splat)

### Inferences
- None of the 2026 surface methods fits the 1-minute budget: the fastest reported (RaDe-GS-class 12 min, GGGS/TGAM-GS 15–17 min on desktop GPUs) are an order of magnitude over, and their main cost is the multi-view NCC term. They are candidates for an offline "high-quality" pass, not for the after-scan path.
- The target system already holds what these methods spend their time estimating: refined poses, metric depth aligned to triangulation, the table plane and object masks. The cheap equivalent of their result is to initialize flat, normal-aligned Gaussians on the known geometry (CoMVS-GS-style init, plane-anchored Gaussians for the desk and paper) and regularize toward it (2DGS normal consistency, PCAsplat-style neighbourhood regularizer), instead of asking the optimizer to discover the plane.
- Flatness under a far-off viewpoint is a geometry-proxy problem more than a primitive problem (see section 5: 62% of the extrapolation gap is diffuse/geometry). A desk represented by thin, plane-aligned primitives at the measured height will look right from behind-above; a desk represented by view-fitted 3D blobs will not, regardless of which 2026 densifier produced them.
- TGAM-GS's remark on short-baseline neighbours applies directly: within one ring of the scan the baselines are short, so multi-view photometric terms should pair views across rings (different heights), not adjacent views.

### Gaps
- No 2026 surface paper found reports image quality from viewpoints far from the training trajectory (top-down or behind-above); all report DTU/T&T/ScanNet++ mesh metrics and interpolated-view PSNR.
- "Gaussian Wrapping" and "CoMe" are cited as 2026 baselines inside TGAM-GS and the confidence-aware densification paper, but I could not locate their arXiv ids or venues; unverified.
- Licenses were verified only for the repositories listed; GGGS code release and license were not verified; TGAM-GS code was not yet uploaded.
- Number of Gaussians was not captured for GGGS, TGAM-GS, GSPrior or Honeycomb-Surfels.
- MeshSplatting / triangle-splatting successors in 2026 were not surveyed beyond the id-only entries.

## 2. Densification and optimization in 2026: what succeeded 3DGS-MCMC / AbsGS / Mini-Splatting / Taming-3DGS / 3DGS-LM / DashGaussian, and which train a small tabletop scene in under 30–60 s on one GPU?

### Takeaway
In 2026 the "about one minute" mark was reached on full Mip-NeRF360-scale scenes on a single high-end GPU by three routes: few-iteration structure-aware densification (53 s on an H100, but 4M Gaussians), FastGS plus SprintGS implementation work (63–80 s, 0.14–0.32M Gaussians), and NVIDIA's HiGS fused trainer (61.5 s on garden versus 404.8 s for gsplat at the same Gaussian count). No source measures a 59-image 960×600 scene or the DGX Spark, so sub-minute on the target system is an inference, not a reported result.

### Cited Findings

Lineage (not 2026): 3DGS-MCMC (NeurIPS 2024), AbsGS (2024), Mini-Splatting / Mini-Splatting2 (2024), Taming-3DGS (SIGGRAPH Asia 2024), 3DGS-LM (ICCV 2025), DashGaussian (CVPR 2025), Speedy-Splat (CVPR 2025), EDGS (2025).

Comparable table of 2026 fast trainers and densifiers:

| Method | Venue / date | arXiv | Code / license | What changes | Quality | Train time / hardware | Gaussians | Toolkit | Limits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| FastGS | CVPR 2026 Highlight (arXiv Nov 2025) | 2511.04283 | github.com/fastgs/FastGS, MIT | multi-view-consistency densification and pruning, no budgeting | Mip-NeRF360 27.55 dB (Base), 27.96 dB (Big), as re-measured in 2604.28016 | about 100 s average in the paper; on one H100: Base 143.7 s, Big 208.9 s | 0.40M (Base), 1.16M (Big) | standalone (Inria-style codebase) | 30k iterations |
| Structure-Aware Densification ("Faster 3DGS Convergence via…") | SIGGRAPH 2026, 2026-04-30 | 2604.28016 | code link not captured | structure tensor + Laplacian scale-space frequency metric decides per-axis splitting; only 3k iterations (7k on T&T); accelerated position learning-rate schedule; batch size 2 indoors | Mip-NeRF360 27.25 PSNR / 0.821 SSIM / 0.197 LPIPS; Deep Blending 29.89 dB; T&T 23.60 dB | single H100: Mip-NeRF360 52.96 s; Deep Blending 41.22 s; T&T 84.44 s | 4.05M; 1.81M; 1.86M | none found | very large models; with a 30k schedule quality drops to 26.01 dB |
| SprintGS | arXiv, 2026-11-25 (CC BY 4.0 paper) | 2611.33796 | code URL not captured | on FastGS + Faster-GS: scheduled tile culling, convergence-aware pruning, shuffle-efficient backward pass, loss fused into the forward pass | 13-scene average 27.38 dB (FastGS-Base 27.31); DL3DV-1K at 960×540 28.51 dB | 13-scene average 172 s → 80 s (Base), 283 s → 156 s (Big, 27.78 dB); DL3DV 141.8 s → 63.3 s; GPU model not captured | 0.318M (13-scene); 0.14M (DL3DV) | plugs into Taming-3DGS (345 → 125 s), DashGaussian (334 → 193 s), SkipGS (161 → 76 s), PGSR on T&T (3263 → 618 s, F 0.560 vs 0.557, 0.43M) | culling schedule tied to total iterations; fused loss assumes a plain mean of per-pixel terms, so per-pixel weights or extra losses need adapting |
| Faster-GS | arXiv 2026-02-10, cited as CVPR 2026 | 2602.09999 | project page fhahlbohm.github.io/faster-gaussian-splatting | consolidates implementation-level optimizations of the 3DGS trainer | same quality as baseline | up to 5x faster training | unchanged | its backward-pass ideas were contributed to Brush 0.3 (2025) | none captured |
| HiGS (NVIDIA) | arXiv 2026-05-29 (rendering), 2026-11-24 (differentiable) | 2606.00352, 2611.31918 | inference path in gsplat main (experimental) | macro-tile partitioning + fine render tiles, fused optimizer, FP16 parameters and BF16 moments with stochastic rounding, deferred appearance updates | PSNR within 0.10 dB of gsplat at Gaussian count within 0.02M | steady-state step 1.64 ms vs Faster-GS 4.45 ms, gsplat 10.20 ms, 3DGS 20.44 ms; garden 61.5 s vs 404.8 s for gsplat; 1.6–1.9x less memory; GPU not captured | same as gsplat densification | gsplat experimental inference-only path since May 2026; training path integration not verified | none captured |
| Efficient Confidence-Aware Densification | arXiv, 2026-10-09 | 2610.13541 | not captured | inside the MCMC fixed-budget framework: error-driven sampling (absolute gradients + SSIM error + learned confidence), relocates primitives with lowest maximum blending weight | garden at 500k: 27.13 vs 26.39 dB for MCMC; beats MCMC at every budget | under 3 min at 500k on Mip-NeRF360 (ConeGS: 14 min) | fixed budget | none found | none captured |
| ConeGS | 3DV 2026 oral (arXiv Nov 2025) | 2511.06810 | not captured | iNGP proxy depth; inserts Gaussians along pixel cones at high-error pixels | strong at low budgets | 14 min (as reported by 2610.13541) | low budgets | none found | needs a proxy field |
| Unified Loss-Aware Density Control | NeurIPS 2026, 2026-11-01 | 2611.02044 | not captured | Taylor surrogates for split / clone / opacity decay | T&T 24.20 dB | 47.5 min vs 32.5 min for 3DGS on an A6000 (slower) | 1.04M | none found | slower training |
| SkipGS | ECCV 2026 (arXiv 2026-03-09) | 2603.08997 | github.com/ASU-ESIC-FAN-Lab/SkipGS, MIT | skips backward passes after densification ends | unchanged | −23.1% training time on Mip-NeRF360 | unchanged | standalone | none captured |

- FastGS: CVPR 2026 Highlight, MIT license, 1,327 stars, last push 2026-03-23 — [github.com/fastgs/FastGS, checked 2026-12-09](https://github.com/fastgs/FastGS); per-scene 1.6–2.5 min with 0.2–0.7M Gaussians in the paper — [arXiv 2511.04283v3](https://arxiv.org/html/2511.04283v3)
- Structure-aware densification on a single H100: Mip-NeRF360 52.96 s with 4.05M Gaussians (27.25 / 0.821 / 0.197), against 3DGS 972.9 s, Taming-Budget 277.1 s, DashGaussian 323.9 s, FastGS-Base 143.7 s on the same GPU; 3k iterations; the method depends on the accelerated position learning-rate schedule — [arXiv 2604.28016, 2026-04-30](https://arxiv.org/abs/2604.28016)
- SprintGS: all numbers in the table; all runs are 30k iterations — [arXiv 2611.33796, 2026-11-25](https://arxiv.org/abs/2611.33796)
- Faster-GS: up to 5x faster at the same quality — [arXiv 2602.09999, 2026-02-10](https://arxiv.org/abs/2602.09999); [project page](https://fhahlbohm.github.io/faster-gaussian-splatting)
- HiGS: step times, garden 61.5 s vs 404.8 s, memory 1.6–1.9x lower — [arXiv 2611.31918, 2026-11-24](https://arxiv.org/abs/2611.31918); rendering paper — [arXiv 2606.00352, 2026-05-29](https://arxiv.org/abs/2606.00352)
- The confidence-aware densification paper states that 3DGS-MCMC "is now the de facto standard for prior-free densification under a fixed primitive budget" but concentrates primitives in the foreground — [arXiv 2610.13541, 2026-10-09](https://arxiv.org/abs/2610.13541)
- ConeGS — [arXiv 2511.06810](https://arxiv.org/abs/2511.06810); Unified Loss-Aware Density Control — [arXiv 2611.02044, 2026-11-01](https://arxiv.org/abs/2611.02044); SkipGS, labelled ECCV 2026, MIT — [arXiv 2603.08997](https://arxiv.org/abs/2603.08997), [repository, checked 2026-12-09](https://github.com/ASU-ESIC-FAN-Lab/SkipGS)
- "Counting Contributions, Not Views" (ACCV 2026 oral): occlusion-aware densification statistics on StopThePop (2024) — [arXiv 2610.27108](https://arxiv.org/abs/2610.27108); [code](https://github.com/MarcelRogge/occlusion-aware-3dgs)
- AdpSplit: error-driven adaptive split, −9.2 to −22.3% training time on accelerated pipelines including FastGS — [arXiv 2605.06876, May 2026](https://arxiv.org/abs/2605.06876)
- Optimizers: 3DGS²-TR, diagonal-Hessian (Hutchinson) trust-region optimizer, O(n), 50% fewer iterations than Adam, shown without densification — [arXiv 2602.00395, 2026-01-30](https://arxiv.org/abs/2602.00395); scene-distribution-aware second-order optimization (ACCV 2026, id only) — [arXiv 2611.33698](https://arxiv.org/abs/2611.33698); AdamW-GS / "A Step to Decouple Optimization in 3DGS" (ICLR 2026): Sparse Adam and re-stated regularization — [arXiv 2601.16736](https://arxiv.org/abs/2601.16736); SHrank, memory-efficient SH optimizer with 3.3x static memory reduction — [arXiv 2611.38391](https://arxiv.org/abs/2611.38391)
- TileGS (Pacific Graphics 2026): 1.44x rasterization-kernel speedup over gsplat on an RTX 4090 — [arXiv 2609.03613](https://arxiv.org/abs/2609.03613)
- Other 2026 speed or densification papers (id only): SSF-GS [2611.35382](https://arxiv.org/abs/2611.35382); ACD-GS [2610.39399](https://arxiv.org/abs/2610.39399); ReorgGS [2605.08739](https://arxiv.org/abs/2605.08739); Laplacian Frequency Hierarchies (Pacific Graphics 2026) [2609.03334](https://arxiv.org/abs/2609.03334); ElsaGS [2611.22059](https://arxiv.org/abs/2611.22059); GS² [2604.01884](https://arxiv.org/abs/2604.01884); Flux-GS (ECCV 2026) [2606.30017](https://arxiv.org/abs/2606.30017)
- Initialization interacts with densification: across 6 initializations × 5 densification strategies, MCMC was the most robust to initialization noise (ScanNet++ 22.52 → 22.34 dB at 10% noise) — [arXiv 2603.20714, ACCV 2026](https://arxiv.org/abs/2603.20714)
- gsplat's own 2026 speed work: faster rasterization (about 30% on the 3DGUT MCMC path on an A100, June 2026), sparse active-tile 3DGS rasterization and faster 3DGS/3DGUT kernels (July 2026), native CUDA MCMC noise injection (May 2026) — [gsplat README, read 2026-12-09](https://github.com/nerfstudio-project/gsplat)

### Inferences
- The reported one-minute results are for 150–300 images at roughly 1–1.6 megapixels on an H100-class GPU. The target scan has 59 images at 0.58 megapixels, i.e. several times fewer pixels per epoch, so the per-iteration cost drops; whether that offsets the GB10's lower throughput is unknown and must be measured.
- With a dense, metric initialization from the existing depth and triangulation, densification matters far less than in these benchmarks (they start from sparse SfM points). The cheapest plan consistent with the evidence is: dense init → short schedule (3k–7k iterations, accelerated position learning rate as in 2604.28016) → little or no densification → pruning. That removes the part of the pipeline where the 2026 methods differ most.
- Model size is a selection criterion for the three.js viewer: structure-aware densification's 4M Gaussians is unsuitable; FastGS/SprintGS-class models (0.14–0.4M) or a fixed MCMC cap are appropriate.
- SprintGS's fused loss assumes a plain per-pixel mean; a pipeline that adds depth, normal, mask or plane terms (as the target system would) cannot use that part unchanged. Its tile-culling and pruning parts are independent of this.
- Second-order optimizers (3DGS²-TR and the ACCV paper) are shown without densification or as research code; with a dense init and no densification they are the most relevant "fewer iterations" option, but there is no evidence of wall-clock gains over the fused-kernel trainers.
- HiGS is the largest single speed factor reported (about 6.6x over gsplat on garden) and comes from the gsplat maintainers' organization, but only the inference path is in gsplat today; planning around its training path would be speculative.

### Gaps
- No source reports training time for a small close-range tabletop capture (tens of images, sub-megapixel), nor any timing on DGX Spark / GB10 or other ARM64 CUDA hardware.
- GPU model for SprintGS and HiGS timings, and the code URL and license for SprintGS, structure-aware densification, confidence-aware densification and Unified Loss-Aware Density Control were not captured.
- Whether FastGS, SprintGS or Faster-GS custom CUDA rasterizers build on aarch64 was not checked.
- Turbo-GS (named in the question) and any 2026 successor to 3DGS-LM specifically were not found or not checked.
- No head-to-head of these fast trainers under a fixed 30 s or 60 s wall-clock budget was found; papers fix iterations, not seconds.

## 3. Priors and regularizers in 2026 for sparse or narrow-baseline captures (depth/normal priors, planarity, floaters, anti-aliasing, appearance, lens distortion, opacity/scale regularization for view extrapolation)

### Takeaway
The 2026 regularizer literature converges on two points relevant here: treat depth as uncertain evidence rather than a hard target at narrow baselines (probabilistic depth, adaptive near plane, scene scale from depth instead of camera extent), and gate or attenuate primitives by how well they are actually triangulated (angular-support scores, neighbourhood PCA). For appearance, PPISP replaced bilateral grids in gsplat; for distortion, 3DGUT (2025) with 2026 extensions is the toolkit path; no clear 2026 per-scene successor to Mip-Splatting was found.

### Cited Findings

Narrow baseline and depth priors
- "When 3DGS Meets Narrow Baselines" (NBGS): sets the scene scale from median depth instead of camera extent (which otherwise causes pruning collapse), models sparse inverse depth as normal distributions with CDF-based ray supervision, and uses an adaptive per-camera near plane because a fixed z ≤ 0.2 cutoff discards foreground and over-smooths through the Mip filter; 32.01 dB vs Mip-Splatting (2024) 30.63 dB; δ1.25 72.5%; 15k iterations; hard depth regularization (DDGS) scored below RGB-only when depth was uncertain; wide-baseline generalization not verified by the authors — [arXiv 2611.36925, 2026-11-27](https://arxiv.org/abs/2611.36925)
- StereoGS (ECCV 2026): virtual stereo pairs with foundation stereo depth and gradient-aware opacity decay — [arXiv 2606.30545](https://arxiv.org/abs/2606.30545)
- G4Splat (ICLR 2026): plane-derived metric depth combined with a video-diffusion prior — [arXiv 2510.12099](https://arxiv.org/abs/2510.12099)
- 2D-SuGaR and GVGS use monocular depth/normal priors with calibration (clustering-based pruning; quadtree-calibrated depth) — [arXiv 2605.00569](https://arxiv.org/abs/2605.00569); [arXiv 2601.20331](https://arxiv.org/abs/2601.20331)
- LichtFeld Studio v0.5.4: normal-guided training with auto-generated normal priors; depth and normal supervision also with GUT and fisheye cameras — [lichtfeld.io, 2026-10-09](https://lichtfeld.io/blog/release-lichtfeld-studio-v0-5-4/)

Support-aware and planarity regularizers, floater removal
- EGSplat: a per-primitive Angular Support Score (visibility, pairwise parallax, baseline-to-depth ratio) gates position/scale/rotation updates and densification and attenuates the final opacity of weakly supported primitives; needs a MASt3R scaffold; 30k iterations on an RTX 4090; +0.42 dB T&T, +1.63 dB DL3DV, +1.05 dB Mip-NeRF360 over the best sparse-view baselines; stated limitation: scaffold and pose errors propagate, and narrow baselines give little parallax — [arXiv 2612.05541, 2026-12-03](https://arxiv.org/abs/2612.05541); [project page](https://tanveeryounis.github.io/EGSplat/)
- PCAsplat: local-PCA neighbourhood regularizer that also updates Gaussians not visible in the current view; anti-floater — [arXiv 2610.11011](https://arxiv.org/abs/2610.11011)
- GSPrior: self-fused TSDF band removes or projects off-surface Gaussians — [arXiv 2603.19682, CVPR 2026](https://arxiv.org/abs/2603.19682)
- TIDI-GS: floater-pruning plug-in — [arXiv 2601.09291, Jan 2026](https://arxiv.org/abs/2601.09291); SSA-3DGS (WACV 2027): screen-space artifacts — [arXiv 2607.05598](https://arxiv.org/abs/2607.05598)
- Sparse-view regularizers (id only): Stage-wise Lineage-aware Dropout [2611.17752](https://arxiv.org/abs/2611.17752); Fisher-information guidance [2606.20842](https://arxiv.org/abs/2606.20842); HeroGS [2603.01099](https://arxiv.org/abs/2603.01099); D3GS [2609.22941](https://arxiv.org/abs/2609.22941); GSPotential (Pacific Graphics 2026) [2608.29346](https://arxiv.org/abs/2608.29346); Sparse-GS2Mesh [2610.04203](https://arxiv.org/abs/2610.04203); PanoPlane [2605.14135](https://arxiv.org/abs/2605.14135)
- Loss-side regularization alone is weak against extrapolation: "Mind the Gap" reports that "loss-side regularization yields only marginal gains", while coverage-guided view selection helped in 31 of 40 cases; higher SH degrees hurt extrapolation on 3 of 9 scenes — [arXiv 2607.01556, 2026-07-02](https://arxiv.org/abs/2607.01556)

Appearance and exposure
- PPISP (NVIDIA): physically plausible ISP correction with a controller that predicts corrections for novel views — [arXiv 2601.18336, 2026-01-26](https://arxiv.org/abs/2601.18336); [project page](https://research.nvidia.com/labs/sil/projects/ppisp/)
- gsplat integrated PPISP in January 2026 "as an alternative way of bilateral grid to compensate the training views"; since July 2026 it works with both the default and MCMC strategies — [gsplat README, read 2026-12-09](https://github.com/nerfstudio-project/gsplat)
- LichtFeld Studio v0.5.4 lists appearance correction and GUT exposure correction — [lichtfeld.io, 2026-10-09](https://lichtfeld.io/blog/release-lichtfeld-studio-v0-5-4/)

Lens distortion
- 3DGUT (CVPR 2025) is in gsplat; it trains directly on distorted images (pinhole with `radial_coeffs`, `tangential_coeffs`, `thin_prism_coeffs`; fisheye; f-theta; rolling shutter) with `--with_ut --with_eval3d`, and "in gsplat we only support MCMC densification strategy for 3DGUT" — [gsplat docs/3dgut.md, read 2026-12-09](https://raw.githubusercontent.com/nerfstudio-project/gsplat/main/docs/3dgut.md)
- 2026 gsplat 3DGUT extensions: external distortion (PR #886), optional per-ray inputs with gradients, ray-normal outputs (March), sensors library with pinhole / FTheta / fisheye / LiDAR (June), orthographic camera for 3DGUT (July) — [gsplat README, read 2026-12-09](https://github.com/nerfstudio-project/gsplat)
- GOFish handles fisheye beyond 180° with calibrated mip filtering — [arXiv 2610.37818](https://arxiv.org/abs/2610.37818)

Anti-aliasing
- GGGS keeps the Mip-Splatting (2024) 3D filter and drops the 2D filter — [arXiv 2601.17835](https://arxiv.org/abs/2601.17835)
- gsplat added the AccuTile conservative ellipse tile test (PR #927) in April 2026 — [gsplat README, read 2026-12-09](https://github.com/nerfstudio-project/gsplat)
- 2026 anti-aliasing work found is outside per-scene static 3DGS: AA-Splat (feed-forward) [2603.29394](https://arxiv.org/abs/2603.29394); MipSLAM (ICRA 2026) [2603.06989](https://arxiv.org/abs/2603.06989); alias-free 4DGS (ECCV 2026) [2608.21828](https://arxiv.org/abs/2608.21828)

Generative or feed-forward repair of unseen views (outside a 1-minute budget, listed for completeness)
- Spectral fusion with feed-forward priors (the prior is trusted at low frequencies, the Gaussians at high) — [arXiv 2611.31428](https://arxiv.org/abs/2611.31428), [project](https://linwk20.github.io/spectral-fusion-gs/); GeoFix, DL3DV 20.44 vs 18.13 dB — [arXiv 2612.08438](https://arxiv.org/abs/2612.08438); FreeFix [2601.20857](https://arxiv.org/abs/2601.20857); ArtiFixer (NVIDIA) [2603.00492](https://arxiv.org/abs/2603.00492); Filling the Unseen (ACM MM 2026) [2609.13262](https://arxiv.org/abs/2609.13262); GSCompleter [2604.20155](https://arxiv.org/abs/2604.20155); GaussFusion (CVPR 2026) [2603.25053](https://arxiv.org/abs/2603.25053); VidSplat (SIGGRAPH 2026) [2605.11424](https://arxiv.org/abs/2605.11424); ExtraGS [2607.12785](https://arxiv.org/abs/2607.12785) (all id only except where numbers are given)

### Inferences
- The target capture is exactly the regime NBGS describes: the camera is 50–215 mm from the surface, so a default near-plane cutoff or a scene scale derived from camera extent can silently prune or blur the foreground. Both are worth checking in the current pipeline before changing the method.
- NBGS's finding that a hard depth loss can be worse than RGB-only when depth is uncertain suggests weighting the existing depth loss by confidence (triangulated points strong, filled-in monocular depth weak) instead of a uniform L1.
- EGSplat's mechanism can be reproduced without MASt3R in the target system, because poses are known: count, per Gaussian, the views that see it and the parallax between them, and fade primitives supported by one ring only. This targets the smear seen from the chase camera directly (primitives that are well constrained in image space but not along the viewing ray).
- Mild distortion at f≈632 px can be handled either by undistorting the 59 images once (free, keeps every strategy available) or by 3DGUT (ties gsplat to the MCMC strategy). With a refined distortion model already estimated, undistortion is the lower-risk choice.
- PPISP is useful only if exposure or white balance varies across the scan; with a fixed-exposure wrist camera and SH degree 0 it would mostly absorb view-dependent shading, which may or may not be wanted. Its novel-view controller is the part that matters for an unseen chase viewpoint.
- Keeping SH degree 0 is supported by the extrapolation evidence (higher degrees hurt on 3 of 9 scenes); it is not a limitation to fix.

### Gaps
- No 2026 per-scene method was found that explicitly regularizes Gaussian scale or opacity for view extrapolation and reports off-trajectory numbers, other than EGSplat.
- No 2026 per-scene anti-aliasing successor to Mip-Splatting (2024) was found; whether Mip-Splatting's 3D filter is the current recommended practice in gsplat (`antialiased` mode) was not re-verified in 2026 docs.
- No source evaluates planarity priors on a desk-with-paper scene; evidence for flat textureless planes is from ScanNet++ walls and ceilings only.
- PPISP license, and quantitative comparison with bilateral grids on small indoor captures, were not captured.
- Most sparse-view regularizer entries are id only; their numbers and code availability were not read.

## 4. State of gsplat and comparable toolkits at the end of 2026 (versions, strategies, rasterizers, 2DGS / 3DGUT / MCMC support, ARM64/CUDA build status, recommended default recipe)

### Takeaway
gsplat's latest tagged release is still v1.5.3 (July 2025); the 2026 work (PPISP, 3DGUT extensions, sparse and multi-GPU rasterization, HiGS inference path, CUDA 13 support, PyTorch 2.7+ requirement) lives on `main` as an unreleased "v1.6.0". It offers 3DGS, 2DGS and 3DGUT rasterizers with Default and MCMC strategies and none of the 2026 research densifiers or surface methods; its docs do not publish a "2026 default recipe", and no source confirms a DGX Spark / aarch64 build.

### Cited Findings

gsplat
- Latest tagged release v1.5.3 (2025-07-04); the README describes v1.6.0 as changes on `main` since the v1.5.3 tag, not yet on PyPI; Apache-2.0; about 6.0k stars — [gsplat README, read 2026-12-09](https://github.com/nerfstudio-project/gsplat)
- 2026 changelog on `main` (v1.6.0): January, PPISP; March, 3DGUT extensions (external distortion PR #886, per-ray inputs with gradients, ray-normal outputs), LiDAR rasterization, TorchScript-oriented deployment of camera models; April, AccuTile (PR #927) and NCore v4; May, experimental inference-only HiGS path (`from gsplat.experimental import render_scene, GaussianInferenceScene`, fp16 packing) and native CUDA MCMC perturbation; June, sensors library, about 30% faster rasterization on the 3DGUT MCMC path (A100), Gaussian-ID rasterization, SH with arbitrary channels and fp16, CUDA 13 and NumPy 2 support, ahead-of-time build and test CI; July, sparse (active-tile) 3DGS rasterization forward and backward, multi-GPU dense 3DGS, PPISP with both strategies, faster 3DGS/3DGUT kernels, orthographic camera for 3DGUT, fused SE(3) operations, more configurable MCMC perturbation and relocation, PyTorch 2.7+ required, CUDA 12.8 and 13.2 build compatibility; August, SH split into diffuse and view-dependent operators — [gsplat README, read 2026-12-09](https://github.com/nerfstudio-project/gsplat)
- Rasterizers and strategies: 3DGS-MCMC added by PR #238 (v1.1.0), 2DGS by PR #208 (v1.4.0); 3DGUT integrated April 2025 and batching May 2025 (v1.5.x) — [gsplat releases](https://github.com/nerfstudio-project/gsplat/releases); [gsplat README](https://github.com/nerfstudio-project/gsplat)
- 3DGUT in gsplat supports only the MCMC strategy — [gsplat docs/3dgut.md, read 2026-12-09](https://raw.githubusercontent.com/nerfstudio-project/gsplat/main/docs/3dgut.md)
- MCMC strategy defaults: `MCMCStrategy(cap_max=1_000_000, noise_lr=5e5, refine_start_iter=500, refine_stop_iter=25000, refine_every=100, min_opacity=0.005)` — [gsplat API reference mirrored in AMD ROCm docs 25.11](https://rocm.docs.amd.com/projects/gsplat/en/docs-25.11/reference/gsplat-api-reference.html)
- Documented recipe: the docs' COLMAP example only shows `simple_trainer.py default`, which reproduces the official 3DGS (2023) settings — [docs.gsplat.studio COLMAP example, read 2026-12-09](https://docs.gsplat.studio/main/examples/colmap.html)
- Installation: `pip install gsplat` compiles the CUDA code on first run; precompiled wheels exist only "for both linux and windows on certain python-torch-CUDA combinations"; the README claims up to 4x less GPU memory and up to 15% less training time than the official 3DGS implementation — [gsplat README, read 2026-12-09](https://github.com/nerfstudio-project/gsplat)

ARM64 / DGX Spark context (not gsplat-specific)
- DGX Spark needs the CUDA 13.0 SBSA toolkit-only runfile install to avoid driver conflicts on Ubuntu 24.04 ARM64 — [NVIDIA developer forum, Nov 2025](https://forums.developer.nvidia.com/t/dgx-spark-cuda-install-pitfalls-on-ubuntu-24-04-arm64-fixed/349881)
- PyTorch 2.11 made aarch64 CUDA wheels the default on PyPI — [gpuwerk.com DGX Spark PyTorch guide, Nov 2026](https://gpuwerk.com/dgx-spark/guides/pytorch-on-dgx-spark/) (third-party guide, not an official NVIDIA or PyTorch source)
- Many compiled Python packages lack aarch64 wheels on DGX Spark — [NVIDIA developer forum, Nov 2025](https://forums.developer.nvidia.com/t/architecture-and-library-compatibility-on-aarch64/350389)

Other toolkits
- nerfstudio: latest release is v1.1.5, published 2024-11-11 (requires gsplat ≥ 1.3.0; splatfacto uses the gsplat strategy interface); no 2026 release — [nerfstudio releases, checked 2026-12-09](https://github.com/nerfstudio-project/nerfstudio/releases/latest)
- Brush: latest release v0.3.0, published 2025-09-14; Apache-2.0; repository still active (last push 2026-12-08); binaries only for Apple Silicon macOS, x64 Windows and x64 Linux; trains with an "MCMC-like" variant that still grows splats automatically with an optional cap; uses `init.ply` as initialization when present; LPIPS loss; backward-pass speedups contributed by the Faster-GS author — [Brush v0.3.0 release notes](https://github.com/ArthurBrussee/brush/releases/tag/v0.3.0); [repository, checked 2026-12-09](https://github.com/ArthurBrussee/brush)
- Brush v0.3.0 is still the version bundled by third parties in November 2026 (Voyager's Vauss research preview is built on Brush) — [radiancefields.com Brush page](https://radiancefields.com/platforms/brush)
- LichtFeld Studio v0.5.4 (2026-10-09): up to 3x faster training than v0.5.3 with lower VRAM; normal-guided training; MRNF trainer improvements (far field, opacity handling, pruning, initialization); GUT improvements (quality, exposure correction, undistortion); appearance correction; exports PLY, SOG, SSOG, SPZ, USD, glTF/GLB and an HTML viewer; v0.5.5 is announced to integrate SfM — [lichtfeld.io, 2026-10-09](https://lichtfeld.io/blog/release-lichtfeld-studio-v0-5-4/)
- LichtFeld Studio is GPLv3; official binaries are Windows only, with source builds for Windows and Linux — [lichtfeld.io](https://lichtfeld.io/)
- Other late-2026 items: fVDB 0.7.0 with public Gaussian-splatting kernels; PFTrack 26.11.27 with native splat training; TerraView 0.2.0, a WebGPU three.js SDK loading .ply / .splat / .spz — [radiancefields.com news, 2026-12-02](https://radiancefields.com/)

### Inferences
- gsplat on `main` is likely buildable on the DGX Spark: it compiles its CUDA code at install time, supports CUDA 13 since June 2026 and CUDA 13.2 since July 2026, and PyTorch ships aarch64 CUDA wheels. This is an inference from separate facts; no source shows it done, and the precompiled wheels are unlikely to cover aarch64.
- Because v1.6.0 is unreleased, using the 2026 features means installing from the Git `main` branch and pinning a commit; PyPI `gsplat` gives the July 2025 feature set (2DGS, 3DGUT, MCMC, no PPISP, no sparse rasterization).
- In the absence of a documented 2026 recipe, the nearest thing to a "maintainer default" is what the benchmarks scripts exercise: MCMC strategy with a fixed cap (1M in the 3DGUT benchmark name `benchmark_mcmc_1M_3dgut`), optionally 3DGUT and PPISP. For the target scene a much smaller cap (order 0.1–0.3M) follows from section 2.
- Brush and LichtFeld are application-style trainers; Brush's lack of an aarch64 Linux binary and LichtFeld's GPLv3 license and Windows-only binaries make them less convenient than gsplat for an embedded Python service on the Spark. Brush does accept a dense `init.ply`, which matches the "dense init" recommendation.
- nerfstudio is effectively frozen at its 2024 state and should not be the integration point for 2026 features.

### Gaps
- No source found confirming gsplat (or Brush, LichtFeld, FastGS) built or benchmarked on DGX Spark / GB10 / aarch64 Linux.
- gsplat docs contain no explicit recommended 2026 training recipe; whether `examples/simple_trainer.py` defaults changed in 2026 (e.g. default strategy, SH schedule, PPISP on by default) was not verified from the source.
- Whether HiGS's differentiable (training) path is or will be in gsplat was not verified; only the inference path is documented.
- PostShot's 2026 status was not checked. LichtFeld's ARM64 support is not stated.
- The gsplat API reference used for `MCMCStrategy` defaults is an AMD ROCm mirror (docs 25.11), not the upstream page; defaults on `main` may differ after the July 2026 MCMC changes.

## 5. Which 2026 benchmarks or papers measure extrapolated novel views, and which methods lead there?

### Takeaway
2026 has explicit evidence that interpolation benchmarks overstate quality: "Mind the Gap" measures a 3–12 dB drop from interpolated to extrapolated views for 3DGS-family methods, attributes about 62% of it to the diffuse/geometry proxy, and finds that neither MCMC nor Mip-Splatting nor loss-side regularizers close it. The per-scene methods that report off-trajectory gains are EGSplat (support-aware gating) and dense initialization; larger gains come from generative or feed-forward repair, which does not fit a 1-minute budget. There is no public extrapolation leaderboard yet.

### Cited Findings
- "Mind the Gap" (AMD) uses a matched-count protocol: every-8th-image holdout (interpolation) versus a contiguous azimuth sector held out (extrapolation). Interpolation–extrapolation gap: 3–12 dB overall; real captures 3.2–11.1 dB with mean 5.84 dB for official 3DGS and gsplat; generated-view scenes mean 8.4 dB — [arXiv 2607.01556, 2026-07-02](https://arxiv.org/abs/2607.01556)
- Same paper, by method on generated scenes: 3DGS 7.95 dB, Mip-Splatting (2024) 8.38 dB, 3DGS-MCMC (2024) 8.87 dB mean gap; Instant-NGP shows a 3.7 dB gap — [arXiv 2607.01556](https://arxiv.org/abs/2607.01556)
- Same paper, decomposition: 62% of the gap is in the diffuse / geometry-proxy component and 38% in view-dependent colour; higher SH degrees hurt extrapolation on 3 of 9 scenes; per-image quality correlates with distance to the nearest training view (r = −0.58); "loss-side regularization yields only marginal gains"; coverage-guided view selection helps in 31 of 40 cases; the benchmark toolkit was not yet released — [arXiv 2607.01556](https://arxiv.org/abs/2607.01556)
- EGSplat evaluates off-trajectory views explicitly (more than 15° from the nearest training view). With hemisphere-clustered training cameras it loses 1.48 dB versus 3.74 dB for vanilla 3DGS; overall +0.42 dB (T&T), +1.63 dB (DL3DV), +1.05 dB (Mip-NeRF360) over the best sparse-view baselines — [arXiv 2612.05541, 2026-12-03](https://arxiv.org/abs/2612.05541)
- "The Role of Initialization in 3DGS" (ACCV 2026) reports that dense initialization barely changes on-trajectory metrics but improves generalization to off-trajectory views and geometry, across 6 initializations × 5 densification strategies — [arXiv 2603.20714](https://arxiv.org/abs/2603.20714)
- NBGS studies the narrow-baseline regime (all cameras close together) and reports 32.01 dB versus 30.63 dB for Mip-Splatting; it does not verify wide-baseline or extrapolated-view behaviour — [arXiv 2611.36925, 2026-11-27](https://arxiv.org/abs/2611.36925)
- Generative / feed-forward approaches reporting extrapolated or unseen-region quality: GeoFix, DL3DV 20.44 vs 18.13 dB — [arXiv 2612.08438, Dec 2026](https://arxiv.org/abs/2612.08438); spectral fusion with feed-forward priors — [arXiv 2611.31428](https://arxiv.org/abs/2611.31428); LiDAR-EVS (extrapolated view synthesis for driving, id only) — [arXiv 2603.14763](https://arxiv.org/abs/2603.14763); ExtraGS (id only) — [arXiv 2607.12785](https://arxiv.org/abs/2607.12785); ReconSplat (ECCV 2026, feed-forward, id only) — [arXiv 2608.28895](https://arxiv.org/abs/2608.28895)
- Robot-related 2026 work touching unseen viewpoints (id only): Robot-Aligned 3DGS for wrist-camera VLA policies — [arXiv 2610.35626](https://arxiv.org/abs/2610.35626); SplatCtrl (ICRA 2026) — [arXiv 2607.08948](https://arxiv.org/abs/2607.08948); MVM-IOD, a robot-arm hemisphere dataset — [arXiv 2606.16638](https://arxiv.org/abs/2606.16638)
- SplatAtlas benchmark was listed on 2026-12-03 — [radiancefields.com papers](https://radiancefields.com/papers) (content not read)

### Inferences
- The target display viewpoint (behind and above the arm, never captured, with all training views oblique-down from close range) is a textbook extrapolation case; by "Mind the Gap" a loss of several dB relative to held-out scan views is the expected baseline behaviour of any 2023–2024-style pipeline, not a bug in the current one.
- Since the largest share of the gap is the geometry proxy and correlates with distance to the nearest training view, the two levers with evidence behind them are: (1) geometry that is right independent of view (dense metric init, plane-anchored desk, support-aware fading of badly triangulated primitives), and (2) capture coverage. Adding even a few scan poses that look from farther back or higher (toward the chase-camera direction) is supported by the coverage-guided result (31/40) more strongly than any change of densifier or loss.
- Changing the densification strategy to MCMC, or adding Mip-Splatting filtering, should not be expected to improve the chase view; in the one study that measured it they were slightly worse at extrapolation.
- Internal evaluation should hold out a contiguous sector or a whole ring (for example the farthest ring) rather than every n-th image, otherwise improvements to the chase view will be invisible in the metrics.
- Generative repair is the only family reporting multi-dB extrapolation gains, but it adds a video-diffusion or feed-forward model and minutes of compute, and it invents content; for an industrial monitoring screen that must show what is actually there, hallucinated fill is a liability that would at least need marking.

### Gaps
- No public leaderboard or released toolkit for extrapolated-view evaluation was found; "Mind the Gap" states its toolkit is not yet released, and SplatAtlas was not read.
- "Mind the Gap" tested only 2023–2024 methods (3DGS, Mip-Splatting, 3DGS-MCMC, Instant-NGP); no source measures the 2026 surface methods (GGGS, TGAM-GS, GSPrior) or 2026 fast trainers (FastGS, SprintGS, structure-aware densification) under an extrapolation protocol, so "which 2026 per-scene method leads at extrapolation" has no direct answer beyond EGSplat's self-reported numbers.
- No benchmark covers the specific geometry of the target system (close-range oblique-down rings, top-down or behind-above test views); the closest are hemisphere-clustered cameras (EGSplat) and azimuth-sector holdout (Mind the Gap).
- Whether 2DGS-style surfels extrapolate better than 3D Gaussians at equal geometry accuracy was not found measured in 2026.
