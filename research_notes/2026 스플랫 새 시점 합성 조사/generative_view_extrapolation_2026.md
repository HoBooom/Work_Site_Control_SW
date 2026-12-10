# Generative priors for far-viewpoint rendering of reconstructed 3D scenes (2026): artifact fixing, view extrapolation, completion of unseen regions for Gaussian splats

Research date: 2026-12-09. Only 2026 work counts as a candidate; 2024-2025 work is labelled as lineage. Nothing was downloaded or run. Numbers are as reported by the cited source on the hardware it names; none were measured on a DGX Spark. "Unverified" means I could not find a primary source for that field in this session.

Reading conventions used below:
- "Per-frame" = one forward pass on one rendered image. "Loop" = render pseudo-views, fix them, then re-optimise the 3D representation.
- arXiv ids are given as `YYMM.NNNNN`; the link is the source for the abstract-level claims on that row.

## What succeeded Difix3D+ (CVPR 2025), GenFusion, 3DGS-Enhancer, ViewCrafter, CAT3D, ViewExtrapolator, GaussianObject-style repair in 2026? Which are open-source with weights, and how fast are they (seconds per image)?

### Takeaway
The 2026 line splits in two: (1) single-step image fixers kept alive by NVIDIA (Fixer on Cosmos-Predict-0.6B, tens of ms per frame, open commercial-use weights) and (2) few-step causal video fixers that also invent unseen content (ArtiFixer, SIGGRAPH 2026, and its followers FixAnything, ViPFixer, GeoFix, SyncFix) at roughly 0.03-2.3 s per frame. ArtiFixer and FixAnything have public code and weights; ArtiFixer's weights are research-only, Fixer's are not.

### Cited Findings

