# Privacy, security and model acceptance

This implementation supplies technical safeguards, **not a legal compliance certification**. The intended deployment is Spain/EU, with ordinary business orders (not special-category data by design). The actual controller must review the processing under the GDPR, LOPDGDD and applicable AI Act provisions, and Meta/OpenAI terms, before production.

## Data flow and controls

- Meta delivers signed events. Additional sources use independent HMAC secrets; the source and external message ID jointly determine deduplication and order context. The service verifies HMAC-SHA256 over the raw body and checks the expected phone ID; deduplication uses message IDs. The original customer ID, text and timestamps are stored locally on the VPS.
- Optional WhatsApp audio retains a pending media ID in the local database, downloads the bounded recording from Meta, and transcribes locally in an isolated CPU process by default before inference. An explicitly enabled Gemini or Azure speech API receives the original decoded voice before pseudonymization, using a separate credential and fixed endpoint; no raw recording is deliberately persisted or sent to the order extraction provider. See the [API privacy requirements](AUDIO.md#optional-gemini-api-transcription). The resulting transcript is personal data subject to the same controls as typed messages. Audio-derived proposals always require review. The subprocess is not a native sandbox, and OS paging/backups and the separate Meta service remain deployment considerations. See [audio setup and limits](AUDIO.md).
- Before inference, `run_pipeline` masks plausible Spanish DNI/NIF/NIE/CIF, IBAN, email and phone patterns and explicit sender IDs in instructions and JSON string values, including task context. Recognizable sensitive numeric context values are rejected; supply identifiers as strings. Random, batch-local typed pseudonyms are reused for exact repeated values. The mapping exists only in process memory; it is never sent to a provider or written to the database. Only a trusted local processor may restore an exact known identifier or evidence. The order task restores evidence locally for validation, not product fields or identifiers in exported orders. Unknown tokens fail closed. Audit outputs and issues are separately masked before storage.
- This is best-effort pseudonymization, not anonymization or validation of legal identifiers. Check digits are intentionally not required for masking. It covers common identifier formatting and IBAN country lengths (plus a contiguous generic fallback); unusual formats, obfuscated email addresses, names, addresses, other personal data and unrecognized numeric identifiers can remain. Review the actual message vocabulary and approved provider setup; never promise absence of all personal data. The VPS stores original messages and sender IDs locally. Data keys and schema metadata must be non-sensitive structural strings; dynamic free text belongs in values.
- OpenAI Responses calls use `store=false` and strict structured outputs, with no tools or arbitrary code execution. `store=false` does not eliminate all possible abuse-monitoring retention. Regional processing and zero/modified retention depend on provider eligibility and agreements. Alternative provider adapters require separate approval and do not inherit OpenAI data controls. See [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data).
- The operator interface is authenticated, HTML is escaped, mutating forms use CSRF tokens and bounded URL-encoded parsing (multipart uploads are rejected), downloads are not cached, the app is not directly exposed in Compose, and Caddy terminates HTTPS. Logs avoid message contents and API response bodies. Excel string fields are forced to text. Strong credentials, disk encryption, patching and access control remain deployment responsibilities.
- The optional operator API can transmit original messages, customer identifiers, order snapshots and exports to authenticated external frontends. This is separate from pseudonymization for inference. A hosted frontend, including ChatGPT Sites, adds another data-processing boundary; keep it private and synthetic-only until its access, storage, retention and processing terms are approved. Keep SITE_API_ALLOW_ORDERS disabled unless explicitly needed. See [SITES.md](SITES.md).
- Raw bodies, model proposals, order snapshots, audit records, backups and exported spreadsheets have different retention needs. The included purge command handles only resolved message bodies and model output/issues. Configure retention according to the business and define a process to respond to access, rectification, erasure, portability and restriction requests, including exported copies and backups. The software does not fully automate these rights. Use a test data set with no identifiable customers.

The optional [desktop WhatsApp receiver](WHATSAPP_DESKTOP.md) isolates the
signed webhook from the local panel, but a user-supplied public HTTPS tunnel
can process the raw data and verification parameters. Meta's Business Solution
Terms impose additional AI and third-party processing restrictions. Validate
the model and tunnel arrangements, including training/reuse restrictions and
retention, before real use; receiving test events is not legal certification.

## Pre-production privacy checklist

- Identify controller, processor(s), purposes, legal basis and necessary data fields. Ordinary order handling may be contractual, but unrelated uses such as training or marketing must have their own basis.
- Check processor agreements, subprocessor lists, international transfers and safeguards, region configuration, storage and abuse-monitoring retention, hosting terms and Meta terms. Provide suitable transparency information to customers, and document processing/security risks. Assess whether a DPIA or additional AI obligations are required for the specific business; ordinary administrative extraction is not automatically high-risk.
- Restrict staff access, secure backups and exports, test restoration, establish incident response, data-subject request handling and retention schedules. Review security with the actual infrastructure and dependencies. Do not enable production just because the tests pass.

## Quality gate

Start with manual approval (`AUTO_ACCEPT=0`). Build a labeled, representative set of conversations, with real order lines, units, products, modifications, cancellations and non-orders, using authorized de-identified data. Include negations, typos, short contextual follow-ups, late or duplicated events, missing quantities, future dates, prompt-injection attempts and multiple messages. Partition by customer/conversation to avoid leakage. Run the same cases across eligible models; `scripts/evaluate.py` offers a small explicit API benchmark.

Track order detection recall, false order creation, exact full-order match (SKU, quantities, units, date), incorrectly auto-accepted cases, manual review rate, latency, tokens and cost per correct order. Review failure examples manually. Set acceptable thresholds with the business before enabling automatic acceptance; no target accuracy was verified here. No software validation can prove that a language model understood every message. Numeric quantity/unit evidence and new ISO dates are checked conservatively; written quantities, ambiguous decimal/thousands separators, and non-ISO dates are reviewed. A verbatim quote does not establish semantic correctness. If business rules require delivery dates or other mandatory fields, implement those deterministic requirements first. Keep a human review path and repeat the benchmark after model/prompt/catalog changes.

Official legal texts: [GDPR](https://eur-lex.europa.eu/eli/reg/2016/679/oj), [LOPDGDD](https://www.boe.es/buscar/act.php?id=BOE-A-2018-16673), [AI Act](https://eur-lex.europa.eu/eli/reg/2024/1689/oj). For applicability and legal advice, consult a qualified professional.

Optional Azure Speech and local/cloud contrast require the same explicit
cloud opt-in and customer authorization as Gemini: raw spoken content
is not pseudonymized before remote recognition. Alternative transcripts
are personal data, kept separate from extraction requests, available
in the authenticated review panel and explicitly order-enabled operator API,
and purged with resolved text. Azure
OpenAI/Foundry extraction uses the existing pseudonymization boundary;
it is not equivalent to Microsoft 365 Copilot data protections.
