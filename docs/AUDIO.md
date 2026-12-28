# Optional WhatsApp audio (development preview)

The default text and signed JSON ingestion paths are unchanged. Enable audio
only for explicitly selected WhatsApp Cloud API source names. The same
authenticated webhook receives voice notes; no new public endpoint, GPU,
paid speech API or external transcription service is required for local mode.
Explicit Gemini and Azure Speech API modes and sequential contrast are
available below. The extraction provider is separately configured.

For the per-user Windows launcher, use the [desktop audio options](DESKTOP_OPTIONS.md)
after provisioning the trusted runtime documented below. No separate dotenv
is needed for that launcher; the server/CLI setup remains unchanged.

## Setup on a native Windows or Linux host

Start with an already working text-only installation and a synthetic test
number. The optional runtime uses Python 3.12, 3.13 or 3.14 (64-bit), faster-whisper
1.2.1, PyAV 18.1.1 and CTranslate2 4.9.2 in a **separate** environment.
It does not modify the main app virtual environment, requirements or
installer. The native installer has a separately bundled Python version;
use an installed supported Python to provision audio. Native installer
automation and container installation are not yet validated. Use a
separate base Python installation outside the replaceable application
release directories, not the bundled release Python or its venv.
The isolated runtime and model
loaded successfully with Python 3.14 on the Windows CI runner; full
speech-recognition acceptance is separate.

From the repository checkout, with a supported Python:

~~~powershell
python -m scripts.setup_audio --engine parakeet --directory data/audio-runtime
~~~

