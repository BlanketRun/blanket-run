import { useCallback, useEffect, useRef, useState } from "react";

import { session } from "./session.js";

/**
 * Loads something, and again every few seconds.
 *
 * This is the only place that asks the server on its own. For push messages (WebSocket), keep the
 * first load and call refresh() when a message arrives instead of on a timer.
 *
 * @param load  async function that returns the data, or null to switch it off
 * @param key   when this changes, load again at once
 */
export function useLive(load, key = "", every = 4000) {
  const [state, setState] = useState({ data: null, problem: null, at: 0 });
  const current = useRef(load);
  const lastAsked = useRef(0);

  useEffect(() => {
    current.current = load;
  });

  const refresh = useCallback(async () => {
    if (!current.current) return;
    const asked = ++lastAsked.current;
    let next;
    try {
      const data = await current.current();
      next = () => ({ data, problem: null, at: Date.now() });
    } catch (problem) {
      next = (old) => ({ ...old, problem }); // keep showing what we knew
    }
    // A slow old answer must not cover a newer one.
    if (asked === lastAsked.current) setState(next);
  }, []);

  const on = load !== null;
  useEffect(() => {
    if (!on) return;
    let timer;
    let stopped = false;
    async function again() {
      if (!document.hidden) await refresh();
      if (!stopped) timer = setTimeout(again, every);
    }
    const wake = () => !document.hidden && refresh();
    again();
    document.addEventListener("visibilitychange", wake);
    window.addEventListener("online", wake);
    const forgetSession = session.subscribe(wake); // signed in again: do not wait for the next round
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", wake);
      window.removeEventListener("online", wake);
      forgetSession();
    };
  }, [on, key, every, refresh]);

  return { ...state, refresh };
}

/** Milliseconds now, once a second, for countdowns. */
export function useNow() {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return now;
}
