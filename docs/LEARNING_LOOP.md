# Research-only feedback learning
The trading dashboard remains a single account. No separate trading strategies
need to be operated by the user; this work is a research component, not a
replacement execution policy.

## Expanded Kronos audit
Run in the research environment (requires previously verified Binance archive,
pinned Kronos source and weights, PyTorch and research dependencies):
```sh
python -m research_lab.kronos_feedback_audit
```
The frozen calendar windows, symbols, costs, thresholds and causal replay are
in the script. Results: `research_lab/results/kronos-feedback-audit-2026-report.json`.
This evaluates only Kronos-mini, not its larger variants or fine-tuned weights.
Every 6h, 128 completed 5m candles predict the movement from the next modeled
entry close over 15, 30 and 60 minutes. Warm-up is February/May; evaluation is
August/November. Forecast errors are compared with zero return and momentum.
A 60m ATR stop/target proxy measures both potential directions after modeled
fees, slippage and adverse funding. Four ridge variants compare fixed models
with daily expanding updates using outcomes fully mature before the UTC day
starts. Strict positive predicted net return, max 2 distinct symbols for each
cohort; no leverage or account-capital simulation. The previously used archive
and unverified pretraining overlap prevent calling this a fresh final holdout.

## Feedback data
For offline analysis of a consistent paper SQLite backup, with current modeled
cost configuration and Python project dependencies installed:
```sh
PYTHONPATH=backend:. python -m infra.paper_feedback_journal \
  --db /path/to/independent-paper-backup.sqlite3 \
  --out /path/to/private-feedback.json
```
Use neither the configured active database nor a raw copy of a running SQLite
WAL database; create a consistent SQLite backup first. Output is exclusive and
private by default. Keep exports outside the repository and off the production
worker. Legacy run IDs derive from the initial ledger timestamp; newer runs use
the explicit run ID. Export separately for each preserved paper run.

The journal retains actual simulated fills, exit reason, net P&L, fees, margin,
leverage and duration. First-seen completed bar excursions describe favorable
and adverse extremes, not exact fills. Reconstructed features are conditional
on complete, non-revised observations known at the decision timestamp. Missing
or degraded evidence is retained for auditing but ineligible for training.
For signals recorded in the last 7 days, up to 3,000 (configurable) eligible
decision bars by default, the independent 30m proxy uses current instrument
fee metadata and configured modeled costs. It does not reconstruct historical
exchange constraints or missing signals; it cannot estimate unavailable
counterfactual fills. Actual paper ledger outcomes and hypothetical labels
must never be treated as one interchangeable label family. Respect both outcome
availability and export-time quality review (`eligible_after`), especially if
replaying historic cutoffs; never use later revisions for earlier decisions.

## Next steps (not yet implemented/deployed)
1. Capture exact immutable feature snapshots, trade plan, model version and
   assumptions at entry/rejection; archive outcome feedback on the worker's
   existing cadence using an isolated backup. Preserve distinct run history.
2. Train lightweight expected-net-return and downside models offline on
   sufficient matured, quality-controlled examples. Separate real paper
   outcomes and counterfactual objective; don't learn from one win or loss
   or assign a win/loss only by TP/SL.
3. Compare frozen versus adaptive candidates on new forward windows, including
   abstention/cash, time-split validation, realistic venue execution costs,
   uncertainty and worst-case sensitivity. Keep predictions logged alongside
   the decision without granting order authority.
4. Require explicit promotion review on independent paper-forward evidence,
   an adequate sample and positive net expectancy under stress, with checks
   on loss tails, coverage and drawdown. Roll back on failure. Guardian
   remains independent; model cannot change its hard limits or reset a run.
5. Only one validated decision policy drives the paper account; display its
   version and concise feedback summary as optional internal diagnostics.
   Neither this audit nor the currently observed results qualifies a model.

## Integrated CPU-only paper learning service
The worker now captures exact immutable signal vectors and modeled cost inputs
inside the same transaction as a fresh decision (both directional votes where
applicable). The intelligence container runs a separate minute-level learning
thread; fully elapsed 30-minute paths are reviewed after an additional 30-minute
observation buffer. Missing or revised paths are explicitly ineligible. Late
revisions are rechecked at every fitting/review cutoff. Actual paper exit
feedback is recorded separately, including net INR, fees, reason, margin,
leverage, observed excursions and quality. No historical feature reconstruction
is passed off as exact live feature snapshots.

The CPU-only ridge learner uses separate proxy and actual net-return objectives,
minimum 300/60 mature distinct training examples respectively, bounded 3,000
examples per objective, and at most one example per symbol/side/hour.
Daily fits depend only on labels observed before the fit timestamp. Each fitted
model is versioned; a frozen prospective trial records predictions before
outcomes, including on candidates later rejected by the paper policy.
A failed trial rotates after 14 days; daily models remain shadow models.

