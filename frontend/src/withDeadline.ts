import { t } from "./i18n";

/** Ends waiting with an error when a request gets no answer. */
export function withDeadline<T>(request: Promise<T>, seconds: number) {
  let timer = 0;
  const deadline = new Promise<never>((_, reject) => {
    timer = window.setTimeout(
      () =>
        reject(
          new Error(
            t(
              "The server did not answer in time. Check the connection and try again.",
            ),
          ),
        ),
      seconds * 1000,
    );
  });
  return Promise.race([request, deadline]).finally(() =>
    window.clearTimeout(timer),
  );
}
