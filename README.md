# Twitter Automation

**An open-source, modular AI-powered educational content production platform.**

[Read in Polish](README.pl.md)

Twitter Automation is building open infrastructure for turning a single idea into educational material that people can verify, revise, and reuse. The target workflow covers research, scripting, graphics, narration, subtitles, editing, quality assurance, and archiving. A person reviews the material and makes the final publication decision. The name reflects the project's original focus on Twitter. The architecture is designed for materials that can be used across platforms.

The MVP includes seven separately runnable engines for research, scripting, graphics, audio, subtitles, video assembly, and quality assurance. The local Production Pipeline runs them in sequence, records operator approvals for research claims and the script, and performs full technical QA before presenting the material for owner review. You can try the bilingual NAS vs. SAN demonstration with synthetic inputs.

Recording the owner's final decision and handing approved material to later stages are planned. A standalone LLM provider abstraction runs synthetic demonstrations offline. Live inference, OpenBot, and AI agents are future work. See [Implementation status](#implementation-status), [Run locally](#run-locally), and the [Production Pipeline guide](docs/PRODUCTION_PIPELINE.md).

## Motivation

Producing an educational video by hand takes time at every stage, from checking sources to editing and reviewing the export. Working across separate assistants, graphics editors, speech tools, and video editors adds handoffs. Across a series, those handoffs make it harder to keep terminology, visual style, and narration consistent.

AI-generated explanations can include plausible errors. A reviewer needs to see which sources support each claim, where evidence is weak, and which version was approved. When a tool exposes only the finished output, corrections can mean rerunning useful work and paying for cloud calls again. A workflow tied to one provider is harder to adapt when its prices, models, or terms change. When scripts, sources, and exports are scattered, it is also harder to reproduce a release, correct an older lesson, or recover the file that was reviewed.

## Who it is for

| Audience | Example |
| --- | --- |
| Teachers and lecturers | Produce a short explanation before a lesson and revise it when the syllabus changes. |
| Pupils and university students | Build a revision explainer and show which sources support its claims. |
| Educational creators | Develop a bilingual series with shared terminology, visual templates, and review criteria. |
| IT specialists | Turn a comparison of storage or networking concepts into a team onboarding guide. |
| Engineers | Explain how a system works using a diagram and a narrated sequence that can be checked against technical references. |
| Organizations | Maintain internal training editions with review records and controlled access. |
| Local AI, automation, and open-source enthusiasts | Run individual stages locally, inspect their contracts, and experiment with adapters. |

## Value proposition

- **Modular architecture.** Each engine has a defined job, input and output contracts, and validation criteria. The current graphics and audio engines produce indexes that can feed the video manifest. Their outputs can be inspected before assembly.
- **Reproducibility.** Versioned manifests and structured inputs record what went into a run. Keeping the input assets and relevant tool and model versions makes a controlled rerun possible. Results can vary with a model, provider, or tool version.
- **Educational accuracy.** The Research Engine ties supplied claims to source snapshots, exact quotes, and reviewer decisions. Integrity and quote checks confirm the recorded evidence matches the local material. A reviewer still judges source quality, interpretation, and whether the evidence supports the claim.
- **Selective regeneration.** The pipeline tracks stage dependencies, reuses current results, and marks downstream results and review readiness stale when their inputs change. Scene-level rerun planning is future work.
- **Local and hybrid AI.** Local processing already covers research on supplied text, graphics, Piper speech synthesis, and video assembly. The target design adds local language models through inference APIs and optional cloud models for explicitly approved uses.
- **Provider independence.** Production stages exchange manifests and artifacts. Adapters keep provider-specific calls at the boundary, as the audio engine does for Piper and ElevenLabs. The language-model interface has a test adapter, and hybrid model routing is planned.
- **Cost control.** Local runs can avoid per-request cloud charges. The ElevenLabs adapter can count planned requests and estimate credits offline. Live synthesis requires explicit authorization and a CLI opt-in. The estimate is a preflight check, and provider-side key limits remain important. The MVP has no platform-wide budget manager or guaranteed per-request spending cap.
- **Human review.** Reviewers decide which research claims to approve, assess the finished material for accuracy and suitability, and authorize any publication. Technical checks give them evidence for those decisions.
- **Open source.** Apache-2.0 project code can be inspected, audited, modified, and self-hosted under the license terms. Models, voices, fonts, and external services have their own terms.

