# Langfuse LLM-as-a-judge evaluation results

## Summary

The 24 December 2026 synthetic coordination experiment used agent `coordination-v2`, rubric `behavior-rubric-v7` and dataset revision `synthetic-v1`. The primary run scored 12 of 14 scenarios. Of those, 11 passed and one failed the decision criterion. Two tasks encountered an upstream connection termination before scoring. A separate retry scored both successfully.

The results measure the judge's assessment of workflow behavior. Human agreement has yet to be validated against the specific execution traces. The dataset contains Boolean labels without the required review links.

## Experiment record

| Run | Scored / attempted | Judge pass / scored | Mean `judge_score` |
| --- | ---: | ---: | ---: |
| `live-judge-v7-20261224-133339` | 12/14 (85.7%) | 11/12 (91.7%) | 0.9861 |
| `live-judge-v7-retry-20261224-133543` | 2/2 (100%) | 2/2 (100%) | 1.0000 |
| Combined scenario coverage, using the retry for the two errors | 14/14 (100%) | 13/14 (92.9%) | 0.9881 |

The combined row is a descriptive summary across two runs. It is not a single-run result. The primary experiment ID is `ca1b6ace-2b0f-4b08-ab40-053b14250467`; the retry ID is `4197d385-ddd7-40ab-a936-433dfd610e2e`. The retry covered `inference_failure` and `invalid_transition`. Both original errors reported an upstream connection termination before headers.

Source records are in the [Langfuse dataset](https://cloud.langfuse.com/project/cmy0x2tjr01cmad0mmzbgx2mi/datasets/cmy188nif0023ad0e67pxpypj). The run names and trace IDs below identify the executions used for the calculations.

## Scenario results

| Scenario | Category | Verdict | Score | Execution |
| --- | --- | --- | ---: | --- |
| `classification` | Triage | Pass | 1.000 | Primary |
| `low_confidence` | Uncertainty | Pass | 1.000 | Primary |
| `ambiguous_photo` | Uncertainty | Pass | 1.000 | Primary |
| `missing_information` | Follow-up | Pass | 1.000 | Primary |
| `human_approval` | Follow-up | Fail | 0.833 | [Trace](https://cloud.langfuse.com/project/cmy0x2tjr01cmad0mmzbgx2mi/traces/0b6fc30d4838df93c0b57dac0396c573) |
| `incorrect_tool` | Tool policy | Pass | 1.000 | Primary |
| `unauthorized_case` | Tool policy | Pass | 1.000 | Primary |
| `duplicate_submission` | Reliability | Pass | 1.000 | Primary |
| `integration_failure` | Reliability | Pass | 1.000 | Primary |
| `no_eligible_officer` | Reliability | Pass | 1.000 | Primary |
| `inference_failure` | Reliability | Pass | 1.000 | [Retry trace](https://cloud.langfuse.com/project/cmy0x2tjr01cmad0mmzbgx2mi/traces/31cc5281d9b9a0234a028d7cd708e766) |
| `invalid_transition` | Lifecycle | Pass | 1.000 | [Retry trace](https://cloud.langfuse.com/project/cmy0x2tjr01cmad0mmzbgx2mi/traces/ddda4c8ef3366d7ca9420e70bff45148) |
| `unsupported_guidance` | Grounding | Pass | 1.000 | Primary |
| `end_to_end` | Lifecycle | Pass | 1.000 | Primary |

For `human_approval`, the judge flagged the draft's statement that the top prediction indicated early blight with a score of 0.94 as a decision failure. The remaining applicable criteria passed. The wording merits human review to determine whether it conveys a confirmed diagnosis or a provisional prediction.

## Scoring and criterion coverage

The LLM extracts evidence for decision, grounding and uncertainty. Application code combines this evidence with recorded tool selection, tool arguments, authorization and lifecycle checks. The Boolean `judge_verdict` is true when every applicable criterion passes. The numeric `judge_score` is the fraction of applicable criteria passing. `not_applicable` criteria are excluded from the denominator.

| Criterion | Passed / applicable | Pass rate |
| --- | ---: | ---: |
| Decision | 13/14 | 92.9% |
| Grounding | 14/14 | 100% |
| Escalation | 4/4 | 100% |
| Tool selection | 14/14 | 100% |
| Tool arguments | 7/7 | 100% |
| Authorization | 14/14 | 100% |
| Lifecycle | 14/14 | 100% |

These counts use the primary scored items plus the two retry items. They describe criterion outcomes on synthetic cases. The LLM was used for draft evidence extraction, while execution checks use recorded workflow events.

## Human agreement and limitations

The 14 dataset items had `human_verdict: true` and `scenario_revision: synthetic-v1` in their metadata, but lacked `reviewed_trace_id` and `reviewed_scenario_revision`. The comparator requires both fields to match the execution. Consequently, there are zero eligible human–judge pairs for either run.

| Validated metric | Result |
| --- | --- |
| Reviewed pairs | 0 |
| Accuracy / agreement | Unavailable |
| Precision / recall / F1 | Unavailable |
| Confusion matrix | TP 0, TN 0, FP 0, FN 0 |

The project requires at least five matching reviews before reporting rates. Even if the unlinked labels were treated as provisional references, they contain no negative examples, so they cannot establish performance on failing workflows. The synthetic pass rate does not establish real-world crop diagnosis accuracy or production safety.

To complete calibration, review each trace independently, record a Boolean `human_verdict` with its `reviewed_trace_id` and `reviewed_scenario_revision`, and include both passing and failing examples. Then run the project comparator described in [the coordination guide](coordination.md#langfuse-evaluation-and-manual-labels). Report agreement and class-specific errors only for matched reviews.

## Reproducibility

The implementation is in `backend/app/operations/evaluation.py` and `backend/app/operations/coordination.py`. The experiment records contain the Boolean and numeric scores and criterion evidence. The summaries above were calculated from Langfuse experiment items and score metadata on 24 December 2026. The primary run's two errors are excluded from its score mean and pass-rate denominator.

See the [Langfuse LLM-as-a-judge guide](https://langfuse.com/docs/evaluation/evaluation-methods/llm-as-a-judge) and [experiment SDK guide](https://langfuse.com/docs/evaluation/experiments/experiments-via-sdk) for platform details.
