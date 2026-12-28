# What Gemini and Codex found on 28 December, and what was done

Both looked at version `85740af`, the final version of that evening. Gemini worked in the browser: 33 of 39 checks passed, nothing blocked the work, one was not finished (S-06).
Codex tested the rules, the numbers and the installation: 12,404 ways through 200 buildings and 6,185 changes at the same time on two processes were right, and two serious findings remained.
Every finding was tried again before anything was changed, and each correction has a test that failed before.

| Finding | Was it right? | What was done |
|---|---|---|
| Codex F1: a question about yesterday shows the rooms of tomorrow; hours get lost (Hindi, Gujarati) | Yes, and there was more of it: "last Monday" was read as the next one, "tonight at 12" as noon, "the day before yesterday" as yesterday, also in English | Every word about day and hour has to be understood now, also half past, quarter to, midnight, "last week". If one is not, OmniSpace asks and shows no rooms (`backend/other_languages.py`, `backend/assistant_reading.py`) |
| Codex F2: a new own server starts, and nobody can sign in | Yes. The table of settings did not name it | The choice between own passwords and Google stands in step 2 of [installation_guide.md](installation_guide.md), before the start |
| Codex F3: the check after a restart takes "first" for a language model | Yes | Was corrected the same evening, before the report came |
| Codex F4: "What does it cost to use the main hall?" is answered with free rooms | Yes, on a server without a language model | One sentence that fits well is enough for a quote, and a question about money gets the sentence with the price |
| Codex Q1: a class over midnight is left out of a plan without a word | Yes | It belongs to the day it begins, and is planned like every other |
| Codex Q2: a wrong answer of a planning computer ends in an error 500 | Yes. No wrong plan was saved | The answer is held against every rule of the model first. If it is wrong, or says "impossible", the server works it out itself |
| Gemini F-01: arrow keys do not move a room | Partly. They did when the room was reached with the keyboard, not after a click with the mouse, and quick presses were lost. The error 422 of the report could not be brought about again | After a click the arrow keys go on from there, and quick presses are added up |
| Gemini F-02: the third question forgets Friday | Yes | A question that goes on keeps the day or the hour that it does not name |
| Gemini F-03: the page stays dark when Chrome asks for light | Yes, and it is meant like that: OmniSpace has one look, and everything could be read | Nothing. A light look would be new work, if a college asks for it |
| Gemini F-04: "A colleague would like ..." does not appear for two people who look at the same free room | It is not meant for that. It appears for somebody who *uses* a room without a booking when another person wants to book it | The text of the test says so now. The browser tests check it every time |
| Gemini F-05: a removed holiday stays on the list | Yes, when newer data was asked for while older data was still on its way. It could happen after any change | Whoever changes something waits for data from after the change |

Not covered by either: a graphics card, Render itself, real devices, the whole of attendance in the browser by hand (the browser tests of the project do it).
