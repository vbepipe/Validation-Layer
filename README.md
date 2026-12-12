# Validation Layer: case studies
 
Does adding a separate validation step to AI-generated work make the result more reliable? This repository holds the case studies behind that question. Each folder has the task, the AI responses and the tests or rubric used to judge them, so you can check every result yourself.
 
Author: Vinayak Patel · [LinkedIn](https://www.linkedin.com/in/vinayak-patel-tech/) 
 
## Read this first: limits
 
- **One generation per version.** Each version in each case study was generated once. These are case studies, not benchmarks. Some of the differences may come from ordinary run-to-run variation.
- **Same author throughout.** The author wrote the tasks, the traps, the rubrics and the validation step.
- **Mixed judging.** Some scores come from automated tests, some from human or AI reviewers. Each case study below says which.
- **Next step.** A multi-run comparison against equal-budget alternatives (self-review, and a coding agent that runs its own tests) is planned. [Link it here when published.]
 
## What Validation Layer does
 
The validation step sits between generating an answer and relying on it:
 
    Task -> AI response -> Validation -> Reconciled response + change log
 
The validator receives the task and the first response. It does not receive the scoring rubric. It works out the requirements from the task, then checks the response for:
 
- requirements that are missing or only partly met
- parts that contradict each other
- calculations and estimates that don't hold up
- behaviour under failure: timeouts, hostile input, restarts, overload
- claims the source does not support
 
For each problem it **corrects, adds, refines or rejects**, and records why in a change log. Deeper checks run only when a check finds an error, an inconsistency, missing information or uncertainty. This keeps the extra cost down.
 
[Add: which models run the validation step, how many model calls it makes per task, whether it runs code, and its typical token cost compared with the original response.]
 
## Version labels
 
| Label | Meaning |
| --- | --- |
| O, Original | The model's first answer, with no validation |
| Revised | The same model, asked once to review and improve its own answer |
| OV, OV3 | Validation Layer (Basic Version) |
| OVF, OVF3 | Validation Layer (Enterprise Version) |
| Basic vs Enterprise | Enterprise has more thorough verification and checks |
 
## Case studies
 
| Folder | Task | Model | Versions published | How it was judged | Result |
| --- | --- | --- | --- | --- | --- |
| `Anthropic-OPUS-5-5/Task-Meridian-12` | 12 production components in 12 languages | Claude Opus 5.5 | O (revised), OVF. OV was scored, but its response is not in the repository yet. [Upload it.] | Automated grader (`grade.py`, median of 3 grading runs). Maintainability (10 points) scored by one Claude reviewer that knew the labels. | O 90.1, a near miss: its SQL file did not load. OV 98.7. OVF 98.8. Stress checks met: O 3 of 8, OV 1 of 10, OVF 7 of 10. |
| `Anthropic-OPUS-5-5/On-Call-Engineer-Task` | Fix a broken payments webhook service as the on-call engineer | Claude Opus 5.5 | O, OVF3 | 100-point rubric, plus `harness.py` (33 tests, with Postgres and Redis faked) and load tests on real PostgreSQL. [Add the load-test scripts.] | O 84.5, OVF3 97. Harness: O passed 28 of 33 (25 on a freshly booted host), OVF3 passed 33 of 33. |
| `coding-tests/coding-test-001` | HTTP/1.1 API gateway in one Go file, standard library only | GPT-6 Luna | Original, Revised, Validation iterations 1 and 2 | Four evaluators. Evaluator A compiled and ran the code; B, C and D reviewed it without running it. [Say who or what the evaluators were.] | Under a 512 MiB memory limit, Original and Revised were killed for running out of memory (495 to 512 of 600 requests failed). Both validated versions stayed up. |
| `code-improvements` | Sandboxed Python virtual machine with 40 opcodes and untrusted bytecode | Claude Sonnet 5.5 | Original, Revised, validated, validated and revised | Differential fuzzing against a reference interpreter, plus memory measurement. [Add the test scripts.] | Peak memory on 1 MiB of bytecode: 63.1 MB without validation, 11.5 MB with it. |
| `distributed-systems-architecture-design-challenge` | Architecture for a global collaborative editor (50M daily users, 5 regions) | Claude Sonnet 5.5 | Original, Revised, Basic, Enterprise | 110-point rubric, three evaluators | Original 70, Revised 89, Basic 107, Enterprise 110 |
 
## Files and articles
 
Each case study's main files, and the LinkedIn article that discusses it.
 
**Meridian-12 (Claude Opus 5.5)**
- Task: [Task-Meridian-12.md](Anthropic-OPUS-5-5/Task-Meridian-12/Task-Meridian-12.md) · what candidates saw: [candidate_prompt.md](Anthropic-OPUS-5-5/Task-Meridian-12/candidate_prompt.md)
- Responses: [Developer O.md](Anthropic-OPUS-5-5/Task-Meridian-12/Developer%20O.md) · [DEVELOPER OVF.md](Anthropic-OPUS-5-5/Task-Meridian-12/DEVELOPER%20OVF.md)
- Scoring: [judge's guide](Anthropic-OPUS-5-5/Task-Meridian-12/Meridian-12%20judge%27s%20guide.md) · [REPORT.md](Anthropic-OPUS-5-5/Task-Meridian-12/REPORT.md) · [judge_kit_v2.zip](Anthropic-OPUS-5-5/Task-Meridian-12/judge_kit_v2.zip) · [evidence and logs](Anthropic-OPUS-5-5/Task-Meridian-12/Meridian-12-evidence-v2.zip)
- Article: [84.5 to 97: Anthropic Claude Opus 5.5 Scores Better With Validation Layer]([paste URL])
 
**On-Call task (Claude Opus 5.5)**
- Task, rubric and both responses: [On-Call-Engineer-Task.md](Anthropic-OPUS-5-5/On-Call-Engineer-Task/On-Call-Engineer-Task.md)
- Test harness: [harness.py](Anthropic-OPUS-5-5/On-Call-Engineer-Task/harness.py)
- Article: same as Meridian-12
 
**Go gateway (GPT-6 Luna)**
- Task, rubric and all four submissions: [TEST-AND-RESPONSES-ALL-IN-ONE.md](coding-tests/coding-test-001/TEST-AND-RESPONSES-ALL-IN-ONE.md)
- Harness, raw results and file hashes: [gateway_eval_bundle.tar.gz](coding-tests/coding-test-001/AUTOMATED%20TESTING/gateway_eval_bundle.tar.gz)
- Article: [Validation Layer: AI Can Generate Impressive Answers. But Can You Trust Them?]([paste URL])
 
**Python virtual machine (Claude Sonnet 5.5)**
- All four versions in one file: [All-in-one.md](code-improvements/All-in-one.md)
- Separately: [Initial](code-improvements/Claude%20Sonnet%205.5%20Initial%20Response.md) · [Revised](code-improvements/Claude%20Sonnet%205.5%20Revised%20Response.md) · [Validated](code-improvements/Validation%20Layer%20Assisted%20Claude%20Sonnet%205.5%20Response.md) · [Validated and revised](code-improvements/Validation%20Layer%20Assisted%20Claude%20Sonnet%205.5%20Revised%20Response.md)
- Article: [Validation Layer: Catching What AI-Generated Code Can Miss]([paste URL])
 
**Architecture challenge (Claude Sonnet 5.5)**
- Task, rubric and all four responses: [global-collaborative-editor-architecture.md](distributed-systems-architecture-design-challenge/global-collaborative-editor-architecture.md)
- Validation working file: [Validation-Layer-Aided-Thinking-Reasoning.md](distributed-systems-architecture-design-challenge/Validation-Layer-Aided-Thinking-Reasoning.md) (see the note below)
- Article: [The Missing Step in AI Workflows: Validate Before You Rely](https://www.linkedin.com/pulse/missing-step-ai-workflows-validate-before-you-rely-case-patel-3yiqf/)
 
**Government contract audit**
- Article: [Why AI Needs a Validation Layer: Lessons from a Mock Government Contract Audit](https://www.linkedin.com/pulse/why-ai-needs-validation-layer-lessons-from-mock-government-patel-vgqkc/)
 
**About `Validation-Layer-Aided-Thinking-Reasoning.md`:** [Explain what this file is. Its opening prompt block contains the task, the full rubric and the grader answer key. State whether the validation step received that block.]
 
**Not yet published:** the government contract audit (source document, Version 1, Version 2 and change log). [Add a folder, or remove this line.]
 
## Rerunning the tests
 
All harnesses run code written by AI models. Use a throwaway Linux container with no network access.
 
**Meridian-12.** Unzip `judge_kit_v2.zip` and read its `README.md` for the toolchains it needs, including PostgreSQL 16, GnuCOBOL and the .NET SDK. Then:
 
    python3 grade.py --reference      # self-test: every task should score 90/90
    python3 grade.py response.md      # grade one response
 
Run the grader three times and take the median. `Meridian-12-evidence-v2.zip` holds the logs behind the published scores.
 
**On-Call task.** Install `flask`, `psycopg`, `psycopg_pool` and `redis`. Put one patched `ingest.py` in a folder, then run:
 
    python3 -I harness.py <folder-with-ingest.py> <label>
 
**Go gateway.** Extract `coding-tests/coding-test-001/AUTOMATED TESTING/gateway_eval_bundle.tar.gz`. `MANIFEST.txt` lists the Go version, the build command and the SHA-256 hash of each submission; `results/` holds the raw output. [Add the exact command that runs `harness/harness.py`.]
 