## Comparison with conventional workflows

The table describes typical ways of working. Capabilities depend on the product, configuration, and integrations. The target column describes the design. Twitter Automation is an integration and orchestration layer for production engines and can use language models and video tools as components.

| Capability | Manual use of ChatGPT, Claude, or other assistants | Dedicated video generators | Traditional automation scripts | Twitter Automation target |
| --- | --- | --- | --- | --- |
| Reproducibility | Save prompts, settings, and outputs | Projects, presets, or job history vary | Pin inputs and tools in the script | Versioned stage manifests and run records |
| Source control | Gather and review citations in the working process | Attach references or verify scripts externally as needed | Record source metadata explicitly | Link claims to source evidence and decisions |
| Modularity | Chain prompts, tools, or integrations | Use available authoring and rendering features | Define jobs and interfaces in code | Separate engines with validated contracts |
| Component regeneration | Rerun a prompt or edit a section | Revise supported scenes or tracks | Rerun jobs the script exposes | Rerun affected stages and reuse valid artifacts |
| Series consistency | Reuse briefs, examples, and style instructions | Reuse project templates and presets where available | Share presets and input schemas | Share terminology, themes, and review criteria |
| Local infrastructure | Depends on the assistant and deployment | Depends on the product and deployment | Use locally installed tools and resources | Local inference, speech synthesis, storage, and rendering with optional cloud adapters |
| Cost control | Use account budgets and choose when to submit requests | Track plan credits or render costs | Add estimates and limits where needed | Estimate remote use and require approval for paid calls |
| Provider independence | Port prompts and adapt integrations | Depends on export formats and integration points | Swap components behind script interfaces | Keep production contracts separate from provider adapters |
| Archiving | Export conversations and collect assets | Export available project files and final media | Add retention and backup jobs | Archive approved assets, manifests, sources, and review records |
| Quality assurance | Review outputs with checklists and references | Use previews, export checks, and editorial review | Add assertions and acceptance checks | Combine technical validation with human research and final approval |
| Source code availability | Varies across assistants, clients, and integrations | Varies across products | Depends on ownership and licensing | Public project code under Apache-2.0 |

## System architecture

Solid nodes show the implemented local pipeline and review gates. Dashed nodes show planned steps. The pipeline runs stages in sequence, and each engine can also run independently. The CI node applies to repository changes and sits outside the content flow.

```mermaid
flowchart TD
    Inputs["Prepared inputs"] --> Pipeline["Local Production Pipeline (MVP)"]
    Pipeline --> Research["Research Engine (MVP)"]
    Research --> ResearchReview["Human research approval (MVP)"]
    ResearchReview --> Script["Script Production Engine (MVP)"]
    Script --> ScriptReview["Human script approval (MVP)"]
    ScriptReview --> Graphics["Graphic Production Engine (MVP)"]
    ScriptReview --> Audio["Audio Production Engine (MVP)"]
    Graphics --> Assembly["Assembly manifest"]
    Audio --> Assembly
    Assembly --> Subtitles["Subtitle Engine (MVP)"]
    Assembly --> Media["Media Production Engine (MVP)"]
    Subtitles -->|Stage order| Media
    Media --> QA["Quality Assurance Engine (MVP)"]
    QA --> Review["Owner review (MVP)"]
    Review -.-> Final["Record final owner decision (planned)"]
    Final -.-> Handoff["Production handoff (planned)"]
    Handoff -.-> Archive["Archive (planned)"]
    CI["GitHub Actions CI (under development, PR #1)"]
    classDef mvp stroke-width:2px
    classDef planned stroke-dasharray:5 4
    classDef inProgress stroke-width:3px,stroke-dasharray:2 2
    class Pipeline,Research,ResearchReview,Script,ScriptReview,Graphics,Audio,Assembly,Subtitles,Media,QA,Review mvp
    class Final,Handoff,Archive planned
    class CI inProgress
```

