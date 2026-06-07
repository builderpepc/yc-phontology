// Tests for the word-cloud aggregation helpers (run with: node --test tests/test_wordcloud.mjs)
import assert from "node:assert/strict";
import { test } from "node:test";

import { aggregateRecentWords, tokenize } from "../frontend/wordcloud.js";

test("tokenize lowercases, strips punctuation, and drops numbers", () => {
  assert.deepEqual(tokenize("Pricing, PRICING; pricing!"), ["pricing", "pricing", "pricing"]);
  assert.deepEqual(tokenize("Room 42 has 100 seats"), ["room", "seats"]);
});

test("tokenize removes stopwords and short tokens", () => {
  // "the", "is", "to" are stopwords/short; "demo", "ready" remain.
  assert.deepEqual(tokenize("The demo is ready to go"), ["demo", "ready"]);
});

test("tokenize collapses contractions and drops empty input", () => {
  assert.deepEqual(tokenize("don't won't"), []); // both are stopwords after collapsing
  assert.deepEqual(tokenize("that's right"), []); // "that's" -> "thats" filler is dropped
  assert.deepEqual(tokenize(""), []);
  assert.deepEqual(tokenize(undefined), []);
});

const NOW = 1000; // epoch seconds

function transcripts() {
  return {
    "node-a": [
      { timestamp: NOW - 10, text: "We are discussing pricing and pricing models" },
      { timestamp: NOW - 5, text: "Latency matters for pricing" },
      { timestamp: NOW - 500, text: "stale chatter about pricing pricing pricing" }, // outside window
    ],
    "node-b": new Map([
      ["l1", { timestamp: NOW - 8, text: "Latency and onboarding" }],
    ]),
    "node-offline": [{ timestamp: NOW - 1, text: "pricing pricing pricing pricing" }],
  };
}

test("aggregateRecentWords counts within the window and excludes offline nodes", () => {
  const { list, wordNodes } = aggregateRecentWords({
    nodeTranscripts: transcripts(),
    onlineNodes: new Set(["node-a", "node-b"]),
    now: NOW,
    windowMs: 90_000,
  });
  const counts = Object.fromEntries(list);

  // "pricing": node-a recent lines = 2 + 1 = 3 (the 500s-old line is excluded).
  assert.equal(counts.pricing, 3);
  // "latency" appears in node-a and node-b within window = 2.
  assert.equal(counts.latency, 2);
  // node-b (online) contributes "onboarding".
  assert.equal(counts.onboarding, 1);
  assert.equal(wordNodes.has("pricing"), true);
  assert.deepEqual([...wordNodes.get("latency")].sort(), ["node-a", "node-b"]);
  // the offline node contributed nothing
  for (const nodes of wordNodes.values()) assert.ok(!nodes.has("node-offline"));
});

test("aggregateRecentWords honors maxWords and minCount", () => {
  const data = transcripts();
  const capped = aggregateRecentWords({
    nodeTranscripts: data,
    onlineNodes: ["node-a", "node-b"],
    now: NOW,
    windowMs: 90_000,
    maxWords: 1,
  });
  assert.equal(capped.list.length, 1);
  assert.equal(capped.list[0][0], "pricing"); // highest count wins
  // wordNodes pruned to the single kept word
  assert.deepEqual([...capped.wordNodes.keys()], ["pricing"]);

  const filtered = aggregateRecentWords({
    nodeTranscripts: data,
    onlineNodes: ["node-a", "node-b"],
    now: NOW,
    windowMs: 90_000,
    minCount: 2,
  });
  // only words appearing >= 2 times remain (pricing=3, latency=2).
  assert.deepEqual(filtered.list.map(([w]) => w).sort(), ["latency", "pricing"]);
});
