"""What frontend/voice_assistant.js sends and shows, with a browser made of a few stand-ins."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JSC = shutil.which("jsc") or "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"

BROWSER = r"""
let now = 1000000, timers = [], sent = [], asked = [], recs = [], ready = null, out = {}, reply = { status: "OK", intent: "OK", response: "ok" };
class Recognition { constructor() { recs.push(this); } start() {} stop() {} }
function Clock() { return new Date(now); }
Clock.now = () => now;
const elements = {};
const element = (id) => (elements[id] ||= {
  id, listeners: {}, dataset: {}, style: {}, textContent: "", innerHTML: "", value: "", className: "",
  addEventListener(k, fn) { this.listeners[k] = fn; }, classList: { toggle() {}, add() {}, remove() {} }, appendChild() {},
});
const document = {
  readyState: "loading", body: element("body"), createElement: () => element("made"), querySelectorAll: () => [],
  getElementById: (id) => (missing.includes(id) ? null : element(id)), addEventListener(k, fn) { if (k === "DOMContentLoaded") ready = fn; },
};
const window = { location: { pathname: path }, SpeechRecognition: Recognition, addEventListener() {}, refreshOmniSpaceState() { out.refreshed = true; } };
if (who) window.getOmniSpaceContext = () => who;
const fetch = (url, options) => {
  asked.push(String(url));
  const isCommand = /\/(?:command|voice)$/.test(url);
  if (isCommand) sent.push({ url, ...JSON.parse(options.body) });
  return Promise.resolve({ ok: true, json: () => Promise.resolve(isCommand ? reply : { enabled: true, wake_word: "hey omnispace", tts_provider: "DISABLED", events: [] }) });
};
const setTimeout = (fn, ms) => timers.push({ fn, due: now + ms });
const clearTimeout = (id) => { if (timers[id - 1]) timers[id - 1].fn = null; };
const storage = { getItem: () => null };
const settle = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
const pass = async (ms) => { now += ms; for (const t of [...timers]) if (t.fn && t.due <= now) { const fn = t.fn; t.fn = null; fn(); } await settle(); };
const heard = (text) => { const r = [{ transcript: text, confidence: 0.9 }]; r.isFinal = true; return { resultIndex: 0, results: [r] }; };
new Function("window", "document", "fetch", "setTimeout", "clearTimeout", "Date", "localStorage", "sessionStorage", source)(
  window, document, fetch, setTimeout, clearTimeout, Clock, storage, storage);
const say = async (text) => { now += 5000; recs[recs.length - 1].onresult(heard(text)); await settle(); await pass(1200); };
"""


@unittest.skipUnless(Path(JSC).exists(), "needs JavaScriptCore or Node")
class TestVoiceScript(unittest.TestCase):
    def play(self, steps: str, who: dict | None = None, path: str = "/", missing: tuple = ()) -> dict:
        person = {"tenantId": "north-college", "role": "CENTRAL_ADMIN", "spaceId": None} if who is None else who
        script = (
            f"const source = readFile({json.dumps(str(ROOT / 'frontend' / 'voice_assistant.js'))}), path = {json.dumps(path)}, "
            f"who = {json.dumps(person or None)}, missing = {json.dumps(missing)};\n{BROWSER}\n"
            f"(async () => {{ ready(); await settle(); {steps}\n print(JSON.stringify({{ ...out, sent, asked, elements }})); }})().catch((e) => print(JSON.stringify({{ error: String(e.stack || e) }})));"
        )
        data = json.loads(subprocess.check_output([JSC, "-e", script], text=True, timeout=30))
        self.assertNotIn("error", data)
        return data

    def hands_free(self, text: str) -> list:
        return [c["transcript"] for c in self.play(f'document.getElementById("voiceWakeToggleBtn").listeners.click(); await say({json.dumps(text)});')["sent"]]

    def test_cancelling_a_booking_and_reporting_a_fault_are_not_a_change_of_mind(self) -> None:
        for text in (
            "hey omnispace cancel my booking in A101 tomorrow", "hey omnispace cancel physics tomorrow", "hey omnispace there is no light in A101", "hey omnispace the projector in A101 does not work",
            "hey omnispace the fan in A101 doesn’t turn on",
        ):
            with self.subTest(text):
                self.assertEqual(self.hands_free(text), [text])
        for text in ("hey omnispace don't cancel my booking in A101", "hey omnispace do not release A101", "hey omnispace never mind", "hey omnispace cancel"):
            with self.subTest(text):
                self.assertEqual(self.hands_free(text), [])

    def test_when_the_assistant_asks_the_answer_needs_no_wake_word(self) -> None:
        steps = '''document.getElementById("voiceWakeToggleBtn").listeners.click();
            reply = { status: "OK", intent: "COPILOT_DELEGATED", response: "Which room?", needs_answer: %s };
            await say("hey omnispace release"); reply = { status: "OK", response: "ok" }; await say("A101");'''
        self.assertEqual([c["transcript"] for c in self.play(steps % "true")["sent"]], ["hey omnispace release", "A101"])
        self.assertEqual([c["transcript"] for c in self.play(steps % "false")["sent"]], ["hey omnispace release"])

    def test_no_other_institution_is_asked_for(self) -> None:
        for who in ({"tenantId": "", "role": "", "spaceId": None}, {}):
            data = self.play("", who=who, missing=("tenantSelect", "roleSelect"))
            self.assertEqual(data["asked"], [])
        self.assertNotIn("horizon", (ROOT / "frontend" / "voice_assistant.js").read_text(encoding="utf-8").lower())

    def test_only_staff_ask_for_the_log(self) -> None:
        for role, expected in (("STANDARD_USER", 0), ("INSTRUCTOR", 0), ("FACILITY_MANAGER", 1), ("CENTRAL_ADMIN", 1)):
            with self.subTest(role):
                asked = self.play("", who={"tenantId": "north-college", "role": role, "spaceId": None})["asked"]
                self.assertEqual(sum("/audit" in url for url in asked), expected)

    def test_the_whole_answer_is_shown_without_codes(self) -> None:
        steps = '''reply = { status: "DENIED", rbac_blocked: true, tier: "BYOC", intent: "RBAC_DENIED", response: "The whole answer.", spoken_response: "The whole..." };
            await window.omnispaceVoice.executeVoiceCommand("release A101");'''
        elements = self.play(steps)["elements"]
        self.assertEqual(elements["voiceSimOutput"]["textContent"], "The whole answer.")
        self.assertEqual(elements["voiceHudResponse"]["textContent"], "The whole answer.")
        self.assertNotIn("RBAC", json.dumps(elements))

    def test_the_door_tablet_uses_its_own_address(self) -> None:
        steps = 'await window.omnispaceVoice.executeVoiceCommand("check in");'
        data = self.play(steps, path="/kiosk/north-college/A101")
        self.assertEqual([(c["url"], c["transcript"]) for c in data["sent"]], [("/api/v1/kiosk/north-college/A101/voice", "check in")])
        self.assertEqual(data["asked"], ["/api/v1/kiosk/north-college/A101/voice"])


if __name__ == "__main__":
    unittest.main()
