import { elapsed, firstFinish, progress, duration } from "./race.mjs?v=a256e5b76828";

// The page ships with the first-finish frame already painted. A board only
// requests frames while it is visible and playing. Manual pause survives tab changes.
export function startRace(board, env = window) {
  const select = (s) => board.querySelector(s);
  const timer = select(".race-timer"),
    slider = select("input");
  const toggle = select(".race-toggle");
  const racers = [...board.querySelectorAll(".racer")].map((row) => ({
    mark: row.querySelector(".race-path"),
    ms: Number(row.dataset.ms),
  }));
  const first = racers[0].ms,
    last = racers.at(-1).ms;
  const reduced = env.matchMedia("(prefers-reduced-motion: reduce)");
  let position = firstFinish,
    playing = false,
    seen = false,
    visible = false;
  let rest = 0,
    frame = null,
    tick = null;
  const doc = board.ownerDocument;

  function paint(value) {
    position = value;
    const time = elapsed(value, first, last);
    for (const { mark, ms } of racers) {
      mark.style.setProperty("--done", progress(time, ms));
    }
    timer.textContent = duration(time);
    slider.value = Math.round(value * 1000);
    slider.style.setProperty("--time", value * 100 + "%");
    slider.setAttribute(
      "aria-valuetext",
      duration(time) + " of " + duration(last),
    );
  }
  function step(now) {
    frame = null;
    const seconds = tick === null ? 0 : (now - tick) / 1000;
    tick = now;
    // Let the last finisher land before resetting the whole field.
    if (position === 1) {
      rest += seconds;
      if (rest >= 0.9) {
        rest = 0;
        paint(0);
      }
    } else {
      paint(Math.min(1, position + seconds / 9));
      if (position === 1 && reduced.matches) setPlaying(false);
    }
    queue();
  }
  function queue() {
    if (playing && visible && !doc.hidden && !board.hidden) {
      if (frame === null) frame = env.requestAnimationFrame(step);
    } else {
      if (frame !== null) env.cancelAnimationFrame(frame);
      frame = tick = null;
    }
  }
  function setPlaying(value) {
    playing = value;
    board.classList.toggle("playing", value);
    const label = value
      ? "Pause race"
      : position === 1
        ? "Replay race"
        : "Play race";
    toggle.setAttribute("aria-label", label);
    toggle.title = label;
    queue();
  }
  function playFromStart() {
    rest = 0;
    seen = true;
    paint(0);
    tick = null;
    setPlaying(true);
  }
  function seek(value) {
    seen = true;
    paint(value);
    setPlaying(false);
  }
  function enter(isVisible) {
    visible = isVisible;
    if (visible && !doc.hidden && !board.hidden && !seen) {
      seen = true;
      if (!reduced.matches) playFromStart();
    }
    queue();
  }
  const observer = new env.IntersectionObserver(
    ([entry]) => enter(entry.isIntersecting),
    {
      rootMargin: "0px 0px -12% 0px",
    },
  );
  observer.observe(board);
  doc.addEventListener("visibilitychange", () => enter(visible));
  reduced.addEventListener("change", () => {
    if (reduced.matches) seek(firstFinish);
  });
  toggle.addEventListener("click", () => {
    seen = true;
    if (position === 1) playFromStart();
    else setPlaying(!playing);
  });
  select(".race-again").addEventListener("click", () => playFromStart());
  select(".race-first").addEventListener("click", () => seek(firstFinish));
  slider.addEventListener("input", () => seek(Number(slider.value) / 1000));
  for (const control of board.querySelectorAll("input,button"))
    control.disabled = false;
}

export function initRaces(root) {
  const boards = root.querySelectorAll("[data-course]");
  if ("IntersectionObserver" in window && "matchMedia" in window) {
    for (const board of boards) startRace(board);
  }
  const buttons = root.querySelectorAll("[data-race]");
  for (const button of buttons) {
    button.disabled = false;
    button.addEventListener("click", () => {
      for (const b of buttons)
        b.setAttribute("aria-pressed", String(b === button));
      for (const panel of boards) {
        panel.hidden = panel.dataset.course !== button.dataset.race;
      }
      for (const note of root.querySelectorAll("[data-note]"))
        note.hidden = note.dataset.note !== button.dataset.race;
    });
  }
}
