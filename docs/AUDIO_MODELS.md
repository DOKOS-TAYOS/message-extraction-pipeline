# CPU transcription model evaluation

This is an experimental comparison, not another production input or provider.
The application can explicitly select local Whisper, Parakeet or experimental
Cohere backends.
Do not install benchmark packages in a deployed application environment.

## Current shortlist and deployment status

| Candidate | Approximate weights | Status |
| --- | ---: | --- |
| Cohere Transcribe 2 Nano Q8 | 504 MB | Best result on the five-note research sample; native synthetic qualification passed |
| Parakeet v3 INT8 | 671 MB | Optional CPU worker; established reference |
| Whisper Medium | 1530 MB | Selectable in the optional catalog; independent contrast |
| Whisper Base | 145 MB | Selectable lightweight model; known correction omissions |
| TranscribePsy EU-sub Q8 | 305 MB | Native research-only reserve |

See [completed GGUF results and shortlist](#completed-gguf-results-and-shortlist)
for the measured comparison, and [audio configuration](AUDIO.md) for individual,
sequential and optional cloud recognition. The remaining evaluations below
are historical evidence, not an instruction to install every model.
No new model search or automatic winner selection is required. Keep human
review mandatory; neither API nor native research candidates are certified.

## Historical initial comparison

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
| whisper-base | MIT | 145 MB | Shortlisted lightweight candidate; synthetic quantity and noisy-speech errors |
| whisper-small | MIT | 486 MB | Tested, unit error |
| parakeet-v3 | CC BY 4.0 | 671 MB | Recommended experimental, attribution |
| whisper-es-small | Apache-2.0 | 253 MB | Spanish HiTZ CT2 INT8, evaluation only |
| whisper-es-distil (retired) | MIT | 1.52 GB | Historical experiment; ambiguous decimals and higher latency; no new catalog installations |

Sources: [HiTZ original](https://huggingface.co/HiTZ/whisper-small-es),
[pinned Spanish Small export](https://huggingface.co/EtMmohammedHafsati/es__HiTZ__whisper-small-es__int8/tree/e716c59755ac09b30f79833421de021ade93d2b9),
[Spanish Distil upstream](https://huggingface.co/marianbasti/distil-whisper-large-v3-es),
[pinned Distil export](https://huggingface.co/Einstellung/faster-distil-whisper-large-v3-es/tree/cb5dd717e391d995ece36145d501cbfa8a53a43e).
Spanish-only weights may be a better fit but their author-reported WER is not
comparable with our tests. Third-party exports are pinned data artifacts;
they are not release-certified. The Spanish catalog workflow now installs
HiTZ and Base in one independent venv and tests HiTZ on the synthetic fixture.
A strict MIT weight selection excludes Parakeet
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

## Human-voice evaluation and mains hum (2026-12-09)

A contributor supplied eight Spanish recordings and references (about 121 s,
one speaker). The supplied order of files was confirmed. The private corpus
has the original audio, Ogg/Opus conversions and controlled noise/quiet
variants; it is not included in the product. One fictional order was
authorized for public evaluation only and is stored separately at
[evaluation commit 613aa35](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/tree/613aa351f98dd89a2068b6935632c07a6abb64c0/evaluation/voice-demo).
Its voice recording is not automatically MIT-licensed or redistributable
with the application. Do not merge the evaluation branch.

### Paired acoustic test on all eight recordings

Offline, each original Ogg/Opus conversion was decoded to 16 kHz mono.
Additive noise was scaled to a known whole-recording SNR before processing
(no additional codec pass). A fixed 50/60 Hz narrowband notch was compared
against the unmodified mixture, using the original recording as reference.
Metric: scale-dependent signal-to-distortion ratio
`10 log10(sum(reference^2) / sum((processed-reference)^2))`, without gain
fitting or time alignment. The recordings are not laboratory clean targets.
Results below are medians across eight recordings, not speech-recognition scores.

| Interference | Input SNR | Median SDR improvement |
| --- | ---: | ---: |
| 50 Hz hum | 10 dB | +23.02 dB |
| 50 Hz hum | 0 dB | +23.28 dB |
| White noise | 10 dB | +0.01 dB |
| White noise | 0 dB | +0.01 dB |
| White noise + 50 Hz hum | 10 dB | +1.21 dB |
| White noise + 50 Hz hum | 0 dB | +1.21 dB |

On the unperturbed recordings median clean-to-filtered distortion ratio was
45.72 dB. The longest note took at most 0.245 seconds in this local CPU test.
No ASR inference on all eight was possible in that environment, which had
neither model weights nor external network access. The results support an
experimental `dehum` profile, not an automatic choice or a WER improvement
claim. Broadband, nonstationary noise and other speakers remain unaddressed.

### Run the local corpus benchmark

From the repository checkout, with a previously provisioned optional runtime:

~~~powershell
python -m scripts.evaluate_audio_corpus --manifest "C:/private/corpus/manifest.json" --runtime "C:/private/audio-runtime" --profile raw --profile dehum --out "C:/private/results"
~~~

The manifest contains a `recordings` list, unique `id`, reference text,
duration in seconds, optional `expected_records`, and `variants` mapping
condition names to relative Ogg paths and SHA-256 values. Default condition is
original; quiet, noise_10dB and noise_0dB can be selected explicitly when
present. Input files are bounded, confined to the manifest directory and
hash-checked. No files are downloaded or written to the source corpus; no
network inference, GPU or new dependencies. Only previously installed
trusted local weights and the existing isolated audio worker are used.
Run offline for actual network isolation. Each note starts a fresh process;
latency includes model loading. Outputs are local CSV and aggregate JSON
with lexical WER, success/failure counts and failure-as-empty WER.
Digits versus spoken numbers may be counted as different words. Exact
quantity/unit/task/negation/correction accuracy still requires review of
the supplied structured references; no automatic semantic score is claimed.
Keep private inputs and result files outside Git and public CI.

The separate path-filtered human-demo workflow uses only the single
authorized public example and the pinned evaluation commit. It compares
the same input across selected local CPU models and profiles. A green run
means the benchmark executed, not that every transcription was correct.

### First actual human-voice ASR result

[Run 48423088724](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48423088724),
commit `73ae0a2`, Ubuntu/Python 3.12. All sixteen combinations of four
models and four profiles executed successfully on A02, a single 4.885 s
human-voice order. Manual inspection of the returned text against the
supplied reference found all three product/quantity/unit tuples correct
for every combination; this is transcription review, not an end-to-end
order-extraction test. Lexical differences were solely number formatting
(two digit-versus-word differences for Base, one for the other models).

| Model | Raw elapsed, including cold process/model load | Lexical WER | Correct order tuples |
| --- | ---: | ---: | ---: |
| Whisper Base | 1.364 s | 2/13 | 3/3 |
| HiTZ Small ES | 2.348 s | 1/13 | 3/3 |
| Parakeet v3 | 2.584 s | 1/13 | 3/3 |
| Distil ES | 9.042 s | 1/13 | 3/3 |

No profile produced a field-level benefit on this clean recording. Base
deserves further evaluation for CPU/size efficiency, notwithstanding its
prior synthetic quantity error. No general accuracy conclusion or default
change is justified from one speaker and one short phrase. The remaining
seven recordings, including decimal corrections and the 65-second time
log, remain private and have not undergone real ASR in this run.

## Decimal and broadband enhancement experiment (2026-12-10)

The authorized public evaluation-only subset now includes A02, A03 (decimal
quantities) and A04 (a correction of the previous order), pinned at
[commit b594689](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/tree/b5946899b19be62adb9b99010b6fe93fad971946/evaluation/voice-demo).
The five remaining contributor recordings, including the long time log,
are still private. No voice recording is included in the product branch or
licensed for commercial redistribution by this evaluation permission.

The experiment compares the same deterministic white-noise mixtures at
10 and 0 dB nominal whole-waveform SNR, with the original waveform as
reference. `scripts.prepare_audio_enhancement` uses FFmpeg and NumPy in
a separate experiment (not a production dependency) and creates a new
manifest, hash-checked Ogg variants and acoustic metrics. Each noisy
baseline and each filtered signal is re-encoded with the same Opus settings.
The FFT candidate uses `afftdn=nr=12:nf=-45:tn=1`; its 1200-sample
delay at 48 kHz is compensated by flushing and trimming. Local FFmpeg
7.1.5 tests on all eight private recordings gave median SDR improvements
of +3.781 dB (10 dB input SNR) and +1.315 dB (0 dB input SNR); maximum
filter process time was 0.377 s. These are pre-Opus paired signal metrics,
not evidence of ASR accuracy. No changes were made to production profiles.

The optional neural candidate accepts a trusted local `deep-filter` binary
and uses the documented delay compensation and 100 ms tail flush. The public
Linux workflow evaluates the upstream v0.5.6 release binary's embedded
default model only on the three consented public examples, records the
binary SHA-256 and checks size; the release API does not provide an asset
digest. This is exploratory validation, not a pinned commercial installer.
The [current upstream README](https://github.com/Rikorose/DeepFilterNet#license)
explicitly includes model weights in the MIT/Apache-2.0 dual license.
Review exact release/model provenance, native components and binary integrity
before distributing or enabling it. RNNoise has separate weight licensing
questions ([upstream issue #284](https://github.com/xiph/rnnoise/issues/284)).
No new base dependencies or cloud inference.

Reproduce the FFT-only experiment locally using the optional runtime's Python
and an installed FFmpeg executable:

~~~bash
python -m scripts.prepare_audio_enhancement --manifest /private/corpus/manifest.json --out /private/enhanced
~~~

For a neural comparison, add `--deep-filter /trusted/path/deep-filter`.
Then run `scripts.evaluate_audio_corpus` with that manifest and explicit
`--condition white_10dB`, `--condition white_10dB_fft` or
`--condition white_10dB_deepfilter` (and equivalent 0 dB conditions).
The acoustic reference is the original recording, not an anechoic
ground truth. Results remain local unless deliberately exported. Temporary
WAVs are used only during this experiment and removed afterwards; keep
private corpus and output directories protected. No automatic extraction,
numeric correction or automatic production-filter selection is performed.

### Clean decimal and correction results

[Run 48479387765](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48479387765)
on commit `d2ee5f6`: all twelve original-note/model combinations succeeded
before the enhancement step failed because FFmpeg was absent on the runner.
Manual transcript comparison (not automatic order extraction):

| Model | A02 order | A03 2.5 kg / 1.25 L | A04 correction to 1.75 L | Total cold seconds |
| --- | --- | --- | --- | ---: |
| Whisper Base | correct | correct | correct | 4.565 |
| HiTZ Small ES | correct | correct | correct | 8.778 |
| Parakeet v3 | correct | correct | correct | 9.116 |
| Distil ES | correct | ambiguous decimal | ambiguous decimal | 29.009 |

Distil omitted "coma" in both decimal expressions ("uno veinticinco" and
"1 setenta y cinco"); do not count these as correct quantities. All models
preserved the product names and units. Lexical WER over 29 words was 2/29
for Base, 10/29 for each of Parakeet and HiTZ, and 8/29 for Distil. This
demonstrates why spelling-out digits cannot be treated as a business error
and why WER alone can rank a decimal error incorrectly. No change to
production defaults or automatic semantic correction. Base is the leading
lightweight candidate on these three clean notes; test noisy and long
speech before recommending it.

The separate local clean-input FFT test on all eight recordings produced
a median pre-Opus SDR of 44.378 dB versus the original; this does not prove
unchanged recognition. The next workflow revision explicitly installs
FFmpeg on runners where it is missing, and fixes the reported Ruff format
findings. DeepFilterNet execution still requires evidence from that run.

## Broadband enhancement outcome and shortlist (2026-12-10)

[Run 48479736133](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48479736133)
on `73578ed` completed all clean and noisy inference combinations. The
previous FFT/DeepFilterNet comparison on three human order notes showed
the following median paired SDR gains before encoding:

| Nominal input SNR | FFT afftdn | DeepFilterNet |
| --- | ---: | ---: |
| 10 dB | +3.672 dB | +7.884 dB |
| 0 dB | +1.058 dB | +14.282 dB |

DeepFilterNet process times were 0.865–1.416 s per note on that runner.
Improved SDR did not reliably translate to correct recognition. A strict
manual note-level review requires every quantity, unit, product and
correction marker to be preserved, allowing digit/word formatting and
singular/plural differences for the same product. Do not treat different
or ambiguous product words as correct. Across three models and three
notes at each condition (nine transcripts):

| Nominal SNR | No enhancement | FFT | DeepFilterNet |
| --- | ---: | ---: | ---: |
| 10 dB | 5/9 | 4/9 | 3/9 |
| 0 dB | 3/9 | 0/9 | 0/9 |

These are manual checks of ASR text, not an end-to-end extraction benchmark.
The sample is small and the noise artificial. In particular, DeepFilterNet
sometimes changed the spoken product or corrupted units. Do not enable
broadband enhancement automatically or choose a model on SDR alone.
No new production dependency or profile is added. Further external
enhancement experiments are manual-dispatch only; the binary digest
observed in that prior run is now checked for reproducibility, not presented
as independent upstream authentication or distribution approval.

The latest clean repeat preserved all fields with Base, HiTZ Small ES and
Parakeet. Distil again omitted the decimal marker on A03 and A04, despite
taking substantially longer. Retire Distil from new installation choices
and routine comparisons; keep historical results and the generic Whisper
worker compatible with existing installed weights. The shortlist is Base
(MIT, low storage/latency), HiTZ Small ES (Apache-2.0, Spanish-specific)
and Parakeet v3 (CC BY 4.0, strong synthetic baseline); Whisper Small
remains available as the legacy setup choice. Do not switch default
settings until sufficient real-speech and target-hardware validation.

The public evaluation-only data branch has been extended to five
authorized notes, pinned at [commit 59de78b](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/tree/59de78bdbb5bed37f41d85a1a24e8102fffc355b/evaluation/voice-demo).
A05 is a two-task time log and A07 is a 65-second multi-task time log with
an explicit 45-to-30-minute correction. The other three recordings remain
private. The five notes are evaluation assets only, not MIT application
assets or commercial redistribution grants. The clean benchmark now
compares the three shortlisted models on all five notes, retaining
reference records for manual inspection of durations, task associations,
project names and discarded amounts. Keep the 65-second note's actual
recognition and correction results pending until that run completes.

### Long work-log result

[Run 48481402550](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48481402550)
on `0ec38f2`: all fifteen clean note/model combinations executed. The
short two-task log preserved both 120- and 60-minute durations for all
three models. The 65.024-second note exposed a critical difference:

| Model | Cold seconds | Lexical WER (85 words) | 45-to-30-minute correction |
| --- | ---: | ---: | --- |
| Base | 5.034 | 16/85 = 18.82% | Ambiguous: both values present, negation omitted |
| HiTZ Small ES | 11.084 | 12/85 = 14.12% | Wrong: omitted correction and kept 45 minutes |
| Parakeet v3 | 10.939 | 3/85 = 3.53% | Preserved explicit negation and corrected 30 minutes |

All three also misspelled at least one project name. Parakeet preserved
the five task durations and explicit negation in the transcript, not
necessarily the final structured extraction. The correct total is 405
minutes (6 h 45 min), not 420. A project catalogue and manual review
remain necessary; no automatic spelling/amount correction is added.

This supports Parakeet as the current accuracy-oriented candidate and
Base as the lightweight alternative, but neither a representative accuracy
claim nor a default switch. HiTZ remains an experimental Spanish model;
its omitted correction is especially important. To diagnose whether
Whisper's silence trimming/concatenation contributes to this failure,
the same clean long note is compared with the current default decoding,
the complete waveform without trimming, and pause-based bounded chunks
without trimming. The experiment reuses the loaded model and reports
chunk counts, empty chunks, lexical WER, timing and actual text. No
production setting or dependency changes; a single note cannot select a
universal segmentation policy. Reproduce in the optional runtime:

~~~bash
python -m scripts.audio_segmentation_comparison --manifest /private/corpus/manifest.json --runtime /private/audio-runtime --id A07
~~~

## Cross-model agreement experiment (2026-12-10)

[Run 48481796691](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48481796691)
on `e86d19f`: all seven workflows passed. Pause-preserving Whisper
decoding on A07 recovered the explicit 45-to-30-minute correction with
Base (four chunks, 14/85 lexical edits, 4.507 s with loaded model) but
not with HiTZ Small ES. Base still made other word/quantity-context
errors. Whole-waveform decoding without VAD also missed the correction.
No change to the production segmentation is justified by one note.

### Combine evidence, not text

An ensemble can expose model-specific failures without inventing a
synthetic merged transcript. `scripts.audio_model_agreement` reads the
existing evaluator's detailed CSV and pairs two distinct model IDs by
recording, preprocessing profile and condition. No extra inference or
dependencies are needed to analyze existing results. Default pair:
Parakeet v3 (accuracy candidate) and Whisper Base (lightweight candidate).

It uses limited, deterministic Spanish cardinal normalization for
diagnostic comparison (0–99, digits, explicit spoken decimal separators,
and articles immediately before a supported unit). It does not infer a
missing decimal separator, round a quantity, correct names, or rewrite
a candidate. This is normalized lexical comparison, not a Spanish
semantic parser. Punctuation, unsupported numeric constructions and
shared ASR mistakes limit what agreement means. Sequence alignment
identifies differing spans; differences containing recognized quantities,
signs, units or negation/correction words get a critical hint.
All differences are retained, even ones without that hint. An unavailable
model or empty/oversized transcript never counts as agreement. Both
original transcripts remain in the evaluator CSV. The report always
requires review and does not select, merge or approve text.

~~~powershell
python -m scripts.audio_model_agreement --detail "C:/private/results/detail.csv" --out "C:/private/results/agreement.json"
~~~

The report may contain private excerpts; keep it outside version control.
The public demonstration uses only the five previously consented fixtures.
Do not interpret the critical hint as an exhaustive risk detector.

Replayed the exact clean Parakeet/Base hypotheses and elapsed times
from the above Actions log using the local implementation:

| Note | Pair result | Critical hint | Sum of cold process times |
| --- | --- | --- | ---: |
| A02 | Lexical agreement | No | 5.618 s |
| A03 | Lexical agreement | No | 5.126 s |
| A04 | Lexical agreement | No | 4.704 s |
| A05 | Disagreement (one word) | No | 5.162 s |
| A07 | Disagreement (including a number and negation) | Yes | 13.700 s |

The clean orders and decimal correction agree after explicit number
normalization. A05 differs in the first verb, while the two durations
agree. A07 contains several differences, including Parakeet's
`45 no` versus Base's `40 35 o` in the correction context. This is
useful evidence for review, not a proof of which model is right.
The pair took 34.310 s in summed cold-process times across five notes
(Parakeet 23.727 s, Base 10.583 s). Actual deployment wall time and
peak memory still need measurement. Sequential execution would avoid
having both weight sets loaded simultaneously. Thirteen synthetic
unit tests passed locally, including decimal/negation disagreements,
missing and failed candidates, and duplicate-result rejection.

Next experiment: evaluate selective second-pass policies against
always-running both models, including noisy conditions, long notes and
unseen speakers. A simple majority vote is not recommended: related
Whisper models can repeat the same error, and agreement can also be
wrong. Do not equate agreement with calibrated confidence. Preserve
mandatory human review for every audio-derived record. No production
multi-model or auto-accept behavior has changed.

## External model research and experimental shortlist (2026-12-10)

Community discussions support using Parakeet ONNX on modest CPUs, but speed
claims use different hardware and corpora. A [CPU runtime comparison](https://www.reddit.com/r/speechtech/comments/1txk3rm/cpu_inference_benchmarks_for_parakeet_tdt_06b/)
reports an ONNX speed versus GGUF memory trade-off. [Local ASR discussion](https://www.reddit.com/r/LocalLLaMA/comments/1xmnepj/best_asr_tts_models_to_date_to_use_locally/)
and [Qwen CPU ONNX discussion](https://www.reddit.com/r/LocalLLaMA/comments/1usiino/how_fast_can_i_get_a_voice_assistant_to_respond/)
suggest Qwen as a contrasting candidate, not an established winner for our data.

| Candidate | Approx. weights | Declared upstream license | Decision |
| --- | ---: | --- | --- |
| [Qwen3-ASR 0.6B](https://huggingface.co/Qwen/Qwen3-ASR-0.6B) / [ONNX INT8 export](https://huggingface.co/csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/tree/68818b2313fe77bd06f6a7c5068ff3ef59d02b8a) | 1 GB | Apache-2.0 upstream | Test independent autoregressive ASR |
| [FastConformer ES CTC](https://huggingface.co/krut42/voice-fastconformer-es-ctc-int8/tree/d7694ab533e189621361a30deb701f189abc7568) | 174 MB | CC BY 4.0 | Test compact Spanish-only CTC |
| [Zipformer 30M ES](https://huggingface.co/surus-ai/zipformer-30m-es-rioplatense-streaming) | 35.2 MiB INT8 | Apache-2.0 | Defer: card reports 20.10% clean general-Spanish WER and 26.43% degraded, versus 5.67% Rioplatense |

The two selected exports are pinned research artifacts, not approved for
distribution. The Spanish CTC card publishes SHA-256 digests for both data
files, checked in the experiment. Qwen export has no explicit license in
its own model card; upstream Qwen weights are Apache-2.0, but export
provenance and notices must be verified before commercial recommendation.
Project code remains MIT; these candidates are neither MIT-weight models
nor new production dependencies. No remote model code is executed.

The experimental ONNX candidate workflow reuses the already pinned
sherpa-onnx 2.0.3 optional runtime and the five existing authorized public
notes. It runs each candidate in a separate CPU process, with identical
pause-based segmentation, on clean decoded waveforms and a reproducible
10 dB whole-waveform white-noise mixture (no re-encoding). It reports
lexical WER, transcript, rejection, model load time, loaded inference
time and Linux process peak RSS via GNU time. The clean and noisy
variants share speakers and content; they are not independent samples.
The job is path-filtered to research code and manually dispatchable.
No result-based catalog or default changes until actual measurements.
Check decimals, correction/negation, tasks and names manually; lower
lexical WER alone does not establish better business-field accuracy.

### Ensemble design direction

[NIST ROVER](https://www.nist.gov/publications/post-processing-system-yield-reduced-word-error-rates-recognizer-output-voting-error)
and [LREC-COLING 2024](https://aclanthology.org/2024.lrec-main.547/)
show how alignment and voting across distinct ASR systems can reduce word
errors. Do not copy their aggregate WER objective into an order or time
entry auto-approval policy. Prefer an explicitly optional sequential
second pass, and preserve the original competing transcripts. A 2-of-3
word vote is not calibrated confidence; correlated omissions and wrong
quantities remain possible. A future cascade should measure missed
critical errors, fraction of notes escalated, latency, peak memory and
exact structured-field correctness on held-out speakers, not just
normalized WER. Context biasing with a supplied project/product catalogue
can be evaluated separately (never infer missing numbers or override
negations). Keep all audio-derived records under manual review.

### Measured ONNX candidate results

[Run 48484852860](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48484852860),
commit `84710c6`: all 30 note/model/condition combinations completed
on Ubuntu/Python 3.12. The two conditions use the same five speech notes
(130 reference tokens each). Four threads, identical pause segmentation;
GNU time maximum RSS covers each process over its entire ten-note run,
not just model weights. Load time excludes Python process startup.

| Model | Clean lexical WER | 10 dB lexical WER | Loaded clean A07 | Peak RSS |
| --- | ---: | ---: | ---: | ---: |
| Parakeet v3 | 14/130 = 10.77% | 15/130 = 11.54% | 2.758 s | 1370356 KiB |
| FastConformer ES CTC | 26/130 = 20.00% | 43/130 = 33.08% | 0.666 s | 679488 KiB |
| Qwen3-ASR 0.6B | 28/130 = 21.54% | 25/130 = 19.23% | 7.793 s | 2633772 KiB |

Parakeet retained the long-note correction in both conditions. CTC was
very fast but made ambiguous decimal errors even on clean A03/A04.
Qwen preserved the decimal order A03 at 10 dB when Parakeet corrupted
the quantity phrase and product words; conversely Qwen changed the
product on A04 while Parakeet was correct. Qwen preserved the explicit
long-note correction but both engines misspelled project names.
The lexical WER counts spoken/cardinal formatting differences and does
not score correct business fields; manual transcript review only.

Keep Parakeet and Base as the primary shortlist. Qwen is a possible
selective third opinion, not a recommended deployment option (higher
memory/latency and unresolved export terms). Do not add CTC to the
supported catalogue or use it to settle decimals; retain its reproducible
research result. No production changes, no fresh recording publication.

## Vosk Spanish research (2026-12-10)

The [official Vosk model catalogue](https://alphacephei.com/vosk/models)
lists Spanish Small 0.42 (39 MB compressed) and Spanish 0.42 (1.4 GB),
both Apache-2.0. The smaller model is the first evaluation candidate for
resource-constrained deployment. Vosk 0.3.45 has Linux/Windows wheels
but depends on the source-only `srt` package; this benchmark explicitly
allows the pinned srt 3.5.3 source distribution in an isolated research
environment only. No change to production binary-only setup or supported
catalogue. The versioned official archive is size-bounded, checked for
unsafe paths, and its observed SHA-256 is recorded. An independently
published upstream digest has not been established; commercial release
review of weights and native binaries is still required.

The new workflow compares Vosk and Parakeet on the same Linux runner,
using the five previously authorized notes, same decoded mono 16 kHz
samples and same seeded 10 dB white-noise mixtures as the ONNX experiment.
Vosk uses native streaming endpoints and 16-bit little-endian PCM without
external silence removal or constrained grammar. Parakeet retains its
usual pause-based segmentation; this compares the practical decoding
pipelines, not identical decoder internals. Both models are loaded once
in separate processes. Report lexical WER, load/inference time, maximum
process RSS and inspect the actual quantities, units, corrections and
project names. No claims before actual results. Vosk grammar adaptation
is a separate possible experiment, not permission to force a known
answer or discard unrecognized words.

### First measured Vosk results

[Run 48491187500](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48491187500),
commit `32be6d8`: installation of Vosk 0.3.45 / srt 3.5.3 and
all twenty model/note/condition decodings succeeded on Linux Python 3.12.
The same runner and five notes were used for both pipelines; Vosk uses
native endpoints and Parakeet uses the existing pause segmentation.

| Model | Clean lexical WER | 10 dB lexical WER | Model load | Loaded clean A07 | Peak RSS (whole 10-note process) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Vosk Small ES | 41/130 = 31.54% | 63/130 = 48.46% | 0.158 s | 1.948 s | 341388 KiB |
| Parakeet v3 | 14/130 = 10.77% | 15/130 = 11.54% | 1.286 s | 2.636 s | 1335244 KiB |

Manual transcript review: Vosk correctly recognized the three clean
order/correction notes including spoken decimals. It lost the initial
two-hour quantity on A05 ("dicho amigos horas"), and on A07 changed
"una hora" to "una obra" and dropped the explicit negation in the
45-to-30-minute correction. At 10 dB it confused units/products
(e.g. "dos siglos" instead of "dos kilos") and failed the three
order/correction notes. The lexical metric includes differences in
written/spoken number representation. No end-to-end business extraction
or representative multi-speaker claim.

Vosk Small is attractive for very low memory and startup time, but the
measured critical errors rule it out as a primary general-dictation
candidate for now. Keep the experiment reproducible without extending
the supported catalogue. The optional big Spanish model is not tested;
the 1.4 GB download weakens the original low-resource rationale.
A constrained grammar is worth exploring only for genuinely restricted
commands with out-of-vocabulary rejection, not for arbitrary orders.
The [upstream adaptation guide](https://alphacephei.com/vosk/adaptation)
describes dynamic vocabulary; [issue 1017](https://github.com/alphacep/vosk-api/issues/1017)
reports poor unknown-word rejection for some Spanish/German small-model
grammars, another reason to avoid forcing business names or quantities.
The current production shortlist remains Parakeet and Whisper Base.
No new recordings or production dependencies. The observed official
archive digest is now pinned for repeated research runs, not an
independent upstream signature. Windows and commercial native component
review remain unvalidated.

## Larger model experiment (2026-12-10)

Interpret the requested 2.5 GB budget as a per-candidate download limit
(decimal bytes), not a process RAM limit or a total runtime disk quota.
The four research candidates are [Whisper Medium](https://huggingface.co/Systran/faster-whisper-medium/tree/4d9f76bb96174a5625e9ed85e89be563d98d528c)
(1.53 GB), [Whisper Large v3 Turbo](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo/tree/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf)
(1.62 GB), [Whisper Large v3 INT8](https://huggingface.co/mukowaty/faster-whisper-int8/tree/c321651ceafe6604ce5fb776e910f380588d8a5b/faster-whisper-large-v3-int8)
(1.56 GB; upstream 128-Mel preprocessor config added at pinned revision),
and [Vosk full Spanish 0.42](https://alphacephei.com/vosk/models) (1.4 GB
compressed, extracted size may exceed download budget). The three CT2
exports declare MIT; Vosk weights Apache-2.0. The pinned original
Hugging Face Large v3 checkpoint declares Apache-2.0; preserve applicable
notices and verify conversion provenance before release. No model or
runtime redistribution is introduced. Vosk full archive is bounded
and checked for unsafe paths; observed digest and expanded bytes logged,
not an independently authenticated upstream checksum.

The separate matrix workflow compares each candidate and Parakeet on
the same runner, using the existing five consented notes and the same
deterministic 10 dB mixtures. Whisper uses the current production
CPU INT8 decoding path; Vosk uses its native endpoints. Model load,
loaded inference, peak process RSS, WER and actual text are reported.
Each candidate is loaded in a separate process, not all at once.
HF metadata and downloaded file sizes enforce the weight cap for CT2;
Vosk has a 2.5 GB compressed and 4 GB expanded safety bound. Peak RAM
may be higher than 2.5 GB; do not treat the download cap as a memory
guarantee. No new production dependencies or default changes.

### Measured larger-model results

[Run 48492204209](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48492204209),
commit `5c1a36c`, completed all four matrix jobs. All 80 decodings
(40 candidate, 40 paired Parakeet) succeeded. Five consented notes,
130 reference words per condition, one speaker, clean and deterministic
10 dB white noise. The normalized edit counts below were recomputed
from the actual logs using the existing bounded Spanish cardinal and
explicit decimal equivalences of the agreement diagnostic. Neither
metric is an end-to-end semantic score; e.g., "2,5 kg" versus "dos kilos
y medio" is still a lexical difference.

| Model | Download bytes | Lexical edits clean/noisy | Number-normalized edits clean/noisy | Peak RSS KiB | Loaded clean A07 seconds (paired Parakeet seconds) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Medium | 1530571713 | 9 / 14 | 5 / 10 | 2198908 | 16.032 (7.695) |
| Turbo | 1621665983 | 8 / 13 | 5 / 10 | 1728456 | 12.780 (2.974) |
| Large v3 INT8 | 1560274044 | 15 / 7 | 10 / 4 | 2620476 | 18.726 (2.644) |
| Vosk full ES | 1484681703 | 30 / 37 | 13 / 18 | 4440284 | 11.872 (6.496) |

Parakeet's clean lexical/normalized edits were 14/2 on all four
runners; noisy edits 15/10 in the three Whisper jobs and 13/9 in the
Vosk job (small variation across hosts). Peak RSS was 1348600–1374452
KiB. Cross-job timing is not a controlled comparison because hardware
speed varies; compare each candidate with its same-run baseline.
Vosk full expands to 2406707287 bytes, so it fits the 2.5 GB model-only
disk cap after extraction but not including runtime/archive; its peak
RSS is about 4.23 GiB. The observed archive SHA-256 is now pinned
in the research workflow, not an upstream signature.

Manual inspection of the transcripts:
- Medium preserved all tested quantities, units, durations and explicit
  corrections in both conditions; project names remained incorrect.
  Its noisy A03 used "2,5 kg" and correctly retained both products and
  quantities while Parakeet corrupted the half-unit phrase and product.
- Turbo preserved the clean long-note correction but lost it at 10 dB
  (kept 45 minutes). Large v3 INT8 instead preserved the noisy correction
  but changed the clean note to 35 minutes. Both misspelled names.
- Vosk full improved on Small (different runner, same corpus/conditions),
  but omitted the decimal separator on clean A04, lost the negation on
  A07, and missed the initial two-hour quantity in noisy A05. Much
  higher RAM than Parakeet despite the compressed archive size.

Keep Parakeet as fast accuracy-oriented candidate and Base as lightweight.
Medium is the most promising larger contrast candidate from this limited
experiment. Parakeet plus Medium is about 2.20 GB of weight downloads,
or about 2.35 GB including Base, excluding dependencies and temporary
download files. Sequential model execution avoids simultaneous weight
residency; these are not peak-memory guarantees. Do not select defaults
or claim commercial correctness from one speaker and five notes.
Keep all candidate experiments out of production until representative
evaluation, license/provenance and Windows deployment checks pass.

## Additional Spanish and multilingual candidates (2026-12-10)

All ten workflows passed at `bf78a1d`. Research expands the shortlist,
not the production catalogue. Candidate revisions:

| Candidate | Approx. assets | Declared upstream/export license |
| --- | ---: | --- |
| [Canary 180M Flash INT8](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-canary-180m-flash-en-es-de-fr-int8/tree/b3fd7d9883a92f767be20b3792b9d54883a2f18f) | 207 MB | CC BY 4.0 upstream |
| [Omnilingual CTC 1B v2 INT8](https://huggingface.co/csukuangfj2/sherpa-onnx-omnilingual-asr-1600-languages-1B-ctc-v2-int8-2026-02-05/tree/5243e02858d1428b8fbeeb5f7f1cc6fccf4d9433) | 1.03 GB | Apache-2.0 |
| [Whisper Turbo ES](https://huggingface.co/nunu-willump/whisper-large-v3-turbo-es-ct2/tree/a941c12bf808bf9e98b3d115f53dd33bd2b4e18b) | 1.62 GB | MIT declared |
| [Whisper Turbo LATAM INT8](https://huggingface.co/nekusu/faster-whisper-large-v3-turbo-latam-int8-ct2/tree/cdc3c64a38e8278e84efe9ea9342a9e15466837c) | 824 MB | MIT declared |

The existing sherpa-onnx 2.0.3 bindings provide Canary and Omnilingual
offline recognizers. Canary transcribes es to es (not translation);
Omnilingual uses CTC decoding and the same bounded pause chunks as
Parakeet. Whisper variants use the production CPU INT8 path. Use
the same five consented notes and same deterministic 10 dB mixtures;
same-run paired Parakeet, four threads, sequential processes, load
time, loaded inference and GNU time maximum RSS. Both lexical WER and
limited number-normalized edit counts are reported from actual inference.
A normalized metric is not a semantic field score. Pinned HF metadata
and local file sizes enforce a 2.5 decimal GB per-candidate asset cap;
no remote model code. Preserve license files where available. Third-party
weight conversion provenance, native licenses and Windows compatibility
remain release gates. No production dependencies, settings or newly
published recordings.

### Measured additional-candidate results

[Run 48494863122](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48494863122),
commit `c48feaa`: four matrix jobs passed, with 40 candidate and 40
paired baseline decodings on the existing five notes. Both conditions
have 130 reference tokens under the lexical and number-normalized
metrics. Each process loaded its model once and used four CPU threads.
All candidate assets fit the per-model download budget.

| Model | Asset bytes | Lexical edits clean/noisy | Number-normalized edits clean/noisy | Peak RSS KiB | Loaded clean A07 seconds (paired Parakeet seconds) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Canary 180M | 207166898 | 129 / 129 (invalid word boundaries) | 129 / 129 (invalid word boundaries) | 767896 | 5.894 (5.312) |
| Omnilingual CTC 1B v2 | 1032344578 | 26 / 23 | 16 / 13 | 2214120 | 32.009 (6.544) |
| Whisper Turbo ES | 1622892435 | 27 / 26 | 7 / 10 | 1728596 | 33.052 (6.600) |
| Whisper Turbo LATAM | 824098752 | 32 / 32 | 13 / 13 | 1392896 | 33.495 (6.559) |

Parakeet normalized clean edits were 2/130 on every runner; noisy edits
9/130 on three and 10/130 on the Canary runner. Peak baseline RSS was
1340676–1360108 KiB. Compare timings only within the paired runner.

Manual transcript inspection:
- Canary emitted concatenated words across all ten decodings, e.g.
  `Doscajasdeleche`. This is a practical output failure but makes WER
  unsuitable for comparing acoustic recognition quality. The existing
  sherpa-onnx export uses individual-token decoding in its token table
  generator; the runtime concatenates token symbols. The exact cause
  of the missing word boundaries is not established. Do not repair
  spaces with the known references or declare acoustic failure. Diagnose
  with original tokenizer/token IDs and an independent export if possible.
- Omnilingual made mixed digit-letter corruptions, e.g.
  `cuarentay5inco` and `rein0 minutos`, and corrupted a noisy decimal.
  No resource or accuracy advantage over Parakeet in this sample.
- Turbo ES recovered the noisy decimal order A03 (singular aguacate)
  and retained the long-note correction in both conditions; however,
  it changed zumo to fuego in noisy A04, and informe to uniforme in
  noisy A07. Still misspelled names. More expensive than Parakeet.
- Turbo LATAM recognized the three order/correction notes in both
  conditions but omitted the 15-minute internal audit duration on
  both long-note decodings, and appended an unsaid farewell in the
  clean long note. Do not promote it just because it is smaller.

No new candidate displaces Parakeet or the promising Medium contrast
candidate on these tests. No production settings or dependencies changed.
The only corpus is still five notes from one speaker and synthetic
white noise, so these are failure-case diagnostics rather than a
representative ranking.

Further interesting but untested options are
[TranscribePsy 250M EU-sub GGUF](https://huggingface.co/qvac/TranscribePsy-250M-EU-sub-gguf)
(305 MB, Apache-2.0 declared with explicit CC BY 4.0 Parakeet lineage;
separate qvac-fabric-speech.cpp runtime) and
[Cohere Transcribe 2 Nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano)
(Apache-2.0, check ONNX export compatibility and actual assets before
including under the budget). Both require independent CPU-runtime
verification. Avoid integrating new engines before tests and licensing
review. Retain the current raw default and mandatory manual review.

## Final GGUF comparison and candidate selection (2026-12-10)

All eleven checks passed at `8891453`. Final experimental candidates:
[TranscribePsy 250M EU-sub Q8_0](https://huggingface.co/qvac/TranscribePsy-250M-EU-sub-gguf)
(~305 MB, Apache-2.0 with CC BY Parakeet lineage),
[Cohere Transcribe 2 Nano Q8_0](https://huggingface.co/cstr/cohere-transcribe-2.0-nano-GGUF)
(~504 MB, Apache-2.0), and an independent
[Canary 180M Q8_0](https://huggingface.co/handy-computer/canary-180m-flash-gguf)
(~218 MB, CC BY 4.0) conversion to diagnose the prior missing boundaries.
Use only the five previously consented public notes and deterministic
10 dB mixtures. Resolve model Hub revision before downloading, enforce
2.5 GB per-file metadata and byte count, record SHA-256 and compare Hub
LFS digest when present. First research run resolves the published main
revision; pin the actual observed revision for subsequent reproduction.
Native binaries are not production dependencies: QVAC engine source
and its GGML setup pin are fixed, CrispASR v0.8.57 release bytes are
checked against the published API digest. Cohere uses verbatim mode to
retain corrections; no grammar or reference-driven postprocessing.
The native engine is launched separately per note, so timings include
cold startup/model load, unlike the loaded Parakeet baseline. Report
native child peak RSS separately. Do not equate these measurements with
production throughput or claim Windows/native license readiness.

### Initial GGUF run

[Run 48497475963](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48497475963):
TranscribePsy compiled successfully from pinned QVAC sources and decoded
all ten variants. Exact resolved Hub revision `7e614f52019c71241714a9202b15508d46c176d9`
and assets 304879584 bytes. Lexical edits clean/noisy: 15/11 of 130;
number-normalized edits 6/8 of 130, versus paired Parakeet 2/10.
Native process peak RSS 830164 KiB on clean A07, cold 13.750 s
(loaded Parakeet 5.390 s, whole-run RSS 1389024 KiB). On the four short
clean notes, native process elapsed 0.546–0.869 s, RSS 363740–397188 KiB.
Retained long-note durations and correction; noisy A03 changed zumo to
zuma, clean A04 said "uno comas setenta y cinco" (decimal marker
ambiguous), and noisy A07 inserted "100 fichajes". Lightweight research
candidate, not a proven replacement for Parakeet. Native and baseline
timing boundaries differ; no production change.

Cohere Nano and Canary GGUF downloaded and executed the first native
command but the evaluator failed to locate its expected text output.
This is an evaluation adapter error, not evidence of model failure.
Use explicit `-of` output base in the retry. All three observed Hub
revisions are now fixed in the evaluator, and LFS SHA-256 is checked.

### Completed GGUF results and shortlist

[Retry 48497963064](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48497963064):
all three matrix jobs succeeded, 30 candidate decodings and 30 paired
Parakeet decodings, including the corrected explicit output path.
TranscribePsy reproduced its earlier normalized and lexical edit counts.
All candidates remain evaluation-only. Model revisions are pinned and
the observed bytes match Hub metadata.

| Model | Asset bytes | Lexical edits clean/noisy | Number-normalized edits clean/noisy (of 130 each) | Maximum native RSS KiB | Cold clean A07 seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| Cohere Transcribe 2 Nano Q8 | 504498240 | 5 / 5 | 2 / 2 | 1027524 | 5.296 |
| TranscribePsy EU-sub Q8 | 304879584 | 15 / 11 | 6 / 8 | 830012 | 13.756 |
| Canary 180M Q8 | 218447648 | 56 / 51 | 43 / 37 | 571700 | 4.771 |

Paired Parakeet normalized edits were 2/130 clean and 9–10/130 noisy.
In the Cohere job its peak whole-process RSS was 1415632 KiB and loaded
clean/noisy A07 inference took 6.770/6.771 s, versus Cohere cold
5.296/6.168 s. These timings have distinct load boundaries; comparisons
are limited to the same runner, not universal hardware performance.
Cohere's short-note cold times were 0.833–1.140 s.

Manual transcript inspection: Cohere retained all tested order quantities,
products, units, durations and explicit corrections across the ten
variants, with name errors on the long note (including Kwanzaa and
Queensland). This is not end-to-end record correctness. Canary GGUF
resolved the previous ONNX missing spaces without reference-driven
repair but truncated both 65-second notes, losing multiple tasks and
the correction. Do not select this pipeline. A bounded segmented
Canary test could be a separate future study; it is not necessary to
keep expanding the present shortlist. TranscribePsy is compact but
has an ambiguous decimal, noisy product substitution and spurious
100 in the noisy long note.

#### Freeze the exploratory shortlist

| Role | Model | Approximate weight download | Status |
| --- | --- | ---: | --- |
| Lead accuracy/resource candidate | Cohere Transcribe 2 Nano Q8 | 504 MB | Experimental worker; synthetic short/long and contrast checks passed on Windows/Linux |
| Established CPU reference | Parakeet v3 INT8 | 671 MB | Already selectable in optional worker, accuracy and speed reference |
| Independent higher-capacity contrast | Whisper Medium | 1530 MB | Selectable in the optional catalog, MIT-declared weights; preserved quantities/corrections on prior ten variants |
| Minimal existing runtime option | Whisper Base | 145 MB | Already selectable; correction omission risk |
| Lightweight reserve | TranscribePsy EU-sub Q8 | 305 MB | Experimental native runtime, related to Parakeet; not independent ensemble evidence |

The 2.5 GB budget is now also a target for aggregate installed model
weights. Cohere+Parakeet+Base
is approximately 1.32 GB; adding the TranscribePsy reserve is about
1.63 GB. Cohere+Medium+Base is approximately 2.18 GB. Cohere+Parakeet+
Medium exceeds 2.5 GB, so use alternative profiles instead. These
figures exclude runtime, archives, caches and temporary disk space,
and do not bound peak RAM. Do not require all models to be installed.

No further general model search is needed before validating the
shortlist. Next gates: held-out multiple Spanish speakers, realistic
background interference, accents and quiet speech, explicit business
field accuracy (including task association/negation, not merely WER),
independent model errors and selective contrast, CPU timing/memory
on target Windows hardware, and native runtime/weight license review.
Cohere is the strongest candidate on this small corpus, not yet a
certified default. Keep the existing application behavior, raw default,
MIT project code, optional CPU path and mandatory manual review.

### Sequential contrast integration check

[Run 48503839643](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48503839643)
on `5cd4ba4` exercised the actual production sequential subprocess path
with Parakeet and Whisper Base, including cold loads. A02: 2.911 s, lexical
agreement after explicit digit/word normalization; A07: 7.418 s, critical
disagreement (alternate lost the negation in a 45-to-30-minute correction).
This demonstrates contrast behavior, not semantic equivalence, confidence
calibration or automatic accuracy gains. No remote speech calls occurred.

### Routine validation versus historical research

The shortlist is frozen. Keep the general Tests, dependency/image security,
Windows installer, optional CPU smoke, CPU model comparison, Spanish
catalog (including a real Medium model-load check), and human voice
evaluation as automatic integration checks. The five exploratory ONNX,
GGUF, large-model, specialized-model and Vosk workflows retain their
scripts, pinned inputs, jobs and manual dispatch entry points. They do
not need to download all rejected candidates after every application
change. Run them on demand from GitHub Actions after the workflow files
exist on the default branch. This does not certify native GGUF candidates
or remove the need to rerun research when their implementations change.

The full Vosk job in [run 48504421506](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48504421506)
timed out while downloading (654311168 of 1484681703 bytes after 300 s);
the three Whisper jobs succeeded. No Vosk inference result was produced
in that job. Retain the SHA-256 and size bound, but allow a bounded
900-second download and 30-minute research job for a deliberate rerun.
The earlier Vosk comparison remains historical evidence; the model is
not in the deployment shortlist.

### Native Cohere qualification and aggregate budget

[Run 48557270391](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48557270391)
verified the real Cohere/Parakeet contrast in both directions on Linux
and Windows. Both produced lexical agreement on the short synthetic
fixture. The optional Python dependency audit reported no known
vulnerabilities (not an audit of every bundled native component).
Whole-note Cohere recognition failed repeated-phrase coverage identically
on both platforms: 8/9 phrases at 24.80 s and 23/25 at 68.89 s.
The experimental worker now prefers natural pauses near five seconds,
preserves every sample, and permits continuous chunks up to 20 seconds
before rejecting for review. Keep the existing strict long-note test;
do not infer representative accuracy from repetition.

For the 2.5 GB aggregate weight budget, prioritize Cohere+Whisper Medium
(~2.035 GB), a distinct higher-capacity contrast candidate, or
Cohere+Parakeet+Base (~1.32 GB) for a faster alternative. Do not select
a default based on synthetic repetition alone. Runtime packages, model
metadata, caches, temporary downloads and process RSS are separate.

[Run 48558843869](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48558843869)
passed all four native qualification matrix jobs. After pause segmentation,
both platforms recovered 9/9 and 25/25 complete synthetic phrases, with
silence rejection. Cohere/Parakeet agreed on the short fixture (3.76 s
Linux, 4.82 s Windows, cold pair). Cohere/Medium correctly raised a
critical disagreement (5.55 s Linux, 14.06 s Windows): Medium misrecognized
the quantity. These results validate the mechanism, not the accuracy of
all long speech or a deployment default. The optional setup accepts
`--max-model-bytes 2500000000` for pre-download aggregate asset checking
and records actual asset sizes. The model budget excludes runtime and RAM.

### Risk-policy replay without additional inference

The agreement report now includes the actual `needs_contrast` decision for
each successful primary, estimated secondary runtime saved, missed
disagreements, missed critical hints, and skipped unavailable comparisons.
Run it on existing paired CSV hypotheses with either model as primary.
The aggregate output does not print private excerpts. Agreement and critical
hints are lexical proxies, not ground truth or semantic accuracy. A skipped
unavailable comparison is unknown, not safe. The estimated saving is a sum
of recorded alternate inference times, not an end-to-end latency benchmark.
The synthetic regression deliberately retains a missed critical case
("leche" versus "dos cajas de leche") to document the limitation.
Keep `always` as default, and use `risk` only with measured tradeoffs.

The baseline [run 48567485876](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48567485876)
selected contrast for all five consented original notes under the expanded
risk policy, with zero estimated time saved. There was one critical
disagreement and none skipped on this small sample. This does not
establish a population-wide miss rate.

The human evaluation now also tests the final production Cohere worker
with Parakeet or Whisper Medium in separate matrix environments, each
limited to 2.5 GB of model assets. It reuses only the existing pinned
consented subset. New pair jobs report aggregate metrics, no transcripts
or reference excerpts. The reference-relative report detects shared
critical lexical errors despite model agreement and critical primary
errors skipped by the risk policy. These are diagnostic proxies, not
semantic or business-record accuracy. A missing reference/comparison is
explicitly unavailable, never counted as correct.

[Run 48569789270](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/48569789270)
successfully evaluated five original notes with each production pair.
Lexical WER: Cohere 12.31%, Parakeet 10.77%, Medium 7.69%, Base 14.62%,
HiTZ Small ES 17.69%. The reference-relative detector flagged 0/5
Cohere, 0/5 Parakeet and 1/5 Medium critical discrepancies. Both Cohere
pairs agreed lexically on four notes; Medium differed critically on one,
Parakeet differed noncritically on one. Risk selected all five in both
directions, with no estimated savings. Total cold inference times for
the five notes: Cohere 9.538 s and Parakeet 14.026 s in their pair job;
Cohere 15.438 s and Medium 74.295 s in the separate pair job. Runner
timings vary; these are not target-PC latency or peak-memory measurements.
Prefer Cohere+Parakeet as an experimental balanced pair; keep Medium
selectable, unchanged defaults and mandatory review. Do not equate the
lexical detector with field-level ground truth or assume the ranking
generalizes beyond the five-note, single-speaker sample.

### Stable synthetic comparison inputs

Routine CPU model comparison uses the same fixed short synthetic Ogg on
Windows and Linux, avoiding dependence on runner APT mirrors and making
the inputs identical. The metrics-only additional synthetic correction
and time-log generation remains available via manual workflow dispatch
with `generate_extra_speech=true`; it requires espeak-ng and ffmpeg on
Linux. The separate automatic long-note, correction, consented human
voice, contrast and functional regression tests are unchanged. Do not
interpret a fixed short-note comparison as a full speech accuracy test.

### Research scripts and deployment packages

The historical candidate, GGUF, large-Whisper, specialized, Vosk and
synthetic model-comparison scripts run from a source checkout, not from
the Windows installer or service container. The experimental entry
points, pinned weights and manual workflows remain in the repository.
Operational setup, smoke-test helpers, backups and supported corpus
evaluation utilities remain packaged; actual model availability depends
on the selected independent runtime and supported platform.
