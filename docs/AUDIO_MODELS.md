# CPU transcription model evaluation

This is an experimental comparison, not another production input or provider.
The application can explicitly select a local Whisper or Parakeet backend.
Do not install benchmark packages in a deployed application environment.

| Candidate | Runtime | Model storage (approx.) | License / assessment |
| --- | --- | ---: | --- |
| Whisper Base | faster-whisper / CTranslate2 INT8 | 145 MB | MIT upstream; installed and tested, misses quantity on original fixture |
| Whisper Small | faster-whisper / CTranslate2 INT8 | 486 MB | MIT upstream; current candidate, padding improves quantity but unit still wrong |
| NVIDIA Parakeet TDT 0.6B v3 | sherpa-onnx 2.0.3 / ONNX CPU INT8 | 671 MB | CC BY 4.0, 25 European languages; independent transducer; best candidate in the synthetic comparison |
| Vosk Small Spanish 0.42 | Vosk 0.3.45 | 39 MB compressed | Apache-2.0 model; potential low-memory alternative, Python package is old and requires an sdist for srt; defer until safe install is established |

Sources: [NVIDIA model and terms](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3),
[sherpa CPU usage and limitations](https://github.com/k2-fsa/sherpa-onnx/blob/master/scripts/nemo/parakeet-tdt-0.6b-v3/README.md),
[pinned Parakeet ONNX export](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8/tree/876ff91b4ab4b89c328afdb2b27ff879d3e42f87),
[Vosk model catalogue](https://alphacephei.com/vosk/models),
[Vosk package](https://pypi.org/project/vosk/0.3.45/).

The model weights are not redistributed. NVIDIA must be attributed under
CC BY 4.0 if the model is distributed. sherpa-onnx uses Apache-2.0.
Dependencies, model revisions and licenses need a separate deployment audit.
Parakeet does not require NVIDIA hardware in this configuration. Its upstream
documentation recommends splitting longer recordings at silences (roughly
15–20 s); do not assume the current 120-second limit can be used without
segmentation. Changing to whisper.cpp alone changes the runtime, not the
underlying speech model family.

## Reproduce the comparison

The dedicated CPU audio model comparison workflow creates an independent
runtime using the regular audio setup, installs sherpa-onnx and psutil there,
and downloads only pinned candidate model files. It runs each model in a
separate process using up to four CPU threads. It reports loading time,
inference time, real-time factor, word error rate and resident memory at
measurement points (not peak RAM), plus missing critical words. A short
synthetic order is common to both OSes; Linux generates two more synthetic
sentences (order correction and time logging) using eSpeak NG and FFmpeg.
There is no customer audio, Meta token or external inference.

A successful comparison job means the benchmark executed, not that any model
passed the strict audio acceptance gate. The original smoke remains unchanged
and requires the correct quantity, unit and product. Word presence is only a
diagnostic: it does not prove correct negation, association or numeric meaning.
No production backend is switched automatically by benchmark results.
The recommended new setup explicitly selects Parakeet; older configurations
without an engine setting remain Whisper.

Before choosing a default, test a representative authorized synthetic or
consented human-speech corpus (Spanish accents, noise, corrections, product
references and work durations); measure exact critical-field correctness,
review rate, cold start and latency/RAM on the intended low-end CPU. All
audio-derived orders still require manual review.

## First comparison results (2026-12-09)

[GitHub Actions run 48412963958](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48412963958),
commit `7a264d2`. Four CPU threads; same 1.756-second Ogg/Opus fixture on
Windows 3.14 and Linux 3.12. Model was already loaded; RAM is resident after
inference, not peak. Linux included two extra generated sentences.

| Model | Short-note output | Windows inference | Linux inference | Windows RSS | Linux WER (24 normalized words) |
| --- | --- | ---: | ---: | ---: | ---: |
| Whisper Base | los cajas de leche | 0.881 s | 0.618 s | 191.5 MiB | 7/24 = 29.17% |
| Whisper Small | ¡Dos cachas de leche! | 2.682 s | 1.571 s | 357.5 MiB | 4/24 = 16.67% |
| Parakeet v3 INT8 | Dos cajas de leche | 0.402 s | 0.232 s | 791.0 MiB | 1/24 = 4.17% |

Parakeet's Linux RSS after the three cases reached 1171.6 MiB; cold model load
was 1.741 s on Linux and 2.362 s on Windows. The time-log sentence had one
word error ("Regista" instead of "Registra") but retained the durations,
units and task words. The correction sentence matched all words. The
results justify implementing an explicit optional Parakeet engine, not
asserting a real-world WER or automatically approving orders. Separate
production-path smoke and segmentation tests are required on the new code.

## Integrated Parakeet smoke (2026-12-09)

[Run 48413694447](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48413694447),
commit `0005d19`: separate setup, production subprocess and strict short
quantity/unit/product check passed on Linux 3.12 and Windows 3.14.
End-to-end child-process times for the short fixture (including loading)
were 3.00 s and 2.07 s, respectively, on those runners. A repeated synthetic
24.8-second note was split into two segments, with no waveform samples
lost, and transcribed all nine occurrences of "leche". Linux merged one
"Dos cajas" into "Doscajas"; Windows also made unit/quantity and preposition
errors near the end. This is segmentation and execution evidence, not a
long-note accuracy pass. Keep human review mandatory.

The subsequent smoke also requires exactly nine occurrences of the product
and audits resolved Python packages in a separate audit environment. This
does not scan native libraries bundled in wheels or certify the runtime.

## Catalog and licensing policy

Original MEP code remains MIT. Model weights and libraries retain their own
licenses; "commercially usable" is not equivalent to "MIT". Parakeet weights
are CC BY 4.0, which permits commercial use subject to attribution. Its
sherpa-onnx runtime is Apache-2.0. Whisper and the Spanish distilled model
declare MIT for weights. HiTZ Small Spanish and its CT2 conversion declare
Apache-2.0, a permissive commercial license compatible with MIT application
code, with its own notice/patent terms. Do not relabel any third-party
component as MIT. FFmpeg native wheel components and training-data provenance
still require a release-level review; no weights or runtime are redistributed.

| Catalog ID | Weight license | Approx. download | Status |
| --- | --- | ---: | --- |
| whisper-base | MIT | 145 MB | Tested, quantity error |
| whisper-small | MIT | 486 MB | Tested, unit error |
| parakeet-v3 | CC BY 4.0 | 671 MB | Recommended experimental, attribution |
| whisper-es-small | Apache-2.0 | 253 MB | Spanish HiTZ CT2 INT8, evaluation only |
| whisper-es-distil | MIT | 1.52 GB | Spanish distilled large-v3 CT2 FP16, CPU INT8 execution, evaluation only |

Sources: [HiTZ original](https://huggingface.co/HiTZ/whisper-small-es),
[pinned Spanish Small export](https://huggingface.co/EtMmohammedHafsati/es__HiTZ__whisper-small-es__int8/tree/e716c59755ac09b30f79833421de021ade93d2b9),
[Spanish Distil upstream](https://huggingface.co/marianbasti/distil-whisper-large-v3-es),
[pinned Distil export](https://huggingface.co/Einstellung/faster-distil-whisper-large-v3-es/tree/cb5dd717e391d995ece36145d501cbfa8a53a43e).
Spanish-only weights may be a better fit but their author-reported WER is not
comparable with our tests. Third-party exports are pinned data artifacts;
they are not release-certified. The dedicated Spanish catalog workflow tests
both in one independent venv. A strict MIT weight selection excludes Parakeet
and HiTZ; this filter does not change library licenses or certify rights.

Neural denoising candidates for later controlled evaluation: [DeepFilterNet](https://github.com/Rikorose/DeepFilterNet)
(MIT/Apache-2.0 upstream; verify exact weight/runtime release), [RNNoise](https://github.com/xiph/rnnoise)
(BSD-3-Clause). Do not add them before a measured field-level benefit and
license/native dependency review. Current DSP uses existing NumPy and VAD only.

## First preprocessing and Spanish catalog results (2026-12-09)

Commit `6813f8c`. [CPU smoke on Windows and Linux](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48416375221)
passed including DSP invariants, the existing strict clean-note smoke,
segmentation and the isolated Python dependency audit.
[Spanish catalog workflow](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48416375541)
passed: both Spanish models were installed in one venv on Linux, and the MIT
weight filter refused Parakeet before creating a runtime. No production
accuracy guarantee follows from either green workflow.

Correct quantity, unit and product on the same synthetic 1.756-second
"Dos cajas de leche" fixture and its deterministic perturbations:

| Model (OS) | Clean raw / standard / denoise | Quiet raw / standard / denoise | Noise 10 dB | Noise 0 dB |
| --- | --- | --- | --- | --- |
| Parakeet (Linux) | pass / pass / pass | pass / fail / fail | all fail | all fail |
| Parakeet (Windows) | pass / fail / fail | pass / fail / fail | all fail | all fail |
| HiTZ Small ES (Linux) | pass / pass / pass | fail / pass / pass | all fail | all fail |
| Distil ES (Linux) | pass / pass / pass | pass / pass / pass | all fail | all fail |

Parakeet's quiet/clean failures with conditioning included a changed
quantity; at 0 dB it produced unrelated English output. The other models
also produced incorrect text at 0 dB. Distil ES took roughly 4 seconds per
short note with the model loaded, compared with about 1 second for HiTZ
and 0.17–0.28 seconds for Parakeet on their respective Linux runners.
These are different CI machines, not a controlled hardware comparison.

Do not enable normalization or spectral reduction automatically: they
reduced stationary noise in the DSP test but did not recover critical words
in noisy speech. Retain raw by default. For subsequent work, prioritize
a representative multi-speaker Spanish corpus, a reliable noise/quality
warning (not a calibrated SNR claim based on VAD alone), and a paired
evaluation of an independently licensed CPU speech enhancement runtime
such as DeepFilterNet or RNNoise. Never substitute a guessed quantity or
accept a low-quality note automatically.
