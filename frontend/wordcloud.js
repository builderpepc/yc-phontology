// Pure helpers for building a live word cloud from recent node transcripts.
// No DOM access here, so this module is unit-testable under `node --test`
// (see tests/test_wordcloud.mjs) and importable by the dashboard browser code.

// Common English stopwords + conversational filler. Words here are dropped so the
// cloud surfaces what's actually being discussed rather than grammar/filler.
export const STOPWORDS = new Set([
  "the", "and", "but", "for", "are", "was", "were", "you", "your", "yours", "they",
  "them", "their", "this", "that", "these", "those", "with", "from", "have", "has",
  "had", "not", "what", "when", "where", "which", "who", "whom", "why", "how", "all",
  "any", "can", "cant", "could", "would", "should", "did", "does", "doing", "done",
  "out", "off", "over", "under", "then", "than", "too", "very", "just", "also", "into",
  "about", "there", "here", "been", "being", "because", "while", "some", "such", "only",
  "own", "same", "its", "our", "ours", "his", "her", "hers", "him", "she",
  "yeah", "yep", "nope", "okay", "uhh", "umm", "hmm", "like", "gonna", "wanna", "kinda",
  "sorta", "really", "actually", "basically", "literally", "stuff", "thing", "things",
  "dont", "doesnt", "didnt", "isnt", "arent", "wasnt", "werent", "wont", "cmon", "thats",
  "gotta", "lemme", "got", "get", "getting", "one", "two", "lot", "lots", "way", "ways",
  "right", "left", "now", "new", "old", "good", "bad", "well", "much", "many", "more",
  "most", "let", "lets", "see", "say", "said", "says", "know", "think", "going", "want",
]);

// Tokenize a transcript line into normalized, content-bearing words.
// Lowercases, keeps only alphabetic words (drops numbers/punctuation), and removes
// stopwords and tokens shorter than 3 characters.
export function tokenize(text) {
  if (!text) return [];
  const matches = text.toLowerCase().match(/[a-z]+(?:'[a-z]+)?/g) || [];
  const words = [];
  for (const raw of matches) {
    const word = raw.replace(/'/g, ""); // collapse contractions: "don't" -> "dont"
    if (word.length < 3 || STOPWORDS.has(word)) continue;
    words.push(word);
  }
  return words;
}

// Build a word-frequency cloud from the recent transcript of active (online) nodes.
//
// Params (object):
//   nodeTranscripts: { nodeId -> Map(line_id -> line) | line[] }, line = { timestamp(s), text }
//   onlineNodes:     iterable of active node ids (Set or array)
//   now:             current time in epoch SECONDS
//   windowMs:        recency window in milliseconds (only lines newer than now-window count)
//   maxWords:        cap on returned words (default 80)
//   minCount:        minimum frequency to include a word (default 1)
//
// Returns { list, wordNodes }:
//   list:      [[word, count], ...] sorted by count desc, capped to maxWords (wordcloud2 format)
//   wordNodes: Map(word -> Set(nodeId)) for the kept words (powers "who is talking about X")
export function aggregateRecentWords({
  nodeTranscripts,
  onlineNodes,
  now,
  windowMs,
  maxWords = 80,
  minCount = 1,
}) {
  const cutoff = now - windowMs / 1000;
  const counts = new Map();
  const wordNodes = new Map();

  for (const nodeId of onlineNodes) {
    const lines = nodeTranscripts[nodeId];
    if (!lines) continue;
    const iterable = lines instanceof Map ? lines.values() : lines;
    for (const line of iterable) {
      if (!line || typeof line.timestamp !== "number" || line.timestamp < cutoff) continue;
      for (const word of tokenize(line.text)) {
        counts.set(word, (counts.get(word) || 0) + 1);
        let nodes = wordNodes.get(word);
        if (!nodes) {
          nodes = new Set();
          wordNodes.set(word, nodes);
        }
        nodes.add(nodeId);
      }
    }
  }

  const list = [...counts.entries()]
    .filter(([, count]) => count >= minCount)
    .sort((a, b) => b[1] - a[1])
    .slice(0, maxWords);

  // Drop word->node entries for words that didn't make the cut.
  const kept = new Set(list.map(([word]) => word));
  for (const word of [...wordNodes.keys()]) {
    if (!kept.has(word)) wordNodes.delete(word);
  }

  return { list, wordNodes };
}
