/*
 * How sharp and how smooth the detailed 3D view is, on the device of whoever looks at it. While somebody moves, the picture has as many points
 * as the device can draw in time, and as soon as they stand still it is drawn once more with all of them. A slow moment, like a floor that is
 * being built, does not count, and what was given up comes back when there is time for it again. Only numbers: building_3d.js draws.
 */
const buildingSharp = (() => {
  const GOOD = 21; // milliseconds for one picture: at least about fifty in a second
  const POOR = 26; // slower than that, a simpler building is better
  const HALF = 45; // some devices show only thirty pictures in a second, whatever is in them
  const LOOKS = 8; // so many pictures are looked at before anything changes
  const middleOf = (all) => [...all].sort((a, b) => a - b)[all.length >> 1];

  /**
   * `own`: how many points the screen has for one of the page (devicePixelRatio). `least`: how much of that is always there while somebody moves.
   * `took(ms)` gets how long each picture took, and says "" or what has changed: "ratio", or "lower" when only a simpler building would help.
   */
  function make({ own = 1, least = 0.7, start = 1 } = {}) {
    const floor = Math.min(own, Math.max(own > 1 ? 1 : 0, own * least)); // never larger points than those of the page, if the screen has smaller ones
    let share = Math.max(floor, Math.min(own, own * start));
    let times = [];
    let skip = 3; // the first pictures are never like the others
    let good = 0; // how often there was time to spare
    let before = null; // {share, ms}: what it was like before the last change
    let wait = 3; // how often there has to be time to spare before more is tried
    let pace = GOOD;
    let latest = 0;
    const change = (to, ms) => { before = { share, ms }; share = to; good = 0; times = []; skip = 2; return "ratio"; };
    return {
      ratio: () => share,
      /** Milliseconds for one picture, lately. */
      usual: () => latest,
      least: floor,
      /** Something was built or loaded: the next pictures say nothing about the device. */
      busy(n = 2) { skip = Math.max(skip, n); times = []; },
      took(ms) {
        if (skip > 0) { skip -= 1; return ""; }
        times.push(ms);
        const crawls = times.length >= 3 && times.slice(-3).every((t) => t > 250); // nobody waits for eight such pictures
        if (times.length < LOOKS && !crawls) return "";
        const usual = middleOf(times);
        times = [];
        latest = usual;
        if (before && share < before.share && usual > pace && usual > before.ms * 0.93 && usual < HALF) { // fewer points did not help: this device shows only so many pictures, whatever is in them
          pace = usual * 1.2;
          return change(before.share, usual);
        }
        if (before && share > before.share && usual > pace) { // that was one step too far
          wait = Math.min(60, wait * 3);
          return change(before.share, usual);
        }
        before = null;
        if (usual > pace) {
          good = 0;
          if (share <= floor + 0.001) return usual > POOR ? "lower" : "";
          return change(Math.max(floor, share * Math.max(0.6, Math.min(0.9, Math.sqrt((pace * 0.8) / usual)))), usual);
        }
        good += 1;
        if (good < wait || share >= own - 0.001) return "";
        return change(Math.min(own, share * 1.15), usual);
      },
    };
  }

  /**
   * How many points the picture has when nobody moves. More than the screen has make its edges smooth: up to half as many again in each direction,
   * as long as the device has the memory (`most` points in all) and draws it in a moment (`cost`: milliseconds for a million points).
   */
  function still({ own, wide, high, most, cost = 0, moment = 160 }) {
    const best = Math.max(own * 1.5, 2);
    const all = Math.min(most, cost > 0 ? (moment / cost) * 1e6 : Infinity);
    return Math.max(Math.min(own, 1), Math.min(best, Math.sqrt(all / Math.max(1, wide * high))));
  }

  // ---- movement ---------------------------------------------------------------------------------
  /** Starts slowly and ends slowly: 0 to 1. */
  const ease = (t) => (t <= 0 ? 0 : t >= 1 ? 1 : t * t * (3 - 2 * t));
  /** How much of a gap is closed after `ms`, the same with many pictures in a second as with few. */
  const closes = (ms, tau) => 1 - Math.exp(-ms / tau);
  /** Goes from `at` towards `to` like a door with a damper: never past it, and never with a jolt. `speed` per millisecond. Returns [where, speed]. */
  function spring(at, to, speed, ms, tau) {
    const w = 2 / tau;
    const x = w * ms;
    const k = Math.exp(-x);
    const gap = at - to;
    const push = (speed + w * gap) * ms;
    return [to + (gap + push) * k, (speed - w * push) * k];
  }
  /** What a finger or a mouse leaves behind when it lets go: the view turns on for a moment. */
  function glide(tau = 260) {
    let last = [];
    let v = null;
    return {
      moves(dx, dy, at) { v = null; last.push([dx, dy, at]); if (last.length > 6) last.shift(); },
      /** The finger is gone. Only what it did in the last moment counts, so that somebody who stops first stays where they are. */
      leaves(at) {
        const some = last.filter(([, , t]) => at - t < 80);
        last = [];
        if (some.length < 3) return false;
        const long = Math.max(16, some[some.length - 1][2] - some[0][2]);
        const sum = some.slice(1).reduce((a, [x, y]) => [a[0] + x, a[1] + y], [0, 0]);
        v = [sum[0] / long, sum[1] / long];
        if (Math.hypot(...v) < 0.0004) v = null;
        return Boolean(v);
      },
      stop() { v = null; last = []; },
      /** How far it goes on in `ms`: [dx, dy], or null when it has come to rest. */
      goesOn(ms) {
        if (!v) return null;
        const way = tau * closes(ms, tau);
        const by = [v[0] * way, v[1] * way];
        const k = Math.exp(-ms / tau);
        v = [v[0] * k, v[1] * k];
        if (Math.hypot(...v) < 0.00004) v = null;
        return by;
      },
    };
  }
  return { make, still, ease, closes, spring, glide };
})();
