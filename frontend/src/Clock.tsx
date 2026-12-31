import { useEffect, useState } from "react";

/** Counts up between updates. The start always comes from the server. */
export function Clock({ seconds }: { seconds: number }) {
  const [start, setStart] = useState(() => performance.now() - seconds * 1000);
  const [, tick] = useState(0);
  useEffect(() => {
    const mine = (performance.now() - start) / 1000;
    if (Math.abs(mine - seconds) > 3) setStart(performance.now() - seconds * 1000);
  }, [seconds]);
  useEffect(() => {
    const timer = setInterval(() => tick((n) => n + 1), 500);
    return () => clearInterval(timer);
  }, []);
  const s = Math.max(0, Math.floor((performance.now() - start) / 1000));
  return <span className="tabular-nums">{Math.floor(s / 60)}:{String(s % 60).padStart(2, "0")}</span>;
}
