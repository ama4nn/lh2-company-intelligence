import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, isActive, type Status } from "./api";

// Often during a run, now and then otherwise, and not at all when nobody is looking: an open but
// forgotten tab must not keep the free database awake.
const ACTIVE_MS = 2000, IDLE_MS = 20_000, RETRY_MS = 8000, IDLE_LIMIT_MS = 10 * 60_000;

export function useStatus() {
  const [status, setStatus] = useState<Status | null>(null);
  const [offline, setOffline] = useState(false);
  const [paused, setPaused] = useState(false);
  const [message, setMessage] = useState("");      // about a run that was just asked for
  const [starting, setStarting] = useState(false);
  const loop = useRef({ timer: 0, busy: false, again: false, lastUse: Date.now(), run: 0, paused: false });
  const wanted = useRef(new Set<string>());        // companies added here that must not be left behind
  const retry = useRef(0);

  const refresh = useCallback(async () => {
    const l = loop.current;
    if (l.busy) { l.again = true; return; }
    l.busy = true;
    clearTimeout(l.timer);
    let wait = IDLE_MS;
    try {
      const next = await api<Status>("/status");
      setStatus(next);
      setOffline(false);
      if (isActive(next.run)) { wait = ACTIVE_MS; setStarting(false); setMessage(""); }
      if (isActive(next.run) || next.run?.id !== l.run) l.lastUse = Date.now();
      l.run = next.run?.id ?? 0;
      // A company added in the last second of a run is not part of it, so start another one.
      for (const c of next.companies) if (c.state !== "new") wanted.current.delete(c.key);
      const missed = next.companies.some((c) => c.state === "new" && wanted.current.has(c.key));
      if (missed && !isActive(next.run) && !retry.current) void startRun();
    } catch {
      setOffline(true);
      wait = RETRY_MS;
    }
    l.busy = false;
    if (l.again) { l.again = false; void refresh(); return; }
    if (document.hidden) return;
    if (Date.now() - l.lastUse > IDLE_LIMIT_MS) { l.paused = true; setPaused(true); return; }
    l.timer = window.setTimeout(refresh, wait);
  }, []);

  const startRun = useCallback(async () => {
    clearTimeout(retry.current);
    retry.current = 0;
    setStarting(true);
    setMessage("Checking the Sheet for new companies…");
    try {
      const reply = await api<{ status: string }>("/runs", {});
      await refresh();
      if (reply.status === "completed") {
        setStarting(false);
        setMessage("Nothing new in the Sheet. Every company is up to date.");
      }
    } catch (error) {
      const seconds = error instanceof ApiError ? error.retryAfter : 0;
      if (seconds > 0) {
        setMessage(`Runs can start once a minute. This one starts by itself in ${seconds} seconds.`);
        retry.current = window.setTimeout(startRun, (seconds + 1) * 1000);
      } else {
        setStarting(false);
        setMessage((error as Error).message);
      }
    }
  }, [refresh]);

  const addCompany = useCallback(async (name: string, website: string) => {
    const reply = await api<{ key: string; already_listed: boolean }>("/companies", { name, website });
    if (!reply.already_listed) wanted.current.add(reply.key);
    await refresh();
    return reply;
  }, [refresh]);

  useEffect(() => {
    const l = loop.current;
    const wake = () => {
      l.lastUse = Date.now();
      if (l.paused) { l.paused = false; setPaused(false); void refresh(); }
    };
    const visibility = () => {
      clearTimeout(l.timer);
      if (document.hidden) return;
      l.paused = false; l.lastUse = Date.now(); setPaused(false); void refresh();
    };
    addEventListener("pointerdown", wake);
    addEventListener("keydown", wake);
    document.addEventListener("visibilitychange", visibility);
    void refresh();
    return () => {
      clearTimeout(l.timer);
      clearTimeout(retry.current);
      removeEventListener("pointerdown", wake);
      removeEventListener("keydown", wake);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [refresh]);

  return { status, offline, paused, message, starting, startRun, addCompany };
}