The shared QA stage validates the production package before the pipeline presents the MP4 and separate subtitle files for manual review. Recording the owner's final decision and controlling downstream handoffs are planned. [Architecture and data flow](docs/ARCHITECTURE.md)

## Implementation status

| Capability | Status | Scope |
| --- | --- | --- |
| Research Engine and human research approval | Implemented MVP | Offline manifest and local text sources, claim/evidence records, Research Package v2 integrity validation, and local decisions for individual claims. [Research Engine](docs/RESEARCH_ENGINE.md) |
| Graphic Production Engine | Implemented MVP | Manifest-driven technical diagrams and comparison boards, 1920 × 1080 PNG output, and a video index. [Graphics](docs/GRAPHIC_PRODUCTION_ENGINE.md) |
| Audio Production Engine | Implemented MVP | Scene narration with local Piper or an optional ElevenLabs adapter, language-specific voices and pronunciation rules, WAV validation, and a video index. [Audio](docs/AUDIO_PRODUCTION_ENGINE.md) |
| Media Production Engine and review handoff | Implemented MVP | Manifest-driven assembly from PNG and WAV, technical MP4 checks, a report, and a pending manual review record. [Media](docs/MEDIA_PRODUCTION_ENGINE.md) |
| GitHub Actions CI and security checks | Under development | Implementation and hardening are complete on the PR branch. Independent code review took place in a separate Codex session outside GitHub's pull request review system. Integration into `main` is pending. [PR #1](https://github.com/matstanprojekty/Twitter_Automation_Public/pull/1) |
| Script Production Engine | Implemented MVP | Validate manually authored scenes against approved research and save an offline package pending review. [Script Engine](docs/SCRIPT_PRODUCTION_ENGINE.md) |
| Subtitle Engine | Implemented MVP | Generate offline SRT and WebVTT from scene text and local WAV, using estimated or operator-provided timing. Each package waits for manual review. [Subtitle Engine](docs/SUBTITLE_ENGINE.md) |
| OpenBot orchestration and model integration | Planned | Coordinate stages and approvals, connect local inference and cloud APIs, and add retrieval-augmented generation (RAG). |
| LLM Provider Abstraction | Offline MVP | Validates versioned contracts and dispatches explicitly selected synthetic test requests. [Contracts and demo](docs/LLM_PROVIDER_ABSTRACTION.md) |
| AI Proposal Integration | Offline MVP | Validates simulated Research and Script proposals in Polish and English and saves standalone drafts for manual review. [Contracts and NAS vs. SAN demo](docs/AI_PROPOSAL_INTEGRATION.md) |
| AI Proposal Review & Import | Offline MVP | Records human edits and decisions for individual revisions, checks dependencies, and prepares demonstration-only import packages with AI provenance. [Operator workflow and PL/EN demo](docs/AI_PROPOSAL_REVIEW_IMPORT.md) |
| AI Provenance & Engine Handoff | Offline MVP | Imports a current reviewed revision into Research or Script with simulated AI authorship and a human edit record. Research Approval, Script Approval and the owner's final decision remain separate. [Contracts and NAS vs. SAN demo](docs/AI_PROVENANCE_ENGINE_HANDOFF.md) |
| Quality Assurance Engine | Implemented MVP | Check local production packages and rendered media, track integrity and stale evidence, and save findings for manual review. [Quality Assurance Engine](docs/QUALITY_ASSURANCE_ENGINE.md) |
| Production Pipeline | Implemented MVP | Run the seven local engines with operator gates, restartable state and full technical QA. [Production Pipeline](docs/PRODUCTION_PIPELINE.md) |
| Archive and end-to-end validation | Planned | Archive approved packages in controlled local storage and verify the full bilingual workflow from a single idea. [Roadmap](docs/ROADMAP.md) |