For an installed application, use the installed copy of
`scripts/setup_audio.py` with a supported Python and an administrator-owned
absolute runtime directory outside the replaceable application payload.
For native Windows scheduled-task deployments, the separate Python must be
available to LocalService and the runtime/model directory must have appropriate
read/execute permissions for that account; neither LocalService nor
arbitrary users should have write access. Keep executable dependencies
outside the application-writable data directory. On Windows Python
3.13+, setup's private `0o700` runtime directory requires an explicit
post-provisioning LocalService read/execute ACL even if its parent is
already accessible. Follow the [Windows deployment instructions](WINDOWS_LOCAL.md)
rather than weakening the setup's private-by-default behavior. The script refuses to overwrite an existing runtime directory. It installs
binary wheels and downloads the selected pinned model. Parakeet TDT 0.6B
v3 INT8 is the recommended experimental candidate after the [comparison](AUDIO_MODELS.md).
It uses sherpa-onnx 2.0.3 on CPU, with faster-whisper's local VAD shared.
See [Install Whisper Small locally](#install-whisper-small-locally) for
Whisper setup. The catalog supports named models and multiple downloads into
a shared optional runtime:

~~~powershell
python -m scripts.setup_audio --list-models
python -m scripts.setup_audio --model parakeet-v3 --model whisper-base --directory data/audio-runtime
python -m scripts.setup_audio --model whisper-base --mit-weights-only --directory data/audio-mit
~~~

Each command that installs requires a fresh directory; no existing runtime is
overwritten. Named models live under `models/<id>`; legacy `--engine`
retains `model/`. The installer records sources, pinned revisions and declared
weight licenses in `catalog.json`. Copy one printed primary configuration into
the application's private dotenv; optionally configure a second installed
model as described under sequential contrast. Other weights remain unloaded.
`--mit-weights-only` rejects non-MIT model weights before creating a directory.
It is not a license certification of all third-party libraries. The final
shortlist is Cohere Nano, Parakeet, Whisper Medium,
Whisper Base and TranscribePsy; see [results](AUDIO_MODELS.md). Parakeet,
Medium and Base are selectable in the existing local runtime. Cohere Nano
is an explicitly experimental selectable candidate (see below); TranscribePsy
remains research-only. Native worker qualification and license review remain
required before commercial use. Distil ES was removed
from new setup choices because of decimal errors and substantially higher
latency. Existing local Whisper-format installations are not deleted or
disabled. None of the shortlisted models is certified on representative
speech yet. Omitting the engine retains the existing Whisper setup behavior;
the script prints an explicit `AUDIO_ENGINE` value. Local speech recognition
requires internet only during provisioning and for WhatsApp's API, not for
recognition itself. Setup checks that the model loads in CPU INT8 mode.
The Parakeet model download is about 671 MB. Download time depends on the
network and machine; no low-end laptop benchmark has yet been run. If setup fails,
inspect the error, remove only the newly created incomplete runtime after
confirming its path, and retry. Do not copy model files or dependencies into
the application's main environment.

Copy the two absolute paths and `AUDIO_ENGINE` printed by the script into
the private `.env`, then set:

~~~dotenv
WHATSAPP_AUDIO_SOURCES=["whatsapp"]
META_MEDIA_ACCESS_TOKEN=<authorized Meta access token>
META_GRAPH_VERSION=<supported version, e.g. vXX.X>
AUDIO_LANGUAGE=es
AUDIO_PREPROCESS=raw
~~~

Use the actual supported Graph version shown by Meta (not the placeholder).
The Meta token must have `whatsapp_business_messaging` permission and access
to the selected phone asset. Use a separate production credential, keep it
out of logs and Git, and rotate it according to Meta's requirements. See
[official media URL retrieval](https://www.postman.com/meta/whatsapp-business-platform/request/ptjyi84/retrieve-media-url)
and [download](https://www.postman.com/meta/whatsapp-business-platform/request/zsq66eh/download-media).
The default source name is `whatsapp` for `META_PHONE_ID`; additional source
names are the keys in `WHATSAPP_SOURCES`. Select only the intended names,
not JSON sources. Multiple selected numbers need token access to each.
Language is `es`, `en` or `auto` for Whisper. Parakeet recognizes its
supported European languages automatically; the language field does not
force the language for that engine. Existing configurations without
`AUDIO_ENGINE` continue using Whisper. No automatic fallback or cloud
transcription. Existing Meta app secret and webhook
verification remain required. Restart the service normally.

## Install Whisper Small locally

The installer downloads the pinned faster-whisper/CTranslate2 export of
Whisper Small (about 486 MB) and checks that it loads with CPU INT8. The
worker expects a CTranslate2 model directory containing `config.json`,
`model.bin` and `tokenizer.json`. Keep any `whisper.cpp` GGML/GGUF weights
with their own runtime.

Run the commands from the repository root with a supported Python. Use a
fresh directory for each installation and select the instructions for the
OS that runs the application.

**Windows (PowerShell)**

~~~powershell
$audioRuntime = Join-Path $env:LOCALAPPDATA 'message-extraction-pipeline\audio-whisper-small'
python -m scripts.setup_audio --model whisper-small --directory $audioRuntime

$audioPython = Join-Path $audioRuntime 'venv\Scripts\python.exe'
$audioModel = Join-Path $audioRuntime 'models\whisper-small'
& $audioPython -I -m pip check
& $audioPython -I app/audio_worker.py $audioModel es whisper --profile raw --check
~~~

For a Windows scheduled service, use an administrator-owned runtime path
and grant the service account read and execute access as described in the
[Windows deployment instructions](WINDOWS_LOCAL.md).

**Linux or WSL (Bash)**

~~~bash
audio_runtime="$HOME/.local/share/mep-audio-whisper-small"
python -m scripts.setup_audio --model whisper-small --directory "$audio_runtime"

audio_python="$audio_runtime/venv/bin/python"
audio_model="$audio_runtime/models/whisper-small"
"$audio_python" -I -m pip check
"$audio_python" -I app/audio_worker.py "$audio_model" es whisper --profile raw --check
~~~

`--check` loads the local model and exits without transcribing audio. It can
run offline after installation. Copy the absolute `AUDIO_PYTHON` and
`AUDIO_MODEL_DIR` values printed by the installer into the application's
private `.env` and set `AUDIO_ENGINE=whisper`. For Spanish voice notes, use
`AUDIO_LANGUAGE=es` and `AUDIO_PREPROCESS=raw`. Set up the WhatsApp source
and its credentials as described above when you are ready to enable audio.

To install another size, use `--model whisper-base` or
`--model whisper-medium` with a fresh runtime directory and use the matching
`models/<id>` path. Base previously missed the quantity on the synthetic
voice fixture on both Windows and Linux. See the
[audio model comparison](AUDIO_MODELS.md) for the measured differences.

## Experimental Cohere Nano (Spanish CPU only)

The `cohere-nano` catalog selection downloads the pinned 504.5 MB Q8 GGUF
and installs hash-pinned CrispASR 0.8.57 CPU wheels in the optional runtime.
It verifies the exact model size and SHA-256 before the load check.
It is not the default and does not change existing environments.

~~~powershell
python -m scripts.setup_audio --model cohere-nano --model parakeet-v3 --max-model-bytes 2500000000 --directory data/audio-cohere-runtime
~~~

For a higher-capacity contrast, replace `parakeet-v3` with `whisper-medium`.
The optional `--max-model-bytes` checks the combined pinned model asset
sizes after isolated dependency provisioning but before any model download.
The installer also verifies actual model asset sizes and records them in
`catalog.json`. The limit excludes runtime dependencies, license files,
caches and temporary disk space. It is not a process RAM limit.

Use the printed `AUDIO_PYTHON`, `AUDIO_MODEL_DIR`, and `AUDIO_ENGINE=cohere`
for the primary, or select `AUDIO_SECONDARY_ENGINE=cohere` and the matching
model directory for sequential contrast. This preview requires
`AUDIO_LANGUAGE=es` and `AUDIO_PREPROCESS=raw`.
It rejects absent speech with local VAD, prefers pause-bounded chunks
of up to five seconds, and pads short chunks with 400 ms of silence at
each end. If no suitable pause exists within five seconds, it permits the
first later pause within 20 seconds; longer continuous speech fails for
review rather than being cut mid-word. All input samples are retained.
The fixed padding recovered the entire synthetic phrase on Linux and
Windows; raw input missed a quantity and word boundary. Pause segmentation
also recovered all 9 and 25 phrases in repeated synthetic long notes on
both OSes. The original waveform is not rewritten, and no result-dependent
choice between profiles is made. Representative-speaker and commercial
native dependency validation remain outstanding. The native binding runs
only in the existing isolated worker, not as an external executable or
server. Mandatory human review remains.

## Behavior and limits

- Ogg/Opus only (standard voice notes), one audio stream, at most 4 MiB and
  120 decoded seconds per note. Other audio formats or over-limit notes fail
  visibly through the existing retry/review path rather than silently
  producing an order. Audio is never accepted from the signed JSON bridge.
- A signed event stores only its media reference and a pending placeholder
  atomically in the existing SQLite inbox, before HTTP acknowledgement.
  No downloading or transcription runs inside the webhook. Duplicate
  message IDs are ignored; text/audio retain the existing batch chronology.
- The worker retrieves metadata from the fixed Graph host, bound to the
  configured phone ID, and downloads only an approved Meta attachment URL
  over HTTPS. No redirects, caller URLs or environment proxies. It verifies
  size, Ogg signature and SHA-256. A fresh URL is requested on a retry.
- A separate bounded subprocess decodes and transcribes in memory with
  local files only, CPU INT8 and at most four inference threads. For notes
  of up to five seconds, VAD checks that speech is present without cropping
  the recording, and 400 ms of silence are added on each side before
  decoding. The fixed synthetic test recovered the spoken quantity and
  product on both platforms with this preprocessing, but still confused
  the unit. Parakeet recognized the entire short test sentence on both
  systems in the separate comparison. Parakeet notes longer than 20 seconds
  are partitioned at detected pauses into bounded chunks, preserving the
  full waveform whenever possible. If long VAD-classified silence prevents
  partitioning, trim the excess silence while retaining all detected speech
  and a margin where possible. If no suitable speech boundary exists the
  note fails for review instead of being cut mid-speech. All local engines have the same 120-second input
  ceiling. None guarantees correct transcription. The child process is not
  a hardened OS sandbox. Each audio processing slice has a 240-second
  budget. If that deadline expires after durable progress and notes remain,
  the same batch is queued for continuation without charging a failed
  attempt; attempt identifiers still increase. A deadline without progress
  follows the existing bounded retry/review path. Extraction starts only
  once all notes are transcribed. A secondary whose deadline has expired
  is marked unavailable without reserving another cloud call. Long queues
  may delay text processing because the app deliberately retains one worker.
- Raw audio is not written to the application database, logs or files and
  is not sent to a speech API in local-only mode. With explicitly enabled
  remote recognition or remote contrast, validated decoded audio is sent
  only to the selected speech provider. The primary transcript replaces the
  placeholder atomically; the media reference is cleared, so a later
  extraction retry need not download again. The transcript follows the
  normal local privacy pipeline and text-retention policy; pseudonymization
  is not anonymization. WhatsApp/Meta remains an external service. Obtain
  appropriate authorization and privacy/retention approval before using
  real voices. Review original voice messages in WhatsApp when needed.
- Audio-derived batches always require human review, regardless of
  `AUTO_ACCEPT`. Transcription errors, silence, ambiguous quantities and
  uncommon names are possible. A failure must be reviewed or reprocessed;
  never assume silence means no order.
- Model weights, dependencies and their licenses must be reviewed for the
  deployment. Faster-whisper and CTranslate2 are MIT; PyAV/FFmpeg and the
  transitive packages retain their own licenses. No runtime or weights are
  bundled or redistributed here. Model source:
  <https://huggingface.co/Systran/faster-whisper-small/tree/536b0662742c02347bc0e980a01041f333bce120>.

## Optional Gemini API transcription

Choose the speech engine independently of the order extraction provider.
Local transcription remains the default; no cloud fallback occurs after a
local error. The Gemini option is intended for a separately authorized,
business-use deployment, not a way to send real recordings to free-tier
AI services. It is not benchmarked against the local models yet.

Use an existing trusted audio Python runtime, or provision only the decoder
(without any ASR weights, faster-whisper or sherpa-onnx):

~~~powershell
python -m scripts.setup_audio --decoder-only --directory data/audio-decoder-runtime
~~~

Copy the printed absolute `AUDIO_PYTHON` path to the application's private
dotenv and configure the normal WhatsApp/Meta media settings above, plus:

~~~dotenv
AUDIO_ENGINE=gemini
AUDIO_ALLOW_CLOUD=1
AUDIO_API_MODEL=gemini-4-hydrogen
AUDIO_API_KEY=
AUDIO_LANGUAGE=es
AUDIO_PREPROCESS=raw
AI_DAILY_CALL_LIMIT=100
AI_MONTHLY_CALL_LIMIT=2000
~~~

Use a supported audio-input/text-output Gemini model ID actually available
to your project; the example is from Google's
[audio understanding documentation](https://ai.google.dev/gemini-api/docs/generate-content/audio).
Enter the independent key in the private environment file, not in Git or
the operator UI. No model directory is required. The example call limits
are illustrative, not recommendations for a specific budget; set positive
daily and monthly limits suited to the deployment. These limits are shared
with order extraction and its fallback: each attempted cloud audio operation
reserves one call before retrieval, conservatively even if decoding fails.
Token counters from successful Gemini responses include reported thinking
tokens and are recorded as `audio:<model>`. Existing token limits are
observed-usage thresholds, not pre-reserved cost ceilings; failures and
missing provider usage may not be reflected in token totals. Use provider
quotas, billing alerts and budget controls as well.

The isolated decoder validates Ogg/Opus and the 120-second limit and produces
16 kHz mono PCM WAV in memory (at most about 3.84 MB); the API receives
only that audio and a fixed verbatim transcription instruction, in one
inline HTTPS request to Google's fixed endpoint. No Files API, conversation
history, business catalog, sender ID, Meta token, tool calls or automatic
cloud fallback. Cloud decoding uses raw samples without local denoising
or VAD. An empty, blocked, incomplete, oversized or malformed result
fails to the existing retry/review path. No new public webhook or app
dependency; the same mandatory review and transcript privacy processing
apply. Do not equate prompt instructions with reliable verbatim recognition.

**Privacy:** the original speech (including names and other personal data
spoken aloud) is not pseudonymized before this API call. Review the
[Gemini API terms](https://ai.google.dev/gemini-api/terms), the provider's
data processing agreement, retention, transfers, lawful basis and customer
notice/authorization before enabling. For business API clients offered in
the EEA, Switzerland or the UK, the current Google terms require Paid
Services; Gemini API access qualifies through a Cloud project with active
billing. The service may retain limited logs even on paid access; this
is not an offline or EU-residency guarantee. Keep `AUDIO_ALLOW_CLOUD=0`
and a local engine if external speech processing is not permitted.
Live service compatibility and actual billing/accuracy remain unverified;
CI only uses mocked Gemini requests and synthetic offline decoder tests.

## Pilot acceptance and disable

1. Run the existing text-only tests, then the audio regression tests. Tests
   use mocked Meta and transcription, not real customer data or paid APIs.
   The separate path-filtered CPU audio smoke workflow provisions the optional
   runtime on Windows and Linux and transcribes a short synthetic Spanish
   fixture. Reproduce from a checkout with
   `python -m scripts.audio_smoke --runtime data/audio-runtime --engine parakeet`
   after Parakeet setup. The selected candidate must pass the same original
   quantity, unit and product criterion. Whisper's observed mistakes remain
   documented in the comparison; Whisper is retained as a selectable
   experimental backend, not certified on this fixture.
   The 1.76-second Ogg/Opus fixture says "Dos cajas de leche", was generated
   with eSpeak (`espeak -v es -s 145 -w voice.wav 'Dos cajas de leche.'`)
   and FFmpeg (`ffmpeg -i voice.wav -ac 1 -ar 48000 -c:a libopus -b:a 9k -application voip synthetic-voice.ogg`).
   It contains no recording of a person. The smoke checks quantity, unit and
   product words and reports elapsed time; it is not a representative accuracy or
   low-end hardware benchmark.
2. On the target CPU, send a synthetic voice note containing catalog
   products and quantities to an authorized test number; send a text
   correction in the same batch. Confirm the transcript, proposal, forced
   review, export and duplicate handling. Measure elapsed time and peak RAM.
3. Test an unsupported or oversized note, expired media, a revoked token,
   an interrupted worker and a disabled audio source. Check that no
   placeholder is sent to the order extraction provider.
4. To disable new audio, set `WHATSAPP_AUDIO_SOURCES=[]` and restart. Resolve
   or explicitly ignore any outstanding audio reviews, or re-enable the
   original source and reprocess. Do not change the phone ID to recover an
   old reference. Remove the optional runtime only after draining or
   resolving queued audio. Text and signed JSON sources continue unchanged.
   Before reverting to a release without audio support, stop ingress,
   disable audio, and resolve all outstanding audio-derived jobs (including
   unassigned inbox messages). The old release cannot recognize pending
   audio placeholders or enforce audio-specific human review. Never use an
   older executable with a database containing unresolved audio work.
   The database also rejects legacy claims of audio-derived jobs and
   resolution of pending audio without clearing the media reference.
   These guards may block processing in an older release; they do not
   make a downgrade safe or supported with unresolved audio.

This is an experimental increment, not a production certification.

See [CPU transcription model evaluation](AUDIO_MODELS.md) for the separate
comparison of Whisper Base, Small and Parakeet. No extra dependency is
installed by this benchmark into any deployed runtime.

## Local signal conditioning (experimental)

The decoder always validates and decodes Ogg/Opus, mixes to mono and resamples
to 16 kHz. No new network call, GPU, external command or Python dependency is
required by preprocessing. Select a profile with `AUDIO_PREPROCESS`:

- `raw` (default): preserve decoded samples; use existing VAD/pause segmentation.
- `standard`: remove DC offset and apply limited amplitude normalization (at
  most 3x gain, 0.90 peak target), without changing duration or clipping.
- `denoise`: standard conditioning plus conservative short-time spectral
  subtraction using only detected non-speech windows, excluding speech
  boundaries. Requires at least 20 eligible noise-reference frames; otherwise
  returns the standard waveform. Attenuation has a 0.60 amplitude floor,
  preserving weak speech. No inference-based reconstruction of words.

The optional CPU smoke compares clean, quiet and fixed synthetic noise (10 and
0 dB input SNR) with all four profiles, validates length and finiteness,
and measures latency. It does not silently choose the best-looking transcript.
Keep raw as the default until representative field-level tests support a
change. Spectral suppression may help steady background noise but can harm
speech, especially overlapping voices or music. It is not a general source
separator; no automatic spelling/number correction is performed.

The initial experiments are documented in [AUDIO_MODELS.md](AUDIO_MODELS.md).
In particular, normalization sometimes damages Parakeet's clean or weak
speech transcription and none of these profiles recovered the original
critical words at the tested noisy conditions. Do not treat denoise as a
reliability guarantee. Prefer raw until a particular model and profile
are validated on representative authorized recordings.

The fourth optional profile, `dehum`, suppresses stationary mains
interference at 50 and 60 Hz with smooth narrow frequency-domain stopbands
(±1 Hz stop, ±5 Hz transition boundary) and reflection padding. It preserves
duration and does not normalize amplitude. It is not a broadband denoiser.
The default remains raw. The private-corpus evaluator described in
[AUDIO_MODELS.md](AUDIO_MODELS.md) can test all four profiles without changing
production settings or submitting recordings to inference APIs.

## Optional sequential contrast

Keep the primary local engine configuration unchanged. A blank
`AUDIO_SECONDARY_ENGINE` disables the new capability. For example, install
both existing supported models with a fresh optional runtime:

~~~powershell
python -m scripts.setup_audio --model parakeet-v3 --model whisper-medium --directory data/audio-contrast-runtime
~~~

Configure the printed absolute interpreter and primary Parakeet model
directory, then set the secondary engine and its absolute model directory:

~~~dotenv
AUDIO_ENGINE=parakeet
AUDIO_SECONDARY_ENGINE=whisper
AUDIO_SECONDARY_MODEL_DIR=C:/trusted/audio-contrast-runtime/models/whisper-medium
AUDIO_SECONDARY_POLICY=always
AUDIO_LANGUAGE=es
~~~

Alternatively use `whisper-base` as the second model. Do not select the
same engine and resolved model directory twice. The models execute in
sequence and share one downloaded recording and one 240-second batch
deadline; this does not guarantee peak RAM or latency on target PCs.
The two policies are `always` (every successful primary) and `risk`
(Spanish lexical indicators of quantities, units, negations, corrections,
inaudible text, or at least 30 normalized tokens). Common abbreviations,
hundreds/thousands, business/order verbs, time-log vocabulary and date
cues also trigger contrast even without a recognized quantity. Risk is
an uncalibrated heuristic, not a confidence score; a primary that loses
all cues (for example just "leche" instead of "dos cajas de leche") can
still skip a critical error. Prefer the unchanged `always` default for
orders and time logs until the policy has been evaluated on representative
speech.
Primary failure retains the existing retry/review behavior, with no silent
cloud fallback.

For local/cloud contrast set `AUDIO_SECONDARY_ENGINE=gemini` or
`azure_speech` with the corresponding explicit cloud credentials, opt-in,
and call limits. The primary remains local; the remote secondary receives
the raw canonical decoded speech, not the primary transcript. No remote
request is made when the secondary is blank or a risk check skips it.
Only one remote speech service can be configured at a time in this version.

The original primary transcript is the only one supplied to structured
extraction. The alternate text and comparison status are committed with
the primary, remain separate in the authorized operator review panel
and order-enabled operator API, and are cleared by the same resolved-text
retention policy. The comparison
normalizes only bounded Spanish lexical/number equivalents. It never
rewrites the primary or chooses a winner. Disagreements and unavailable
contrast are flagged; all audio-derived proposals still require review.
A secondary model failure or exhausted call budget retains the primary;
it is not retried automatically after the primary has been committed.
Database failures still follow the durable retry path. No false claim of verified agreement
or production accuracy. Cohere Nano has an experimental native CPU
integration tested on Windows and Linux; TranscribePsy remains a research
candidate. Existing default paths are kept.

## Microsoft enterprise speech option

Use the model-free decoder or the existing local runtime. Configure
the regular Meta media settings and, for standalone Azure Speech:

~~~dotenv
AUDIO_ENGINE=azure_speech
AUDIO_ALLOW_CLOUD=1
AUDIO_AZURE_RESOURCE=
AUDIO_API_KEY=
AUDIO_LANGUAGE=es
AUDIO_PREPROCESS=raw
AI_DAILY_CALL_LIMIT=100
AI_MONTHLY_CALL_LIMIT=2000
~~~

Enter the resource name (not a URL) of a customer-approved Azure Speech
resource, and its independent subscription key in the private dotenv.
Choose a region and resource that support the
[fast transcription API](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/fast-transcription-create).
The fixed HTTPS endpoint uses REST version 2025-10-15, sends only validated
mono WAV and locale definition (es-ES by default; omit the locale for
auto detection) in a synchronous multipart request, without Blob storage.
Profanity filtering is explicitly disabled to avoid removing spoken content. No redirects, SDK, tools or application
context. Azure Speech is billed by audio usage; the existing shared
call limit applies but LLM token counters are zero, not a price estimate.
Review the organization's service terms, region, retention, privacy,
network policy and budget before enabling. Key-based authentication is
supported in this preview; Entra managed identity is a separate future
enterprise option. No live service or tenant acceptance is claimed.

Microsoft 365 Copilot is distinct from Azure Speech and Azure OpenAI.
The [Copilot Chat API](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/api/ai-services/chat/copilotconversation-chat)
is a beta delegated-user interface with broad Graph permissions and
does not support application permissions. Do not automate its consumer
web UI, capture session cookies, or require those scopes for a WhatsApp
worker. A separate direct Copilot Studio integration is possible through the
[Microsoft 365 Agents SDK](https://learn.microsoft.com/microsoft-copilot-studio/agents-experience/integrate-copilot-studio-web-native-apps).
The Microsoft Copilot Harness supports service-to-service invocation in
eligible environments, unlike the standard harness or Microsoft 365 Copilot
Chat API. This direct agent adapter is not implemented here. See the
[configuration guide](CONFIGURATION.md#microsoft-copilot-studio-direct-invocation-design)
for the proposed independent path. Microsoft Foundry extraction is
independently configurable.
An existing Microsoft 365 Copilot seat does not automatically grant Azure
API credits, permissions or approval to send raw speech.