Explicit approval requires a flat paused paper account, no frozen validation,
a prospective frozen trial with at least 7 calendar days of positive-score
observations, 100 selected proxy samples, 5 symbols, positive mean net and
stressed net return, positive conservative day-block lower-bound diagnostics, improvement over the comparable baseline proxy, and at
least 30 actual recorded positive-score paper exits with positive mean net.
These are provisional screening floors, not statistically conclusive proof;
proxy evidence is not portfolio-level execution. No current candidate qualifies.
An operator must review evidence then explicitly use `python -m quantai.learning
--approve MODEL_ID` and separately configure the optional paper veto. The veto
cannot introduce new trades or change size, leverage, protective exits, or
Guardian, and fails closed on missing/stale/unqualified evidence. A failed
review revokes approval. Default deployment sets the veto OFF.

Kronos-mini is not deployed as an inference model: the broader audit is negative
after costs, and the VM's memory is limited. Its full frozen audit remains in
the repository. The adaptive lightweight models do not assume a Kronos edge.

The single portfolio page reports shadow-learning status and counts; the
authenticated `/api/learning` report includes trial performance and actual exit
analysis. No new strategy tab. Prior-run snapshots, labels, predictions and
model artifacts survive explicit rollover, but approval and active model state
are not transferred. Earlier trades lacking exact snapshots stay in the
archived ledger and the separate retrospective export.

Deploy with `sh infra/deploy_learning_workspace.sh --new-run-if-stopped` only
on a paused flat public paper account. It backs up the current database and
environment, checks the existing and stopped account, builds all three services,
enables shadow learning, optionally creates a separate run if Guardian stopped
the account, and leaves entries paused. Then use
`sh infra/check_learning_workspace.sh` to check fresh worker/quote and learning
heartbeats. No automatic resume. Rollback restores the prior environment,
not an old image; all databases and build logs remain. No Docker runtime is
available in the development environment: verify actual Azure logs before use.

## Exploratory account-loss bypass
The operator may temporarily disable only the 5% account drawdown and 2%
UTC-day loss gates in a paused, flat public paper account with shadow learning.
The toggle is authenticated, audit logged, and defaults protected on every
new run. It does not reset virtual equity, increase sizing/leverage, remove
trade stops, disable feed controls or activate any model. Both candidates and
actual closures record the exploratory-mode flag; these labels may contribute
to research fitting, but cannot count as protected forward approval evidence.
Restore the gates before freezing validation or approving any model. Changing
the gate is not an investment recommendation or evidence of profitability.

## Adaptive shadow research and post-exit follow-up
The new loop adds immutable reviews for actual paper exits: wait for the next
12 completed five-minute bars (60 minutes), then an additional 30-minute
observation buffer. It records favorable/adverse excursions relative to entry,
whether the original target was later observed and whether the exit stop was
crossed further. These are descriptive observations, not causal explanations:
a later target does not establish that a stop was wrong. Missing data can
backfill for up to 24 hours; known revisions, degraded exits and invalid paths
are marked/excluded. Late revisions invalidate the relevant aggregates. Older
recorded actual outcomes can be reviewed from preserved archives; missing exact
entry plans are not reconstructed.

On matched, revision-free 65-minute post-entry paths with exact captured entry
plans, compare fixed 30m, fixed 60m, 25% tighter initial stop, and one-bar-delayed
30m entry with percentage distances preserved. These predeclared alternatives
are price-path research per unit notional, with entry/exit fees, modeled exit
slippage (including a stressed-exit variant), adverse funding and conservative
stop-first ordering. They do not replay trailing stops, liquidation, available
margin or portfolio execution. No automatic widening of stops or sizing change.
The alternative labels are diagnostics only, not training targets.

In addition to the daily reference models, a minute-level worker checks
adaptive fit eligibility every five minutes. Adaptive proxy/actual models use
the same 300/60 distinct eligible floors, with recency weighting (three-day
half-life, 0.20 weight floor based on observation time), effective sample
floor 65% of the minimum, and at least 20/5 newly available eligible examples
and one hour since last successful fit. All thresholds are provisional
engineering choices, not optimized parameters. First fit occurs as soon as
the sample qualifies; subsequent fits use only already committed labels,
with a strict availability cutoff and late revision checks. Actual net returns
and hypothetical proxy returns remain separate. The adaptive return model IDs
are recorded at decision time alongside daily reference predictions. A paired
14-day shadow report compares scores on the same eligible baseline-direction
opportunities, with abstentions counted as zero per opportunity. It is not
account-level P&L or statistically conclusive evidence.

A second adaptive learner for each label family learns a signed stop-event
target from the same point-in-time features and sample gates, separately from
net return. Prospective clipped score squared error is compared against each
model's training stop prevalence. This is an uncalibrated research score,
not a win/loss probability or entry rule. No automatic changes to stops,
margin or leverage follow from these models.

The adaptive models never become frozen approval candidates or affect
orders. A separate prospective validation decision remains required; there
is no automatic live or paper policy promotion. The existing frozen daily
trial and Guardian are unchanged. All artifacts and exit reviews survive
run rollover. The main overview shows eligible sample progress, shadow model
status and exit-review counts. Read the compact diagnostics with
`sh infra/check_adaptive_learning.sh` after a verified deployment. Existing
account and ledger are preserved by `sh infra/deploy_learning_workspace.sh`
without the rollover option.