At PR #1 head `ca45cd9`, the latest Actions run for that commit passed four of five jobs. All four Linux and Windows test jobs across Python 3.13 and 3.14 passed. The security job failed because of a known Pillow vulnerability. PR #1 remains open. Merging it requires fixing the Pillow vulnerability, rerunning the dependency audit, and passing the required CI checks. The workflow is pending merge and is outside the `main` baseline described here. [Actions run](https://github.com/matstanprojekty/Twitter_Automation_Public/actions/runs/51437957707) · [Pillow advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)

## Example use cases

### NAS vs. SAN in Polish and English

1. **Research.** Start with a brief such as “Explain file access via NAS and block access via SAN to first-year networking students.” Provide local source texts, candidate claims, and supporting excerpts. Run the Research Engine, review the evidence, and record which claims are approved.
2. **Scripts.** Bind the Polish and English drafts to the same approved demonstration research. The six scenes share IDs across languages. Review narration and visual instructions manually. [Script demo](docs/SCRIPT_PRODUCTION_ENGINE.md#demonstracja-nas-vs-san)
3. **Graphics and narration.** Render the Polish and English graphic manifests, then run each audio manifest with its matching narration and voice. Check how terms such as NAS, SAN, and iSCSI sound in each language. The repository has bilingual graphics and audio examples. The documented English Piper demo was accepted after manual review, while Polish pronunciation of English technical terms needs further work. [Pronunciation audit](docs/AUDIO_PRONUNCIATION_AUDIT.md)
4. **Subtitles.** Run the bilingual subtitle demo with synthetic silent WAV files or prepare a local review package using scene narration and matching WAV files. [Subtitle demo](docs/SUBTITLE_ENGINE.md#demonstracja-nas-vs-san)
5. **Assembly, QA, and review.** Use language-matched graphic and audio indexes to assemble each MP4. The pipeline runs shared QA over the MP4, separate subtitles, and the preceding packages before owner review. Review the explanations, pronunciation, subtitle timing, visual legibility, and pacing in both versions. Renderer integration for subtitles and archiving are planned. After final approval, the owner can publish manually.

The examples can run as individual stages or as a local pipeline with prepared inputs. A single-idea run through the planned archive in both languages remains a future end-to-end test.

### Other examples

- **CCNA training series.** Use a shared glossary and visual theme across lessons on VLANs, routing, and subnetting. Maintain a source and review record for each lesson.
- **IT infographics.** Turn a documented technical comparison into a standalone diagram. A corrected board can be rendered again and reused with existing audio.
- **Organizational training.** Prepare onboarding modules with controlled input sources, named reviewers, and versioned editions for later revision.
- **Short educational social videos.** Reuse approved claims and visual assets in a short cut, with channel-specific layout and future subtitle variants reviewed before release.

Shared manifests, themes, and stable scene identifiers help a series stay consistent as it grows. When a diagram changes, the pipeline marks affected stages stale and can reuse current narration on an explicit retry.

## Infrastructure, security, and quality

- **Inference and orchestration.** The local pipeline coordinates engines and approval checkpoints today. Future integration with OpenBot, AI agents, and inference APIs can add local and approved cloud models, with routing based on data sensitivity, quality, and budget.
- **Speech and media.** Piper handles local speech synthesis. The optional ElevenLabs REST adapter uses an offline estimate and explicit opt-in before a live request. FFmpeg and FFprobe handle media conversion, assembly, and technical inspection.
- **Storage.** The current workspace is local and requires trusted processes with write access. The planned archive could use local storage or a NAS with access control, backups, retention, and recovery procedures.
- **Quality and security checks.** Local automated tests use synthetic assets and HTTP mocks. Independent code review complements them. PR #1 proposes GitHub Actions tests plus secret scanning, dependency auditing, and workflow validation. For educational content, reviewers assess sources and final materials in addition to the engines' technical checks.
- **Operating boundaries.** Treat inputs and generated materials as untrusted until validated. Keep secrets out of Git and review what data would leave the machine before using an external service. Obtain explicit owner approval for paid operations and review the final material before use or manual publication. [Security policy](docs/SECURITY.md)

## Run locally

### Requirements and installation

- Python 3.13 or 3.14. The research, script, and video engines use the standard library.
- Pillow 13.0.0, currently pinned in `requirements.txt`, for graphics and its tests. See the [CI status](#implementation-status) for the open advisory.
- Git.
- FFmpeg and FFprobe on `PATH`, with `libx264` and `aac` encoders. The prototype was tested with FFmpeg and FFprobe 9.1.

From the repository root, create and activate a local environment. These commands use Windows PowerShell. Create the local input directory before copying manifests.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
New-Item -ItemType Directory -Force workspace/input | Out-Null
```

### Research Engine

Run the NAS vs. SAN demo on local test data. For your own run, place the manifest and sources under `workspace/input/` and pass the manifest path relative to that directory.

```powershell
python -m src.research.demo
python -m src.research.engine my-research.json
python -m unittest discover -s tests -p test_research_engine.py -v
```

The engine validates SHA-256 source checksums and checks quotes against their stated ranges. A v1 manifest produces a Research Package v2 and the command prints the local index path. The reader validates package completeness and integrity. Every claim starts without an approval decision. Use the quotes, supplied verdict, and review queue to make a decision, then record it using `python -m src.research.approval`. [Package contract and approval command](docs/RESEARCH_ENGINE.md#research-approval-v1)

### Script Production Engine

Save a Script Manifest v1 under `workspace/input/` with the research run ID, the Research Package digest, and manually authored scenes.

```powershell
python -m src.script.engine produce my-script.json
python -m src.script.engine validate SCRIPT_RUN_ID
```

The index is saved under `workspace/output/script/`. Validation rechecks the research package and the decisions used by the script. The script package awaits manual review. In the pipeline, the operator records the decision with `decide-script`. [Contract and bilingual demo](docs/SCRIPT_PRODUCTION_ENGINE.md)

### Media Production Engine

Generate three PNG boards, three synthetic WAV clips, and a test manifest. Use the same manifest for subsequent renders. Each run has its own ID and output paths.

```powershell
python tests/generate_media_fixtures.py
python -m src.video.engine media-engine-demo/manifest.json
python -m unittest discover -s tests -p test_media_engine.py -v
```

The fixture generator creates `workspace/input/media-engine-demo/`. The engine prints the path to the technically validated MP4. The report is written next to the MP4 in `workspace/output/<run_id>/`, and the manual review record is in `workspace/review/<run_id>/`. On error, the engine exits with code 1 and writes diagnostics to `workspace/processing/<run_id>/` if the run directory is writable.

For your own media, put your assets and manifest in `workspace/input/` and pass the manifest path relative to that directory. Use `--workspace` to select another workspace. The prototype runs locally without a `.env` file. [Media manifest and report](docs/MEDIA_PRODUCTION_ENGINE.md)

### Graphic Production Engine

Generate NAS and SAN diagrams and a comparison board.

```powershell
python -m src.graphics.engine templates/infographics/nas-san.json
```

The command prints the path to `video-images.json` in `workspace/input/graphics/<run_id>/`. The 1920 × 1080 PNG boards are in the same directory. Use the index's `image` field in a scene of the video manifest. [Graphic manifest and examples](docs/GRAPHIC_PRODUCTION_ENGINE.md)

### Audio Production Engine

Set up an approved Piper environment and a local voice model before synthesizing the three Polish NAS vs. SAN narration tracks.

```powershell
Copy-Item templates/audio/nas-san.json workspace/input/nas-san-audio.json
python -m src.audio.engine nas-san-audio.json --piper-python ./workspace/processing/piper-venv/Scripts/python.exe
```

The command prints the path to `video-audio.json` in `workspace/input/audio/<run_id>/`. The index references 16-bit PCM, 48 kHz mono WAV tracks validated by FFmpeg and FFprobe. Manifests can choose voices for `pl-PL`, `en-US`, and `en-GB` and include an optional pronunciation dictionary. [Piper setup, licenses, and demo assembly](docs/AUDIO_PRODUCTION_ENGINE.md) · [Pronunciation and the English demo](docs/AUDIO_PRONUNCIATION_AUDIT.md)

#### Optional ElevenLabs integration

Set `tts.provider` to `piper` or `elevenlabs`. Use `--dry-run` to count requests and estimate the budget without a key or network calls. Live synthesis requires approval of cost and scope, access to the selected voice, and the `--allow-elevenlabs` flag. Set a credit limit on a dedicated key with the provider.

```powershell
New-Item -ItemType Directory -Force workspace/input | Out-Null
Copy-Item templates/audio/nas-san-elevenlabs.json workspace/input/nas-san-elevenlabs.json
python -m src.audio.engine nas-san-elevenlabs.json --dry-run
```

[Key configuration, limits, usage rights, and the PL/EN comparison](docs/ELEVENLABS_INTEGRATION.md)

### Quality Assurance Engine

```powershell
python -m src.qa.demo --workspace workspace/processing/qa-demo both
python -m src.qa.engine --workspace workspace --manifest qa.json
python -m src.qa.engine --workspace workspace --validate RUN_ID
```

Use the first command for the offline PL/EN demonstration. For an existing
project, save a QA manifest under `workspace/input/` with the scope and
references to the selected runs. Technical results retain manual review
and block production handoff. [Manifest, package and exit codes](docs/QUALITY_ASSURANCE_ENGINE.md)

### Production Pipeline

The local pipeline runs all seven engines in order from prepared inputs. It
pauses for claim and script decisions, checks recorded dependencies on resume,
and presents a package for owner review after full technical QA.

```powershell
python -m src.pipeline.engine --workspace workspace create production.json
python -m src.pipeline.engine --workspace workspace run RUN_ID
python -m src.pipeline.demo --workspace workspace/processing/pipeline-demo both --simulate-operator
```

The automated NAS vs. SAN demonstration uses synthetic WAVs and simulated
decisions. The pipeline report shows the freshly verified QA status and
completeness flags. When verification is unavailable, the report returns
`qa: null` and the QA stage code explains the block.
[Pipeline contracts and operator commands](docs/PRODUCTION_PIPELINE.md)

### LLM provider demo

```powershell
python -B -m src.llm.demo
```

The standalone PL/EN NAS vs. SAN demo runs offline with the Python standard
library and prints simulated research and script proposals.
[Execution policy and scenarios](docs/LLM_PROVIDER_ABSTRACTION.md)

### Configuration

The local demos run without `.env`. The [example configuration](.env.example) lists variable names with empty values. For approved ElevenLabs synthesis, pass `ELEVENLABS_API_KEY` in the process environment. Keep environment details and working assets in line with the [security policy](docs/SECURITY.md).

### Testing

```powershell
python -m unittest discover -s tests -v
```

The suite uses local FFmpeg/FFprobe and mocked HTTP responses. The real symlink test can be skipped on Windows if permissions are insufficient. Four local Piper synthesis tests are run separately with an existing Piper installation and voice models. [Piper tests](docs/AUDIO_PRODUCTION_ENGINE.md#testy-i-zakres-zmian)

### Repository layout

- `src/` contains the seven production engines, the local pipeline, and the standalone LLM provider abstraction.
- `agents/`, `config/`, `workflows/`, and `prompts/` reserve space for roles, configuration, future workflow definitions, and agent instructions.
- `templates/` contains versioned example manifests and assets. `tests/` contains automated tests and the local fixture generator.
- `docs/` contains architecture, engine contracts, the roadmap, and security guidance.
- `workspace/` is for local inputs, intermediate files, results, and review packages. Save generated assets only in the appropriate workspace subdirectories. Git ignores workspace contents except for `.gitkeep` files.

## License

Copyright 2026 Mateusz Stańczyk.

Project code that the owner has the rights to license is available under the [Apache License 2.0](LICENSE) (`Apache-2.0`). Versioned demo assets are shared with the owner's permission. Dependencies, models, fonts, and services are subject to their own terms. [Third-party licenses and asset provenance](docs/THIRD_PARTY_LICENSES.md)
