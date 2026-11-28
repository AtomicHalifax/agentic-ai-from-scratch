---
name: voice-agent-tuning
description: >
  Tune a voice agent's turn-taking and latency: a per-stage latency budget, end-of-turn settings,
  sentence-level TTS streaming, barge-in rules (echo, noise, confirmation time), truncating history
  after interruptions, and what to measure on real calls. Use when a voice agent cuts people off,
  feels slow, or talks over users.
---

# Voice agent tuning

## Procedure

1. **Measure each stage on real calls:** end-of-turn wait, STT final, LLM time to first token, time to first sentence, TTS first audio. Report p50 and p95, not averages.
2. **Budget.** Write down a target for end-of-turn → first audio and assign it to stages. The biggest item is usually the end-of-turn wait.
3. **End of turn.** Start with a silence threshold that survives real thinking pauses. Add semantic rules (trailing conjunctions, incomplete phrases) or a turn-detection model. Log false endpoints (the user kept talking after the agent started).
4. **Streaming.** Speak sentence by sentence. Start TTS on the first complete sentence. Use short first sentences.
5. **Barge-in.** Use echo cancellation, an energy threshold, and ~200 ms of confirmed speech. On barge-in: stop audio, cancel generation, keep listening.
6. **History.** After an interruption, store only the words that were played, marked as interrupted. Verify that in your framework.
7. **Slow tools.** Say a short filler before tool calls expected to take more than about a second.

## Metrics

False endpoint rate, time to first audio (p50/p95), barge-in false positive rate (stopped for noise), missed barge-ins, and conversation completion rate.
