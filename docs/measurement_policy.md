# Measurement policy

Every quantitative claim in this repository carries one of five labels. The
labels exist because the difference between "the offline harness passed" and
"the model is accurate" is the difference between an engineering result and a
marketing one, and a reader cannot tell them apart unless the document says
which is which.

| Label | Meaning | May be quoted as a result? |
| --- | --- | --- |
| `measured` | Directly observed and reproducible from a recorded run. The command, the artifact and the run manifest all exist. | Yes, with its sample size and date. |
| `illustrative` | An example of the shape of an output. Not an observation of anything. | No. |
| `unverified` | Expected or claimed, but never tested. | No. |
| `not_measured` | No data was collected. The mechanism may exist; nobody has run it. | No. |
| `unavailable` | The system tried and could not obtain the value — e.g. the API returned no usage data, or no price is configured. | No, but the absence itself is reportable. |

## Rules this repository follows

1. **A mock pass rate is not model quality.** `--mock` exercises the validation
   layer against a deterministic fake. A 3/3 pass proves the harness works. It
   says nothing about what a real model returns.

2. **Deterministic checks are not accuracy.** Counting that a description has
   168 words is `measured`. Whether those 168 words are *true of the product* is
   a human judgement and stays `not_measured` until someone makes it.

3. **Cost is estimated, never invented.** Token usage reported by the API is
   `measured`. Cost is `measured` only when a dated price is configured in
   `config/pricing.json`; otherwise it is `unavailable`. The repository ships
   with prices set to `null` on purpose.

4. **Latency needs a sample size.** Median, min and max are reported from any
   sample. p95 is withheld below 20 observations and labelled
   `sample_too_small`. No benchmark latency is presented as a production SLA.

5. **Hallucination rate requires human confirmation.** The extractor flags
   *candidates*. A candidate becomes a finding only when a reviewer marks it
   `unsupported` under the rubric. A claim the evidence cannot settle is
   `not_verifiable` and is excluded from the denominator — not counted as a
   pass or a failure.

6. **A small study is not a representative one.** Human and pilot results are
   always reported with reviewer count, listing count and participant count,
   and are explicitly labelled indicative rather than statistically
   representative below the pre-registered threshold.

7. **Revenue and conversion stay unclaimed.** They can only be established by a
   real business experiment, which this project has not run.

8. **A deployment URL appears only after a smoke test.** Until then the
   documentation says `deployment URL: not yet provisioned`. A plausible-looking
   URL that has never been loaded is a fabrication.
