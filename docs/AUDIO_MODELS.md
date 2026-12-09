# CPU transcription model evaluation

This is an experimental comparison, not another production input or provider.
The application still uses the selected local Whisper model. Do not install
benchmark packages in a deployed application environment.

| Candidate | Runtime | Model storage (approx.) | License / assessment |
| --- | --- | ---: | --- |
| Whisper Base | faster-whisper / CTranslate2 INT8 | 145 MB | MIT upstream; installed and tested, misses quantity on original fixture |
| Whisper Small | faster-whisper / CTranslate2 INT8 | 486 MB | MIT upstream; current candidate, padding improves quantity but unit still wrong |
| NVIDIA Parakeet TDT 0.6B v3 | sherpa-onnx 2.0.3 / ONNX CPU INT8 | 671 MB | CC BY 4.0, 25 European languages; promising independent transducer, not yet validated here |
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

Before choosing a default, test a representative authorized synthetic or
consented human-speech corpus (Spanish accents, noise, corrections, product
references and work durations); measure exact critical-field correctness,
review rate, cold start and latency/RAM on the intended low-end CPU. All
audio-derived orders still require manual review.
