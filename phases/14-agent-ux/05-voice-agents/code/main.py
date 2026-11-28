"""Voice agents: turn-taking and latency, on a simulated millisecond timeline.

    python3 main.py

A voice agent is a pipeline: microphone -> voice activity detection -> speech-to-text -> agent -> text-to-speech
-> speaker. Three decisions make it feel natural or awful:

  1. end of turn    how long a silence means "they've finished"? Too short cuts people off mid-thought;
                    too long makes every reply feel slow
  2. first audio    speak the first sentence while the rest is still being generated
  3. barge-in       when the user talks over the agent, stop speaking, and record only what they actually heard

Audio is simulated as one energy value per 20 ms frame; component latencies are illustrative numbers, not
measurements of any product. Standard library only.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

FRAME_MS = 20
SPEECH_THRESHOLD = 0.30          # frame energy above this counts as speech


def frames(segments: list[tuple[str, int]], seed: int = 1, echo: float = 0.0) -> list[float]:
    """Synthetic microphone energy: speech ~0.6, silence ~0.05, plus optional echo of the agent's own voice."""
    rng, out = random.Random(seed), []
    for kind, ms in segments:
        for _ in range(ms // FRAME_MS):
            base = rng.uniform(0.45, 0.8) if kind == "speech" else rng.uniform(0.0, 0.1)
            out.append(min(1.0, base + echo * rng.uniform(0.5, 1.0)))
    return out

# ---------------------------------------------------------------- 1. end of turn

def end_of_turn(energy: list[float], silence_ms: int) -> int | None:
    """Time (ms) the turn is declared over: after speech, the first silence run that reaches silence_ms."""
    heard, quiet = False, 0
    for i, e in enumerate(energy):
        if e > SPEECH_THRESHOLD:
            heard, quiet = True, 0
        elif heard:
            quiet += FRAME_MS
            if quiet >= silence_ms:
                return (i + 1) * FRAME_MS
    return None

# ---------------------------------------------------------------- 2. time to first audio

@dataclass
class Latency:
    stt_final_ms: int = 150      # STT gives its final transcript after end of turn
    llm_ttft_ms: int = 400       # first token from the model
    tokens_per_s: int = 40       # generation speed
    tts_start_ms: int = 180      # time from text to the first audio of that text
    words_per_s: float = 2.6     # speaking rate


REPLY = ["Sure, I can change that.", "Your order 1042 will now arrive on Thursday instead of Tuesday.",
         "Is there anything else you'd like to change?"]


def first_audio(lat: Latency, mode: str) -> int:
    """ms from end of turn to the first sound the user hears."""
    tokens = lambda s: int(len(s.split()) * 1.3)
    before_tts = lat.stt_final_ms + lat.llm_ttft_ms
    if mode == "whole reply":
        before_tts += sum(tokens(s) for s in REPLY) * 1000 // lat.tokens_per_s
    else:                                                   # speak each sentence as soon as it's complete
        before_tts += tokens(REPLY[0]) * 1000 // lat.tokens_per_s
    return before_tts + lat.tts_start_ms

# ---------------------------------------------------------------- 3. barge-in

def barge_in(agent_words: list[str], lat: Latency, mic: list[float], confirm_ms: int = 200) -> tuple[int | None, str]:
    """Agent audio starts at t=0. Stop when the mic shows confirm_ms of continuous speech.
    Returns (stop time, what the user actually heard)."""
    run = 0
    for i, e in enumerate(mic):
        run = run + FRAME_MS if e > SPEECH_THRESHOLD else 0
        if run >= confirm_ms:
            stop = (i + 1) * FRAME_MS
            heard = int(stop / 1000 * lat.words_per_s)
            return stop, " ".join(agent_words[:heard])
    return None, " ".join(agent_words)


def demo() -> None:
    user = [("silence", 300), ("speech", 1200), ("silence", 460), ("speech", 900), ("silence", 2000)]
    energy = frames(user)
    speech_end = 300 + 1200 + 460 + 900
    print("1. END OF TURN: \"I'd like to change my order...\" (460 ms pause) \"...to arrive on Thursday.\"\n")
    print(f"  the user actually stops talking at {speech_end} ms")
    for silence in (300, 500, 700, 1200):
        t = end_of_turn(energy, silence)
        verdict = "CUT OFF mid-sentence" if t < speech_end else f"ok, waited {t - speech_end} ms after they finished"
        print(f"  silence threshold {silence:>4} ms -> turn ends at {t:>4} ms: {verdict}")

    lat = Latency()
    print("\n2. TIME TO FIRST AUDIO (illustrative component latencies)\n")
    for mode in ("whole reply", "sentence by sentence"):
        print(f"  {mode:<21} {first_audio(lat, mode):>5} ms after the end of turn")
    print(f"  add the 700 ms end-of-turn wait: the user hears silence for {700 + first_audio(lat, 'sentence by sentence')} ms "
          f"at best,\n  against typical gaps of a few hundred ms between turns in human conversation")

    print("\n3. BARGE-IN: the user talks over the agent\n")
    words = " ".join(REPLY).split()
    echo_only = frames([("silence", 4000)], seed=2, echo=0.15)       # the agent's own voice leaking into the mic
    stop, _ = barge_in(words, lat, echo_only)
    print(f"  echo of the agent's own voice only: barge-in triggered? {stop is not None}")
    cough = frames([("silence", 1500), ("speech", 100), ("silence", 2400)], seed=3, echo=0.1)
    stop, _ = barge_in(words, lat, cough)
    print(f"  a 100 ms cough: barge-in triggered? {stop is not None}")
    talk = frames([("silence", 1800), ("speech", 1500), ("silence", 700)], seed=4, echo=0.1)
    stop, heard = barge_in(words, lat, talk)
    print(f"  the user says \"no wait, Wednesday\" at 1800 ms: agent stops at {stop} ms")
    print(f"  the user heard:        \"{heard}\"")
    print(f"  the agent had planned: \"{' '.join(words)}\"")
    print(f"  history records: {{'role': 'assistant', 'content': '{heard} [interrupted]'}}")


if __name__ == "__main__":
    demo()
