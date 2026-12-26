import assert from "node:assert/strict";
import test from "node:test";
import { accountFixture, browserFixture } from "./browser-fixture.mjs";

const time = "2026-11-24T06:45:02Z";
const datasetId = "ab58d999-03b9-4bf5-92cf-b6e01c87701a";
const jobId = "ab58d999-03b9-4bf5-92cf-b6e01c87701b";
const trainingId = "ab58d999-03b9-4bf5-92cf-b6e01c87701c";
const modelId = "ab58d999-03b9-4bf5-92cf-b6e01c87701d";
const scope = { index: "nifty", interval: "15m", horizon: 3 };
const metrics = {
  samples: 50, accuracy: .4, balanced_accuracy: .38, macro_f1: .37, log_loss: 1.18,
  brier: .7, coverage_at_50: .2, accuracy_at_50: null,
  confusion: [[6, 5, 3], [5, 8, 4], [6, 7, 6]],
  calibration: [{ confidence: .42, accuracy: .38, count: 50 }], classes: {},
};
const period = { start: "2025-10-01", end: "2025-12-31", samples: 50, sessions: 12 };
const probability = { bullish: .57, bearish: .18, neutral: .25 };

test("AI Signals prepares data, trains, reviews, approves and deactivates a research model", { timeout: 120000 }, async (t) => {
  let setup;
  let train;
  let dataset;
  let model;
  const body = async (request) => {
    assert.equal(request.headers["x-csrf-token"], "fixture");
    const chunks = [];
    for await (const chunk of request) chunks.push(chunk);
    return JSON.parse(Buffer.concat(chunks));
  };
  const unavailable = {
    ...scope, status: "unavailable", code: "no_approved_model", model_id: null, algorithm: null,
    candle_at: null, completed_at: null, predicted_at: time, age_seconds: null,
    feature_count: 0, required_features: 31, regime: null, probabilities: null, predicted: null,
    limitations: ["Underlying-index research"],
  };
  const signal = () => model?.status === "approved" ? {
    ...unavailable, status: "available", code: null, model_id: model.id, algorithm: model.algorithm,
    candle_at: time, completed_at: time, age_seconds: 0, feature_count: 31, probabilities: probability, predicted: "bullish",
  } : unavailable;

  const { navigate, evaluate, waitFor, contains } = await browserFixture(t, async ({ route, url, request, reply }) => {
    switch (route) {
      case "accounts/paper/summary": return reply(accountFixture);
      case "ml/coverage": return reply({
        window: Object.fromEntries(url.searchParams), complete_sessions: 248,
        unsynced_days: 0, incomplete_days: 0, missing_candles: 0, duplicate_candles: 0,
      });
      case "ml/datasets":
        if (request.method === "GET") return reply(dataset ? [dataset] : []);
        {
          const config = await body(request);
          assert.equal(config.horizon, 3);
          setup = { id: jobId, kind: "ml-dataset", status: "completed", progress: 100, cancel_requested: false, error: null };
          dataset = { id: datasetId, job_id: jobId, config, created_at: time, fingerprint: "fixture-dataset", feature_schema: 1,
            coverage: { complete_sessions: 248, candles: 6000, eligible: 5000, features_ready: 5500,
              first_session: "2025-01-01", last_session: "2025-12-31", feature_names: ["rsi14"] } };
          return reply(setup, 202);
        }
      case "ml/train":
        {
          const params = await body(request);
          assert.equal(params.dataset_id, datasetId);
          assert.equal(params.algorithm, "all");
          assert.equal(params.trials, 3);
          train = { id: trainingId, kind: "ml-train", status: "completed", progress: 100, cancel_requested: false, error: null };
          model = { ...scope, id: modelId, dataset_id: datasetId, algorithm: "logistic",
            created_at: time, checksum: "fixture-checksum", feature_schema: 1, status: "draft" };
          return reply(train, 202);
        }
      case "ml/jobs": return reply([train, setup].filter(Boolean));
      case `ml/jobs/${jobId}`: return reply({ job: setup, logs: [{ message: "Dataset prepared." }] });
      case `ml/jobs/${trainingId}`: return reply({ job: train, logs: [{ message: "Held-out evaluation finished." }] });
      case "ml/models": return reply(model ? [model] : []);
      case "ml/comparison": return reply([{ model, metrics, held_out: period }]);
      case `ml/models/${modelId}/evaluation`: return reply({
        metrics, periods: { held_out: period }, regimes: {}, uncertainty: null,
        feature_importance: [{ feature: "rsi14", importance: .12 }], modeled_research: null, walk_forward: [],
        held_out_predictions: [{ candle_at: time, target_at: time, actual: "neutral", predicted: "bearish", probabilities: probability }],
      });
      case `ml/models/${modelId}/approve`:
        assert.equal((await body(request)).reason, "Fixture reviewed");
        model.status = "approved";
        return reply(model);
      case `ml/models/${modelId}/deactivate`:
        await body(request);
        model.status = "inactive";
        return reply(model);
      case "ml/signal": return reply(signal());
      case "ml/inference":
        assert.equal((await body(request)).threshold_bps, 5000);
        return reply(signal());
      case "ml/predictions": return reply([]);
      default: return reply({}, 404);
    }
  });

  const button = (name) => `[...document.querySelectorAll("button")].find(node => node.textContent.trim() === ${JSON.stringify(name)})`;
  const click = (name) => evaluate(`${button(name)}.click()`);
  await navigate("/ai-signals");
  await waitFor(contains("No approved research model") + " && " + contains("248 complete sessions"));
  assert(!await evaluate(contains("Calibrated bullish probability")));
  await click("Prepare dataset");
  await waitFor(contains("Dataset prepared."));
  await click("Train Model");
  await waitFor(contains("Held-out Model Comparison") + " && " + contains("Confusion Matrix"));
  await evaluate('document.querySelector("[name=reason]").value = "Fixture reviewed"');
  await click("Approve for research inference");
  await waitFor(contains("Calibrated bullish probability") + " && " + contains("57.0%"));
  await click("Evaluate completed candle");
  await waitFor(contains("57.0%"));
  await navigate("/dashboard");
  await waitFor(contains("Approved Index Research Signal") + " && " + contains("57.0%")
    + " && " + contains("verified Upstox depth required"));
  await navigate("/ai-signals");
  await waitFor(contains("Deactivate research model"));
  await evaluate('document.querySelector("[name=reason]").value = "Fixture finished"');
  await click("Deactivate research model");
  await waitFor(contains("No approved research model") + " && " + contains("inactive"));
});
