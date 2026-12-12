# Open issues for the student

Found in a mock EMSE review of this pipeline. Fix the **must** items before any data used in the thesis or a paper is collected.

## Must fix (validity)

1. **Independent second coder.** The verifier sees the classifier's label, so it is anchored and agent–agent kappa is inflated. Run two classifiers blind on each item, compare them, and keep the verifier only as an optional third step.
2. **Second model family.** Custom models are now supported (`llm_config.yaml` / Settings tab). Choose a verifier (or blind second classifier) from a different provider, check it with the Test button, and report the choice.
3. **Audit screened-out items.** High-confidence triage rejections are never seen by a human. Sample them at random for audit and report triage recall.
4. **Pre-drawn calibration sample.** Draw a stratified random calibration set *before* the agents run, including items that will be screened out. Coders must not pick which items to calibrate on.
5. **Read code at the right time.** `read_file` defaults to `HEAD`, which shows the already-fixed code. Read at the parent of the fix commit.
6. **Snapshot everything the agents read.** Tool outputs are fetched live; save them, and archive full transcripts so runs are reproducible.

## Study design (decide with your supervisor)

7. Add a comparison group of crates *without* risk signals; keyword sampling alone cannot estimate prevalence.
8. Discuss possible training-data contamination; compare results on issues filed after the models' training cutoff.
9. Require a linked fix or reproducer as ground truth, or report confirmed and unconfirmed bugs separately.
10. Add an open-coding pass to check the codebook is complete; consider allowing multiple labels per item; justify or drop `reentrancy`.

## Should fix

11. Log and report truncation of threads and tool outputs (20,000-character cap).
12. Paginate the GitHub search (currently 50 issues per repo) and also cover PRs fixing bugs without an issue.
13. Report per-category agreement, Krippendorff's alpha and bootstrap confidence intervals.
14. Add a conflict-resolution step (discussion or third coder) instead of dropping human conflicts from the export.
15. Optionally hide agent labels during adjudication until the human has given a first judgement (automation bias).
16. Report cost and runtime.