#### Lineage (not 2026 candidates)
- Difix3D+ (CVPR 2025, arXiv 2503.01774): single-step image diffusion "Difix" cleans rendered novel views; used twice, to clean pseudo-training views that are distilled back into 3D, and as a render-time enhancer. Pseudo-views are obtained by pose interpolation, moving gradually from reference poses to target poses. — [NVIDIA project page](https://research.nvidia.com/labs/toronto-ai/difix3d/)
- Difix weights: `nvidia/difix`, 0.9B params; model-card runtime 0.355 s (A100), 0.223 s (H100) per image. Code has nerfstudio and gsplat integrations. — [HF nvidia/difix](https://huggingface.co/nvidia/difix), [GitHub nv-tlabs/Difix3D](https://github.com/nv-tlabs/Difix3D)
- NVIDIA Fixer (V2 of Difix, released November 2025): Cosmos-Predict-0.6B base, 0.6B params, fixed 576x1024 input/output, single step; runtime 26.5 ms (H100), 50.6 ms (A100), 61.7 ms (H20), 87.8 ms (L40). Weights under the NVIDIA Open Model License, stated "ready for commercial/non-commercial use"; code Apache-2.0. Trained on an NVIDIA internal autonomous-driving image dataset; "trained on 3DGUT data and is highly adaptable to GS scenes". — [HF nvidia/Fixer](https://huggingface.co/nvidia/Fixer), [GitHub nv-tlabs/Fixer](https://github.com/nv-tlabs/Fixer)
- ViewExtrapolator (arXiv 2411.14208, 2024): Stable Video Diffusion refines radiance-field renders for view extrapolation, training-free. — [arXiv 2411.14208](https://arxiv.org/abs/2411.14208)
- GEN3C (CVPR 2025), Stable Virtual Camera / SEVA (ICCV 2025), HunyuanWorld-Voyager (2025), GSFixer (2025), GenFusion (2025), 3DGS-Enhancer (2024), CAT3D (NeurIPS 2024), ViewCrafter (2024) are the baselines that the 2026 papers below compare against. — [GEN3C repo](https://github.com/nv-tlabs/GEN3C), [SEVA page](https://stable-virtual-camera.github.io/), [ArtifactWorld tables](https://arxiv.org/abs/2604.12251), [AVM references](https://arxiv.org/abs/2611.23417)

#### 2026 fixers (render in, cleaned render out), with or without distillation back to 3D

| Name | Venue / date | arXiv | Code / weights / licence | Base model | Inputs | Speed (as reported) | 3D-consistent output? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ArtiFixer / ArtiFixer3D / ArtiFixer3D+ | SIGGRAPH 2026; arXiv 2026-02-28 | 2603.00492 | Code Apache-2.0 ([GitHub](https://github.com/nv-tlabs/ArtiFixer)); weights `nvidia/ArtiFixer` under the NVIDIA one-way non-commercial licence, "research and development only" ([HF card](https://huggingface.co/nvidia/ArtiFixer)) | Wan2.1 T2V 14B (~16.9B params), Wan2.1 1.3B (~1.68B), Cosmos3-Nano (~15.8B; FP32 checkpoint ~63.2 GB, BF16 transformer 31.6 GB) | Rendered RGB + opacity maps + camera ray maps + reference views + text prompt; needs intrinsics and poses | 4-step causal: 8.36 FPS (14B), 34.38 FPS (1.3B) on one GPU; 1 step: 29.42 / 86.75 FPS; ArtiFixer3D renders at native 3DGUT speed, 268 FPS ([paper](https://arxiv.org/abs/2603.00492)) | Video-consistent; ArtiFixer3D distils into a new 3DGUT reconstruction, which is explicitly 3D |
| FixAnything | ECCV 2026; arXiv 2026-08-24 | 2608.23549 | Code Apache-2.0 ([GitHub](https://github.com/kvuong2711/fix-anything)); LoRA weights ([HF](https://huggingface.co/kvuong2711/fix-anything)) | Wan2.1-I2V-14B + rank-64 LoRA | Rendered video along a trajectory + binary clean-pixel mask | 61 frames at 480x832 in 31 s on one H100 with 5 steps (10 steps 62 s, 50 steps 309 s) ([paper](https://arxiv.org/abs/2608.23549)); 0.78 s/frame as measured by ViPFixer ([ViPFixer Tab. 1](https://arxiv.org/abs/2612.09748)) | Video-consistent; trained with an SfM pose-accuracy reward (DPO) to support re-reconstruction |
| ViPFixer / ViPFixer3D | arXiv 2026-12-06 | 2612.09748 | Unverified (paper builds on ArtiFixer's released checkpoint) | ArtiFixer checkpoint + rank-64 LoRA + view-shift positional encoding | Renders, cameras, reference photos held in attention as "Anchored Photographic Memory" | 0.30 s/frame vs ArtiFixer 0.32 and FixAnything 0.78 in its Tab. 1; 0.46 s/frame on view-shift clips ([paper](https://arxiv.org/abs/2612.09748)) | Video-consistent; 3D-distilled variant follows ArtiFixer3D's recipe |
| GeoFix | arXiv 2026-12-05 | 2612.08438 | Paper refers to a "released checkpoint"; URL and licence unverified | Diffusion in the latent space of Depth Anything 3 (via GLD) | 3DGS render + all training views warped into the target camera + 4 or 8 nearest training views | 2.28 s/view (4 refs), 5.74 s/view (8 refs) on one RTX A5000 ([paper](https://arxiv.org/abs/2612.08438)) | Multi-view (up to 4 targets jointly); reports depth, semantic and reprojection consistency metrics |
| SyncFix | arXiv 2026-04 | 2604.11797 | Released checkpoints per GeoFix; licence unverified ([project page](https://syncfix.github.io/)) | Joint latent bridge matching over several views | Distorted renders (optionally sparse clean references) | 0.81 s/view on RTX A5000 as measured by GeoFix ([GeoFix](https://arxiv.org/abs/2612.08438)) | Joint multi-view denoising |
| FreeFix | arXiv 2026-01-28 | 2601.20857 | Unverified | Off-the-shelf SDXL or Flux, no fine-tuning | 3DGS renders + per-pixel confidence mask | Not reported; authors say the 3DGS update "is relatively slow" ([paper](https://arxiv.org/abs/2601.20857)) | Interleaved 2D-3D refinement (distils into the splat) |
| DiffusionHarmonizer | arXiv 2026-02-27 (NVIDIA) | 2602.24096 | Unverified | Cosmos 0.6B text-to-image, converted to a single-step, temporally conditioned enhancer | Rendered frame + previous frames | 212 ms/frame at 1024x576 on one H100 ([paper](https://arxiv.org/abs/2602.24096)) | Temporal consistency only (online post-process) |
| ArtifactWorld | arXiv 2604.12251 (v. 2026-09-29) | 2604.12251 | Code at [GitHub fyting/ArtifactWorld](https://github.com/fyting/ArtifactWorld) (licence unverified) | Frozen LTX-Video + two LoRAs (artifact heatmap predictor, restorer) | Rendered video + reference frames | Closed loop 113.3 min/scene, 46.3 GB on one A100; "Turbo" 48.8 min; Difix3D 27.8 min / 13.6 GB in the same table ([paper](https://arxiv.org/abs/2604.12251)) | Closed-loop reconstruction |
| SetDiff | arXiv 2026-01-12 | 2601.07540 | Unverified | Set-based multi-view diffusion with coordinate maps and Plucker rays | Variable numbers of reference and target views | Not reported in abstract | Joint multi-view; evaluated on EUVS, Para-Lane, nuScenes, DL3DV ([paper](https://arxiv.org/abs/2601.07540)) |
| GIFSplat | arXiv 2026-02-26 | 2602.22571 | Unverified | Feed-forward 3DGS with forward-only residual updates; frozen diffusion prior distilled into Gaussian-level cues | Sparse unposed views | "Second-scale inference", no test-time gradient optimisation; up to +2.1 dB PSNR over feed-forward baselines ([paper](https://arxiv.org/abs/2602.22571)) | Yes (output is a splat) |

- Other 2026 fixer / fix-and-distil papers found (abstract-level only, code unverified): One-Shot Refiner ([2601.14161](https://arxiv.org/abs/2601.14161)), Leveling3D ([2603.16211](https://arxiv.org/abs/2603.16211)), Difix3D-W for in-the-wild captures with transient masks ([2604.27422](https://arxiv.org/abs/2604.27422)), VidSplat, training-free video-diffusion completion ([2605.11424](https://arxiv.org/abs/2605.11424)), Sparse-to-Complete / S2C-3D, a diffusion model fine-tuned per scene ([2605.05664](https://arxiv.org/abs/2605.05664)), DualDiff3D with a render-refine-optimise loop ([2609.01516](https://arxiv.org/abs/2609.01516)), GAPS ([2609.23436](https://arxiv.org/abs/2609.23436)), Bi-FlowGS ([2609.17039](https://arxiv.org/abs/2609.17039)), InceptionGS ([2609.02747](https://arxiv.org/abs/2609.02747)).

#### Reported gains over the 2025 baselines
- ArtiFixer model card, Difix3D+ protocol: Nerfbusters PSNR 20.66 / LPIPS 0.245 / FID 30.30 (14B), 19.95 / 0.267 / 40.09 (1.3B); DL3DV 20.25 / 0.234 / 18.93 (14B). — [HF nvidia/ArtiFixer](https://huggingface.co/nvidia/ArtiFixer)
- On ArtiFixer's own DL3DV novel-content split, baselines score: 3DGUT 16.12 PSNR / FID 92.94; Difix3D+ (3DGS) 16.34 / 21.77; NVIDIA Fixer offline 13.09 / 135.43, online 13.93 / 79.44; ArtiFixer 14B 20.27 / 12.33. The paper states Difix3D+ and Fixer "generally fail to inpaint plausible context due to their deterministic conditioning". — [ArtiFixer paper](https://arxiv.org/abs/2603.00492), [HF card](https://huggingface.co/nvidia/ArtiFixer)
- ViPFixer Tab. 1: Nerfbusters PSNR 21.15 vs ArtiFixer 19.83, FixAnything 16.36, Difix3D (3DGS) 18.14; sparse-view DL3DV 20.43 vs 19.75; +0.90 dB on transition frames of its view-shift benchmark. Note the ArtiFixer Nerfbusters figure (19.83) differs from ArtiFixer's own card (20.66 for 14B); the protocols or model sizes may differ. — [ViPFixer](https://arxiv.org/abs/2612.09748); contrast [HF nvidia/ArtiFixer](https://huggingface.co/nvidia/ArtiFixer)
- GeoFix: held-out DL3DV PSNR 20.44 vs 18.13 for the best prior method; raw 3DGS render 16.53 and Difix3D+ 16.76 in the same table; nuScenes 19.89 vs 17.54, RealEstate10K 23.36 vs 21.17. — [GeoFix](https://arxiv.org/abs/2612.08438)
- FreeFix (Flux) vs Difix3D+: LLFF PSNR 20.12 vs 18.86, Mip-NeRF 360 23.02 vs 22.43, comparable on Waymo (KID 0.147 vs 0.143). — [FreeFix](https://arxiv.org/abs/2601.20857)
- ArtifactWorld 2D restoration benchmark (1,284 clips): PSNR 24.20 vs Difix3D 20.21 and GSFixer 20.19; 3-view Mip-NeRF 360: 16.13 vs Difix3D 13.92, GenFusion 15.03, GSFixer 15.61. — [ArtifactWorld](https://arxiv.org/abs/2604.12251)

### Inferences
- The direct successor of Difix3D+ for "fix one rendered frame fast" is NVIDIA Fixer (2025-11; I found no newer single-step image fixer with commercially usable weights); the 2026 successor in quality is ArtiFixer, but it changes class from an image model to a 1.3B-17B video model.
- For a system that needs commercial-use freedom, Fixer (NVIDIA Open Model License) and FixAnything (Apache-2.0 code, Wan2.1 Apache-2.0 base) are the open paths; ArtiFixer's weights are non-commercial.
- Fixer's training data is driving imagery and ArtiFixer's is DL3DV; neither was trained on close-range (50-215 mm) wrist-camera tabletop scans, so a domain gap should be expected.
- Fixer's fixed 576x1024 resolution differs from the 960x600 captures; renders for the chase camera would be produced at the model's resolution.

### Gaps
- Licence and download location for GeoFix, ViPFixer, SyncFix, FreeFix, DiffusionHarmonizer, SetDiff weights: not verified.
- No source reports any of these on a DGX Spark (GB10) or other ARM64 box, except that ArtiFixer publishes aarch64 CUDA 13 images targeted at GB200.
- The GPU used for ViPFixer's seconds-per-frame table was not in the passages I read.
- ArtiFixer's hardware-requirements page (GPU memory per variant) was not retrieved.

## Which 2026 methods are designed for extrapolation (large viewpoint change) rather than interpolation? What do their benchmarks show?

### Takeaway
Extrapolation-specific 2026 work exists (ArtiFixer, Filling the Unseen, ViPFixer's view-shift benchmark, ReconSplat, Leveling3D, UniView, ViewNeXt), and their numbers agree on one point: in truly unobserved regions image-level fixers such as Difix3D+ barely help (about 10 dB PSNR), and video-prior methods reach about 15-24 dB, i.e. plausible rather than exact. No benchmark resembles a close-range tabletop scan viewed from a high chase camera.

### Cited Findings
- Filling the Unseen (ACM MM 2026, arXiv 2609.13262, CC BY): detects "independent" camera views that can be generated in parallel without conflict, then a hierarchical two-stage extrapolation, plus a Quality-Aware Mask. ScanNet++ protocol reconstructs half a scene and tests on the unseen half: PSNR 23.79 vs GenFusion 21.93, Difix3D+ 20.93, few-shot GS 18.92. Runtime on one RTX A6000: 77 min vs Difix3D+ 53 min, GenFusion 44 min, GuidedVD-3DGS 306 min. — [arXiv 2609.13262](https://arxiv.org/abs/2609.13262)
- Same paper, region-split table on ScanNet++: Difix3D+ scores 28.11 dB on existing regions but 10.23 dB on extrapolated regions; GenFusion 26.49 / 15.04. — [arXiv 2609.13262](https://arxiv.org/abs/2609.13262)
- ArtiFixer: stated goal is under-observed and completely unobserved areas; "opacity mixing" keeps consistency with observations while retaining the ability to extrapolate; claims plausible reconstructions "in scenarios where existing approaches fail completely". — [arXiv 2603.00492](https://arxiv.org/abs/2603.00492)
- ViPFixer: shows that video fixers fail at an abrupt viewpoint change because the video VAE compresses pre- and post-transition frames into one latent and the positional encoding biases toward replicating the previous view; on its view-shift benchmark it gains +0.90 dB on transition frames. On Nerfbusters scored without visibility masks it gains +0.37 dB on covered pixels and +0.56 dB on empty pixels (render opacity below 0.5) over the baseline it compares to. — [arXiv 2612.09748](https://arxiv.org/abs/2612.09748)
- ViewNeXt ("Diffusion-Based View Synthesis Revisited", arXiv 2612.06207, 2026-12-03): one video-diffusion model for sparse views and trajectories; its controlled benchmark includes targets more than 90 degrees from the inputs. Best LPIPS/DreamSim in all sparse settings; regression model LagerNVS gets up to 1.8 dB higher PSNR but "blurs content that no input observes". On trajectories from three inputs (DL3DV-Traj PSNR): VGGT-Diff 16.89, AnyRecon 16.43, SEVA 15.41, GEN3C 13.72, FixAnything 13.56, ViewCrafter 12.68. Weights "will be released". — [arXiv 2612.06207](https://arxiv.org/abs/2612.06207)
- ReconSplat (arXiv 2608.28895): feed-forward 3DGS plus a multi-view latent diffusion model acting as refiner and inpainter; reports gains in "challenging extrapolation setups" on RealEstate10K and DL3DV-10K with depth maps as well as images. — [arXiv 2608.28895](https://arxiv.org/abs/2608.28895)
- Leveling3D (arXiv 2603.16211): says earlier fixers "fail at filling the missing area on the extrapolated view"; adds a geometry-aware adapter and feeds the enhanced extrapolated views back to a feed-forward 3DGS model. — [arXiv 2603.16211](https://arxiv.org/abs/2603.16211)
- UniView (arXiv 2608.04701): large-baseline synthesis with an occlusion-aware point renderer that uses triple reprojection to drop unreliable projections under large viewpoint changes. — [arXiv 2608.04701](https://arxiv.org/abs/2608.04701)
- GeoNVS (ECCV 2026, arXiv 2603.14965): a Gaussian-splat feature adapter lifts diffusion features to 3D Gaussians and renders them at the novel view, injecting geometry in feature space; plug-and-play with feed-forward geometry models. — [arXiv 2603.14965](https://arxiv.org/abs/2603.14965), [ECCV 2026 PDF](https://media.eventhosts.cc/Conferences/ECCV2026/pdfs/3508.pdf)
- SetDiff reports robustness "under severe extrapolation" on the EUVS driving benchmark. — [arXiv 2601.07540](https://arxiv.org/abs/2601.07540)
- GAPS: anneals pseudo-view selection from conservative interpolation to exploratory extrapolation; gains are modest (LLFF +0.40 to +0.89 dB, Mip-NeRF 360 +0.80 to +1.18 dB over vanilla 3DGS). — [arXiv 2609.23436](https://arxiv.org/abs/2609.23436)
- CamTrol++ (arXiv 2609.03639): for training-free camera-controlled synthesis, the amount of camera motion per diffusion pass is the main stability factor; geometric error grows steadily with the arc per pass, so paths are split into bounded-rotation passes. — [arXiv 2609.03639](https://arxiv.org/abs/2609.03639)
- FreeFix limitation: "may encounter failure cases when extrapolated views lead to excessive artifacts with minimal credible guidance". — [arXiv 2601.20857](https://arxiv.org/abs/2601.20857)
- Scene-completion papers aimed at holes rather than sharpening: GaussFiller (CVPR 2026 Findings; sparse RGB-D in, VLM proposes cameras that look at holes) — [CVF open access](https://openaccess.thecvf.com/content/CVPR2026F/papers/Ping_GaussFiller_Unleashing_VLM-Expert_Guidance_for_3D_Scene_Completion_with_3D_CVPRF_2026_paper.pdf); G4Splat (arXiv 2510.12099, listed under ICLR 2026; visibility grids, plane-aware view selection, video-diffusion inpainting) — [arXiv 2510.12099](https://arxiv.org/abs/2510.12099), [paper-notes listing](https://github.com/zhaoyang97/Paper-Notes-en/blob/main/docs/ICLR2026/3d_vision/g4splat_geometry-guided_gaussian_splatting_with_generative_prior.md); CoIn (ECCV 2026 poster; GS-guided reference feature warping for inpainting) — [ECCV 2026](https://eccv.ecva.net/virtual/2026/poster/4201); InvisiSplat (arXiv 2612.00753; completion directly in 3D with a Gaussian-splat VAE) — [arXiv 2612.00753](https://arxiv.org/abs/2612.00753); DIGS (diffusion pseudo-ground-truths weighted by information gain for extrapolative 3DGS; venue unverified) — [OpenReview](https://openreview.net/forum?id=AKgYeB7jWP).

### Inferences
- A chase camera above and behind the arm mostly re-views surfaces that the 59 oblique close-range views did observe (desk top, object tops and fronts) from a longer distance and steeper elevation. That is "observed surface, unobserved direction and scale", the case where fixers help most; what is genuinely unobserved is the desk behind objects, object backs, and everything outside the scan footprint, where the cited numbers show plausible invention at best.
- Going from the captured poses to the chase pose in one jump is the regime ViPFixer and CamTrol++ identify as failure-prone; Difix3D+'s progressive pose interpolation and ArtiFixer's long autoregressive rollout both exist to avoid it. A path of intermediate cameras is the documented remedy.
- Reference-metric extrapolation scores of 20-24 dB mean pixels in generated regions are not measurements; they cannot be treated as evidence about the real desk.

### Gaps
- No 2026 benchmark covers macro-scale tabletop scans from a wrist camera, or a height/scale change of the kind "50-215 mm up to a chase camera". Closest proxies are Nerfbusters, DL3DV, ScanNet++ half-scene and EUVS (driving lane change).
- G4Splat, GaussFiller, CoIn and DIGS runtimes, code and licences were not checked.
- ViewNeXt, UniView, ReconSplat, GeoNVS runtime per frame not found in the passages read.

## Hallucination vs. faithfulness: which approaches keep observed content exact and mark or limit generated content? Any 2026 work on uncertainty/confidence maps for generated regions in splats?

### Takeaway
Yes: 2026 produced a distinct cluster of methods that compute a per-pixel map of where generated content may be trusted (HAD, PR-IQA, QA-Mask, ConFixGS, AdaGS, FreeFix, FixAnything's clean-pixel mask) and a separate cluster giving calibrated per-pixel uncertainty for the splat itself (TrustGS, QuantileGS, conformal methods). All of them use the map to gate training supervision; none ships a user-facing "this part is generated" overlay, but the maps are exactly the signal such an overlay needs.

### Cited Findings

#### Maps that score generated pixels
- HAD, Hallucination-Aware Diffusion priors (arXiv 2605.16873): predicts a pixel-wise hallucination score for each diffusion-augmented view using the frozen backbone of the feed-forward NVS model LVSM plus a three-layer UNet; ground truth for training is the per-pixel error between generated and real image; scores are thresholded into masks so unreliable pixels never supervise the splat. Several versions of a view are generated from different reference images and fused by choosing the lowest-score pixel. Built on Difix3D. — [arXiv 2605.16873](https://arxiv.org/abs/2605.16873), [project page](https://xiliu8006.github.io/HAD-Project-website/)
- HAD's diagnosis: diffusion "does not strictly preserve the content of the conditional input views", so rendered views "appear high-quality but exhibit low fidelity to the input views". — [arXiv 2605.16873](https://arxiv.org/abs/2605.16873)
- PR-IQA (arXiv 2604.04576): computes a geometrically consistent partial quality map where a generated view overlaps reference views, then completes it to a dense map with cross-attention; supervision is restricted to high-confidence regions; reaches full-reference-level accuracy without ground truth. — [arXiv 2604.04576](https://arxiv.org/abs/2604.04576), [project page](https://kakaomacao.github.io/pr-iqa-project-page/)
- QA-Mask (Filling the Unseen): fine-tunes only spherical-harmonic coefficients so that a rendered colour encodes "which directions are supervised"; used as a per-pixel loss weight so generated data cannot alter well-reconstructed areas. Plugged into Difix3D+ it raises existing-region PSNR 28.11 to 28.58 with extrapolated-region quality unchanged; into GenFusion 26.49 to 28.33. It beat opacity maps, Bayes' Rays, Nerfbusters and Neural Visibility Field as the gating signal. — [arXiv 2609.13262](https://arxiv.org/abs/2609.13262)
- ConFixGS (arXiv 2605.09688): validates diffusion-enhanced pseudo-targets by reprojection cross-checking against support views; dense confidence maps enhance reliable detail and suppress hallucinated evidence; up to +3.68 dB PSNR on driving sets. — [arXiv 2605.09688](https://arxiv.org/abs/2605.09688)
- AdaGS (arXiv 2602.21535): names the failure "an unguided diffusion model may misinterpret floating artifacts and complete them into plausible but non-existent scene structures"; accepts generated regions only when supported by cross-view geometric evidence, and attenuates Gaussians that keep triggering hallucinations. — [arXiv 2602.21535](https://arxiv.org/abs/2602.21535)
- FreeFix: a per-pixel confidence mask selects uncertain regions for targeted refinement. — [arXiv 2601.20857](https://arxiv.org/abs/2601.20857)
- FixAnything: a binary mask marks clean pixels (e.g. training views) that the model must keep; removing it costs 1.3 dB "due to hallucination over clean frames". The authors define hallucination as content invented where inputs saw nothing, a failure "only when it contradicts the existing observations", and estimate where it happens by the per-pixel standard deviation over 5 seeds. — [arXiv 2608.23549](https://arxiv.org/abs/2608.23549)
- ArtifactWorld: a predictor outputs an artifact heatmap that steers how strongly each region is regenerated; an artifact-free input yields zero activation and relies on the reference frames. — [arXiv 2604.12251](https://arxiv.org/abs/2604.12251)
- ArtiFixer: takes the render's opacity map as an input and trains with opacity mixing to stay consistent with observed content. — [HF nvidia/ArtiFixer](https://huggingface.co/nvidia/ArtiFixer), [arXiv 2603.00492](https://arxiv.org/abs/2603.00492)
- GeoFix: states that single-view or video refiners "can hallucinate content inconsistent with the training views"; conditions on all training views warped into the target camera. — [arXiv 2612.08438](https://arxiv.org/abs/2612.08438)

#### Uncertainty of the splat itself at novel views (no generation)
- TrustGS (arXiv 2612.03164): the variance of the alpha-compositing mixture along a ray is a parameter-free, single-pass uncertainty; calibrated with a heteroscedastic loss; enables ranking novel views by expected quality without ground truth. — [arXiv 2612.03164](https://arxiv.org/abs/2612.03164)
- Predictive Photometric Uncertainty in Gaussian Splatting (arXiv 2603.22786): post-hoc, plug-and-play per-primitive uncertainty channel giving pixel-wise, view-dependent uncertainty without changing the scene. — [arXiv 2603.22786](https://arxiv.org/abs/2603.22786)
- QuantileGS (arXiv 2611.21253): post-hoc learned quantiles plus conformal calibration give per-pixel upper bounds on RGB error at unseen views with a prescribed coverage level. — [arXiv 2611.21253](https://arxiv.org/abs/2611.21253)
- Also found: View-Structured Conformal Prediction for 3DGS ([2609.10307](https://arxiv.org/abs/2609.10307)), UGOD ([2609.39089](https://arxiv.org/abs/2609.39089)).

#### Object and geometry completion that separates observed from invented
- OV-PEAR (arXiv 2610.25840): back-projects multi-view RGB-D evidence into the object frame to verify voxel occupancy, "suppress hallucinations", and output "trusted object models". — [arXiv 2610.25840](https://arxiv.org/abs/2610.25840)
- Complete3D (arXiv 2612.03578) and GenComplete (arXiv 2612.09978): condition on observed surface / observed free space / unknown, constraining generation in observation-supported regions while priors fill unknown space. — [2612.03578](https://arxiv.org/abs/2612.03578), [2612.09978](https://arxiv.org/abs/2612.09978)
- Benchmarking single-step inpainting for multi-object 3DGS (arXiv 2605.30987): reconstruction-based 2D inpainters outperform generative diffusion inpainters in 3D consistency. — [arXiv 2605.30987](https://arxiv.org/abs/2605.30987)

#### Vendor caveats
- NVIDIA Fixer card: "not guaranteed to fix 100% of the image artifacts. Please verify the generated scenarios are context and use appropriate"; "should not be deployed in a vehicle". — [HF nvidia/Fixer](https://huggingface.co/nvidia/Fixer)
- ArtiFixer limitations: can "occasionally blur fine details and text, and may introduce subtle color shi[fts]". — [arXiv 2603.00492](https://arxiv.org/abs/2603.00492)
- GeoFix limitations: outputs sometimes show a 14-pixel grid pattern; the released checkpoint's camera encoding fails when focal lengths differ across views or exceed those in DL3DV. — [arXiv 2612.08438](https://arxiv.org/abs/2612.08438)

### Inferences
- For an operator approval screen, the conservative reading of this literature is a two-layer policy: pixels supported by observation (high QA-Mask / high render opacity / low TrustGS variance) are shown from the measured splat untouched; generated content is confined to the complement and visually distinguished. The cited methods already compute the needed mask; using it for display rather than loss weighting is my extrapolation.
- With refined poses, per-view metric depth, a table plane and object masks already available, a geometric visibility test (was this surface point seen by at least k views within an angle threshold) can be computed directly, which is the same quantity QA-Mask and PR-IQA approximate without such data.
- Blurring of fine detail and text plus colour shifts (ArtiFixer) and identity changes in generated views (HAD) are the specific risks for a welding target: the seam and pin collar are small, thin structures of the kind that these failure notes describe.

### Gaps
- No 2026 paper was found that studies generated-region disclosure to a human operator, or task-level harm from hallucinated geometry in a robot approval workflow.
- No uncertainty method was found that is calibrated on generated (diffusion-filled) regions specifically; HAD and PR-IQA predict error but report no calibration coverage.
- HAD, PR-IQA, QA-Mask code availability and runtime: not verified.

## Cost on a single GPU with ~1 minute budget: which methods can run a progressive "fix → distill" loop within tens of seconds, and which can run as a real-time post-process on rendered frames (browser or server-side)?

### Takeaway
No published fix-and-distil loop fits in a minute: reported full loops take 28-113 minutes per scene on A100/A6000-class GPUs. What fits is (a) a single-step fixer applied to a handful of frames (26-355 ms each on data-centre GPUs) followed by a short, custom re-fit, or (b) a server-side per-frame post-process; nothing found supports running such a model inside a browser.

### Cited Findings

#### Per-frame cost
- NVIDIA Fixer: 26.5 ms (H100), 50.6 ms (A100), 87.8 ms (L40) at 576x1024. — [HF nvidia/Fixer](https://huggingface.co/nvidia/Fixer)
- Difix: 0.223 s (H100), 0.355 s (A100). — [HF nvidia/difix](https://huggingface.co/nvidia/difix)
- DiffusionHarmonizer: 212 ms at 1024x576 on one H100; the paper states video models "cannot operate in online simulation under practical resource budgets (e.g., a single H100 GPU)" while image models flicker. — [arXiv 2602.24096](https://arxiv.org/abs/2602.24096)
- ArtiFixer: 34.38 FPS (1.3B) and 8.36 FPS (14B) at 4 steps on a single GB300 GPU; the authors still call it "significantly slower than direct rendering" and note chunked decoding adds latency. — [arXiv 2603.00492](https://arxiv.org/abs/2603.00492)
- ViPFixer 0.30 s/frame, FixAnything 0.5-0.78 s/frame, SyncFix 0.81 s/view and GeoFix 2.28-5.74 s/view (both RTX A5000). — [ViPFixer](https://arxiv.org/abs/2612.09748), [FixAnything](https://arxiv.org/abs/2608.23549), [GeoFix](https://arxiv.org/abs/2612.08438)

#### Full loop cost
- Difix3D loop: 27.8 min/scene, 13.6 GB on one A100 (DL3DV setting, measured by ArtifactWorld); 53 min on an RTX A6000 in the Filling-the-Unseen extrapolation setting. — [ArtifactWorld](https://arxiv.org/abs/2604.12251), [Filling the Unseen](https://arxiv.org/abs/2609.13262)
- GSFixer 146.4 min / 50.8 GB; ArtifactWorld 113.3 min / 46.3 GB, Turbo 48.8 min; GenFusion 44 min; GuidedVD-3DGS 306 min; Filling the Unseen 77 min (30,000 iterations per stage plus 20,000 for QA-Mask). — [ArtifactWorld](https://arxiv.org/abs/2604.12251), [Filling the Unseen](https://arxiv.org/abs/2609.13262)
- ArtiFixer scene preparation trains 3DGRUT for 10,000 iterations, renders source cameras, runs MoGe for metric scale and a VLM captioner; ArtiFixer3D then fits a new 3DGUT reconstruction (30,000 steps per ViPFixer's description of the released recipe). — [GitHub nv-tlabs/ArtiFixer](https://github.com/nv-tlabs/ArtiFixer), [ViPFixer](https://arxiv.org/abs/2612.09748)
- Feed-forward alternatives that avoid optimisation: GIFSplat (second-scale, generative prior distilled without backpropagation) — [arXiv 2602.22571](https://arxiv.org/abs/2602.22571); FIRE3D (interactable scene assets "in under a minute for up to twelve textured instances including preprocessing") — [arXiv 2609.08848](https://arxiv.org/abs/2609.08848); HY-World 2.0 WorldMirror 2.0 (~1.2B params, multi-view images to 3DGS + depth + cameras in one pass, accepts prior camera and prior depth) — [clore.ai guide](https://docs.clore.ai/guides/3d-generation/hunyuan-world-2), [HF tencent/HY-World-2.0](https://huggingface.co/tencent/HY-World-2.0)
- SRENDER (arXiv 2601.09697): generate sparse keyframes with diffusion, lift to 3D, render the rest; more than 40x faster than the diffusion baseline for 20 s of video. — [arXiv 2601.09697](https://arxiv.org/abs/2601.09697)

#### DGX Spark reference points (not for these models)
- User-reported on a GB10 machine: SDXL 1.0, 30 steps, 1024x1024 in 11.3 s (Diffusers + torch.compile); FLUX.2-klein-9B 1024x1024 in 4.4 s. — [NVIDIA developer forum](https://forums.developer.nvidia.com/t/image-diffusion-speeds/369095), [gpuwerk summary](https://gpuwerk.com/dgx-spark/guides/comfyui-image-generation/)
- NVIDIA marketing: a 1K image every 2.6 s with Flux.1 12B on DGX Spark. — [NVIDIA post](https://www.facebook.com/NVIDIA.IN/posts/-nvidia-dgx-spark-enables-leading-fast-local-ai-inference-including-generating-a/882829150810963/)
- ArtiFixer ships CUDA 13 aarch64 images (aimed at GB200) and lists Blackwell as supported, with FlashAttention-4 on Blackwell. — [GitHub nv-tlabs/ArtiFixer](https://github.com/nv-tlabs/ArtiFixer), [HF nvidia/ArtiFixer](https://huggingface.co/nvidia/ArtiFixer)

#### Browser
- In-browser neural post-processing examples in 2026 are small models: a Real-ESRGAN variant of about 2.4 MB (fp16) at 113 ms per tile on WebGPU, and a 0.2B-parameter inpainting model ported to ONNX + WebGPU. — [ClearPix blog](https://clearpix.org/blog/fp16-onnx-webgpu-browser-inference/), [The Stack note](https://signal.youpan.com/the-stack/12-running-a-neural-model-in-the-browser-with-onnx-and-webgpu)
- I found no report of Difix, Fixer or any 3DGS diffusion fixer running in a browser.

### Inferences
- SDXL at 30 steps in 11.3 s is about 0.38 s per UNet step at 1024x1024 on GB10. A single-step 0.6B-0.9B fixer at about 576x1024 would therefore plausibly cost on the order of 0.1-0.5 s per frame on the Spark including VAE; this is an estimate, not a measurement.
- At that rate a minute buys tens of fixed frames but not a standard distillation run (those use thousands to 30,000 iterations). A within-budget loop would have to be a custom short one: a few chase-path keyframes fixed, then a few hundred masked iterations on an already-trained splat. No cited paper validates a loop that short.
- Real-time post-processing is feasible only server-side: Fixer-class models reach 11-38 FPS on L40/H100, but are 0.6B+ parameters versus the megabyte-scale models seen in browsers. For a three.js client that means either streaming enhanced frames from the Spark (losing free camera motion on the client) or baking the result into the splat so the browser renders plain Gaussians.
- ArtiFixer3D's design (distil once, then render at native splat speed) matches a web client better than render-time enhancement, but its preparation and re-fit steps are far beyond a minute as published.
- Because the scan itself takes time and the existing pipeline already runs models during the scan, per-view work (fixing pseudo-views near already-captured poses, object completion) could be moved before the one-minute window; this is a scheduling inference, not something the sources discuss.

### Gaps
- No timing for Fixer, Difix, ArtiFixer or FixAnything on GB10; no ARM64 confirmation for Fixer or FixAnything.
- Minimum number of distillation iterations that still improves a chase-camera view is not reported by any source found.
- Memory footprint of ArtiFixer 1.3B at inference not retrieved (the Cosmos3-Nano variant alone needs 31.6 GB for BF16 weights).

## Do any 2026 object-centric generative models (image-to-3D, e.g. TRELLIS / Hunyuan3D / SAM 3D successors) provide a practical route to complete the unseen sides of segmented tabletop objects and place them at known metric poses?

### Takeaway
Yes. 2026 work moved from "one image to a pretty asset" to "masked object + depth, possibly multi-view, to a complete asset registered in the scene": RecGen, GenIA, OV-PEAR, GATOR, Mix3R, Lucida, FIRE3D and CODA all target occluded tabletop or robot scenes and output pose and scale. Runtimes are about 7-25 s per object on an A100, and the back sides remain a prior-driven guess.

### Cited Findings

#### Base models (lineage, late 2025)
- SAM 3D Objects (Meta, arXiv 2511.16624, 2025-11): from an image plus a mask, predicts geometry, texture and layout (position and scale in camera coordinates); exports a Gaussian splat; checkpoints and code under the SAM License. Runtime measured by others: 25 s on an A100-40GB (GenIA), 13.0 s and 22.0 GB total GPU memory on an A100-80GB (RecGen). — [HF facebook/sam-3d-objects](https://huggingface.co/facebook/sam-3d-objects), [Roboflow overview](https://roboflow.com/blog/sam-3d), [GenIA](https://arxiv.org/abs/2610.12388), [RecGen](https://arxiv.org/abs/2604.27106)
- TRELLIS.2-4B (Microsoft, 2025-12): MIT licence; 4B params; about 3 s at 512^3, 17 s at 1024^3, 60 s at 1536^3 on an H100; needs at least 24 GB GPU memory. Produces an isolated asset, no scene pose. — [HF microsoft/TRELLIS.2-4B](https://huggingface.co/microsoft/TRELLIS.2-4B)
- Hunyuan3D 2.x: Tencent community licence whose territory excludes the EU, UK and South Korea according to a third-party comparison (not checked against the licence text). — [trellis2.app comparison, updated 2026-10-25](https://trellis2.app/blog/trellis-2-vs-hunyuan-3d)

#### 2026 scene-aligned object completion

| Name | Date / arXiv | Inputs | Output | Speed / memory | Reported result | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| RecGen, "Reconstruction by Generation" | 2026-04-29, [2604.27106](https://arxiv.org/abs/2604.27106) | One or several RGB-D views (RGB, point map, object mask) | Complete textured mesh + pose per object and per part | 7.3 s per object, 14.1 GB total on an A100-80GB (SAM3D 13.0 s, 22.0 GB) | vs SAM3D: +30.1% shape, +9.1% texture, +33.9% pose, with ~80% fewer training meshes | Trained on stereo-estimated (noisy) depth; needs accurate masks, otherwise background depth corrupts pose and shape; bounded by the TRELLIS VAE; code unverified |
| GenIA | 2026-10-08, [2610.12388](https://arxiv.org/abs/2610.12388) | Mono or multi-view images + masks + metric point maps and cameras (uses MapAnything; any consistent geometry predictor works); optional external geometry | SAM3D asset aligned to observations, world-space pose | "Small overhead" over SAM3D's 25 s on an A100-40GB; 19.7 GB peak, 31.8 GB with test-time refinement | Better pose and held-out-view appearance than SAM3D, RecGen, MV-SAM3D | No retraining: keeps SAM3D's rotation, takes translation and scale from depth and mask, then ICP to the metric point map; multi-view median pose |
| OV-PEAR | 2026-10-19, [2610.25840](https://arxiv.org/abs/2610.25840) | RGB-D instances, multi-view, robot frame | Object model + 6D pose + scale | Not in abstract | 0.657 average AR on BOP-Industrial | Explicit scale search, visibility-sensitive registration, voxel occupancy verified against multi-view evidence |
| GATOR | 2026-10-08, [2610.11215](https://arxiv.org/abs/2610.11215) | One or more casual images, masks, point maps, category text | Textured asset + scene-relative pose | Not in abstract | "Strong" results on cluttered tabletops and indoor scenes | Agentic edit-render-review refinement loop |
| Mix3R | 2026-05-05, [2605.03359](https://arxiv.org/abs/2605.03359) | Sparse views | Shape + per-view point maps + cameras aligned to that shape | Not in abstract | — | Mixes a feed-forward reconstructor with a 3D generator |
| FIRE3D | 2026-09-08, [2609.08848](https://arxiv.org/abs/2609.08848) | Single image or casual video (posed RGB-D estimated) | Per-object 6-DoF pose, box, mesh, texture; amodal | Under a minute for up to 12 instances, no test-time optimisation | Leading detection accuracy, competitive rendering | — |
| Lucida | 2026-08-31, [2608.30821](https://arxiv.org/abs/2608.30821) | Video of a cluttered scene | Scene graph, complete asset per instance, placed back | Not in abstract | — | Parse, generate, place for real-to-sim |
| CODA | 2026-09-22, [2609.25654](https://arxiv.org/abs/2609.25654) | One unsegmented RGB-D image | Complete scene geometry, then split into environment and movable objects | Not in abstract | Better on HomebrewedDB and a cluttered set | Avoids per-object errors (missed or merged detections, floating or interpenetrating meshes) |
| InstanceRecon / GenRecon | 2026-11-27 / 2026-05-22, [2611.37891](https://arxiv.org/abs/2611.37891), [2605.23888](https://arxiv.org/abs/2605.23888) | Sparse or multi-view posed RGB | Instance-decomposed scene / PBR mesh scene | Not in abstract | — | Lift the TRELLIS.2 object prior to scene scale |
| DecomVoxel | 2026-10-01, [2610.01914](https://arxiv.org/abs/2610.01914) | Multi-view scene | Completed objects + background | Not in abstract | Replica, ScanNet++ | Occupied and vacant anchors suppress hallucination and spatial drift |

- Speed of the object generators is still falling: Sprint3D (arXiv 2611.16701) reports 4.05 s end-to-end against 133 s for its base model. — [arXiv 2611.16701](https://arxiv.org/abs/2611.16701)
- Failure modes stated by the sources: single-view generators "often misalign appearance, especially for symmetric objects"; strongly input-aligned models (Pixal3D, TripoSplat, CUPID) give "incomplete or washed-out occluded geometry or textures"; SAM3D completes with "a smooth, synthetic appearance driven by its generative prior"; translation and scale dominate SAM3D's pose errors. — [GenIA](https://arxiv.org/abs/2610.12388)
- Community comparison at SAM 3D's launch: its meshes are less detailed than TRELLIS / Hunyuan3D-class generators, but it is the one designed for objects inside real scenes with layout. — [YouTube comments summary](https://www.youtube.com/watch?v=B7PZuM55ayc), [CNAPS blog 2026-11-26](https://cnaps.ai/blog/image-to-3d-sam-3d-objects-trellis2)

#### Scene-level generators (category d), for completeness
- Lyra 2.0 (NVIDIA, arXiv 2604.13036, released 2026-04-15, SIGGRAPH Asia 2026): extends a starting image along camera paths and reconstructs a 3DGS scene; code Apache-2.0, weights under NVIDIA's internal scientific R&D model licence per a third-party summary. — [GitHub nv-tlabs/lyra](https://github.com/nv-tlabs/lyra), [arXiv 2604.13036](https://arxiv.org/abs/2604.13036), [The Rundown summary](https://www.therundown.ai/tools/lyra-2-0)
- HY-World 2.0 (Tencent, arXiv 2604.14268): WorldMirror 2.0 weights 2026-04-16, HY-Pano 2.0 2026-05-11, WorldStereo 2.0 and world-generation code 2026-05-18; custom "tencent-hy-world-2.0-community" licence. — [HF tencent/HY-World-2.0](https://huggingface.co/tencent/HY-World-2.0), [clore.ai guide](https://docs.clore.ai/guides/3d-generation/hunyuan-world-2)
- Autoregressive View Model (arXiv 2611.23417, 2026-11-17): generates a scene as a stream of views with retrieval from inputs and history, no explicit 3D; revisit PSNR 28.04 on WorldScore vs 10.70-12.29 for LingBot-World, HY-WorldPlay 1.5, DreamX-World; removing retrieval drops it to 11.13. Authors list "adapting stronger open-weight video priors" as future work. — [arXiv 2611.23417](https://arxiv.org/abs/2611.23417)
- Other 2026 camera-controlled synthesizers from sparse posed images: FrameCrafter ([2604.08500](https://arxiv.org/abs/2604.08500)), VGGT-Diff ([2609.33253](https://arxiv.org/abs/2609.33253)), RoGe ([2609.02847](https://arxiv.org/abs/2609.02847)), GeoVerse on Wan2.2 VACE ([2609.35734](https://arxiv.org/abs/2609.35734)), WorldStereo ([2603.02049](https://arxiv.org/abs/2603.02049)), RealCam, real-time video-to-video ([2605.06051](https://arxiv.org/abs/2605.06051)), ArgsWorld, autoregressive diffusion that outputs 3DGS ([2611.28792](https://arxiv.org/abs/2611.28792)).

### Inferences
- The target system already has what these methods need as conditioning: per-object masks and labels, per-view metric depth, refined camera poses and a table plane. GenIA's recipe (keep the generator's rotation, take translation and scale from metric depth and mask, refine by ICP against the measured points) and OV-PEAR's observation-verified occupancy are the closest matches to "place a completed object at a known metric pose"; with multi-view masks the measured front and top can constrain everything but the far side.
- Object-centric completion yields a bounded, labelled, per-object asset, so generated content is naturally separable from measured content (e.g. the unseen back half can be drawn differently). Scene-level fixers give no such separation. This fits the existing display, which already draws objects as clean shapes rather than raw points.
- Cost: 7-25 s per object on an A100 means three to five objects exceed the one-minute budget if run after the scan, but objects are segmented during the scan, so generation could start earlier. Speeds on GB10 are unknown.
- Risks specific to this scene: thin, low or textureless items (paper, cables) and industrial parts are outside the strength of asset-trained priors; RecGen's dependence on clean masks matters because background depth leaks at object borders.
- Scene-level world models (Lyra 2.0, HY-World 2.0 generation, AVM) are built to invent worlds from one image or text; for a measured desk they add the most hallucination and the heaviest compute, and are the weakest fit.

### Gaps
- Public code and weights for RecGen, GenIA, OV-PEAR, GATOR, Mix3R, Lucida, FIRE3D and CODA were not verified; several are arXiv-only as far as this session found.
- The exact terms of the SAM License and the Hunyuan3D / HY-World territory clauses were not read in the original; the South Korea exclusion comes from a third-party page and must be checked before relying on it.
- No source evaluates metric placement error (mm) of generated objects on a tabletop at 100-500 mm range; reported pose metrics are relative (ADD-S, AR).
- No 2026 successor release from the TRELLIS or SAM 3D teams themselves was found; the "successors" are third-party methods built on those priors.
