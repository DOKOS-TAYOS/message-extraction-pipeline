# Optional desktop limits and WhatsApp audio

These controls configure the existing core worker, accounting and optional
speech runtime. They do not download models, alter existing server/CLI
deployments, use a maintainer account or make test API requests. Use the
Windows source-checkout launcher in [DESKTOP.md](DESKTOP.md):

```powershell
.\.venv\Scripts\python.exe -m scripts.desktop
```

All settings are saved with current-user DPAPI and applied only when the
service is next started or restarted. Existing version-1 encrypted settings
without these fields load with no speech and disabled limits. An older
launcher may not understand the expanded snapshot; preserve a private backup
of configuration and business data before an upgrade, and follow the
[existing audio downgrade restrictions](AUDIO.md#pilot-acceptance-and-disable).

## Configure use limits

1. Select **Límites de IA** and enter daily and monthly limits for calls
   and recorded tokens. Zero disables the corresponding limit.
2. Select **Guardar** and restart the service. In the authenticated panel,
   use **Estado** to inspect usage, queue and any budget pause.

The limits apply to the connected database across inference profiles,
including local order-model calls, fallbacks and attempted remote audio
calls. Local speech recognition is not an API call. The durable UTC day and
month counters do not reset when a model, provider or limit changes, or
when the service restarts. Demo has its own data and does not call models.

When the existing call reservation cannot succeed, the worker stays queued
and retries according to the existing recovery behavior. Recorded token
limits are observed-use thresholds, not pre-reserved token or monetary
ceilings. Failed calls and provider omissions can make token totals
incomplete. Remote speech requires **both** daily and monthly call limits
to be positive. See [operations](OPERATIONS.md#optional-local-safety-limits)
and configure billing limits/quotas directly with your own external providers.
The project does not guarantee a monetary cap or provide paid services.

## Enable optional local WhatsApp speech

First configure the [WhatsApp test receiver](WHATSAPP_DESKTOP.md). Only that
one explicitly selected phone source can accept voice notes; other sources
and demo mode are unaffected. The model and Python speech runtime are externally
provisioned, not part of this desktop app or a future package by default.

From an authorized checkout on Windows, with a supported separately installed
Python available, provision a new runtime following the existing [audio
installation guide](AUDIO.md). For example:

```powershell
python -m scripts.setup_audio --engine parakeet --directory data/audio-runtime
```

This downloads the documented optional runtime and model into a new directory.
Do not overwrite an existing runtime or select an untrusted executable. Existing
Whisper and experimental Cohere installations can also be selected. Their
supported models, files and limitations are specified in the audio guide.
Do not put the runtime in a replaceable application installation directory;
avoid paths writable by other users.

1. In the launcher select **Audio de WhatsApp**.
2. Choose the supported local engine (Parakeet, Whisper or experimental
   Cohere), the absolute runtime Python and model directory printed by setup,
   language and available preprocessing. Cohere requires Spanish/raw; not every
   engine distinguishes every language setting. Keep raw as the normal starting
   point.
3. Enter the actual supported Meta Graph version and an independent authorized
   Meta media access token, with the intended phone asset and the appropriate
   `whatsapp_business_messaging` permission. This is separate from the Meta
   app secret and verification token used for the webhook.
4. Save and explicitly confirm activation with fictional messages. Restart
   connected mode. The launcher shows the active extraction provider/model
   and whether audio is local, remote or disabled. Send a synthetic test voice
   note and check the transcript and review in the local panel, as described
   in [audio acceptance](AUDIO.md#pilot-acceptance-and-disable).

The launcher validates the existing required paths and configuration before
saving, with no paid probe, runtime execution or download. A runtime may
become unavailable after saving: repair its path, disable audio or reprovision
before restarting. This is not a recognition-quality or license acceptance
test. Model weights and native libraries retain their own licenses; see
[AUDIO_MODELS.md](AUDIO_MODELS.md) and [DEPENDENCIES.md](DEPENDENCIES.md).
Audio-derived orders always require manual review.

## Optional cloud speech

Cloud speech is an independent opt-in, not an automatic fallback from a local
speech error. It may send original voice data to the selected provider **even
if the order-extraction model is local**. Speech provider terms, privacy,
retention and billing need their own review. For a test with no local ASR
weights, provision the decoder-only runtime:

```powershell
python -m scripts.setup_audio --decoder-only --directory data/audio-decoder-runtime
```

Configure both positive call limits first. Then select Gemini or Azure Speech,
enter the trusted decoder Python path, actual enabled Gemini model ID or
Azure Speech resource, independent provider key, Meta version and media token.
Raw decoding is required. Select **Guardar y activar**, read and confirm the
separate remote-speech warning, and restart. See the existing [Gemini guide](AUDIO.md#optional-gemini-api-transcription)
and [Azure Speech guide](AUDIO.md#microsoft-enterprise-speech-option)
for provider-specific prerequisites, terms and risks. No automatic cloud
fallback, sequential contrast or download is offered in this desktop UI;
advanced experiments remain available in the separately configured core.

Blank keys retain the previously saved media credential for the unchanged
Meta app/phone and the speech key for the unchanged engine and destination
(model/resource). Changing the speech destination requires the key again.
Changing Meta phone ID or app secret clears the old audio configuration so
the media token cannot follow an unrelated source. Switching to a local speech
engine removes the previous cloud speech key. All secrets remain independent
from extraction and local authentication credentials.

Disable audio and restart to stop new voice-note ingestion. Disabling WhatsApp
also disables its saved audio setting; re-enabling the same receiver does not
automatically re-enable audio. **Olvidar** removes audio credentials from
the saved configuration; the current running snapshot continues until stopped
or restarted. Pending audio may require review or reprocessing with the same
source. Do not remove the runtime or downgrade before resolving pending notes.
Old transcripts are not automatically deleted. See [privacy](PRIVACY.md).

This implementation is verified against synthetic configurations and signed
local test events; actual media download, remote speech API approval, real
speech accuracy, Windows GUI acceptance and Store distribution remain
separate gates.
