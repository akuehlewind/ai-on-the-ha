import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Loads data and keeps it on screen while a newer version is loaded, so that
 * only changed values are replaced. A different `load` starts from scratch.
 */
export function useLiveData<T>(load: () => Promise<T>, version: string) {
  const [state, setState] = useState<{
    load: () => Promise<T>;
    data?: T;
    error?: Error;
  }>({ load });
  const latest = useRef(0);
  const request = useCallback(
    async (keep: boolean) => {
      const current = ++latest.current;
      try {
        const data = await load();
        if (current === latest.current) setState({ load, data });
      } catch (error) {
        if (current === latest.current)
          setState((previous) => ({
            load,
            data: keep && previous.load === load ? previous.data : undefined,
            error: error as Error,
          }));
      }
    },
    [load],
  );
  useEffect(() => {
    void request(true);
    return () => {
      latest.current++;
    };
  }, [request, version]);
  const own = state.load === load;
  const data = own ? state.data : undefined;
  const error = own ? state.error : undefined;
  useEffect(() => {
    if (!error) return;
    const timer = window.setTimeout(() => void request(true), 15_000);
    return () => window.clearTimeout(timer);
  }, [error, request]);
  /** For a change made here. Older data would be wrong if loading fails. */
  const reload = useCallback(() => request(false), [request]);
  /** Loads again and keeps the shown data until the answer arrives. */
  const refresh = useCallback(() => request(true), [request]);
  return { data, error, reload, refresh };
}
