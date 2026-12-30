// A host such as Home Assistant can keep its frame clear of the device's safe
// area. The browser still reports the full inset inside the frame, so publish
// the space the host already leaves below it for the layout to subtract.
function syncFrameInset() {
  let space = 0;
  try {
    const frame = window.frameElement;
    const host = frame?.ownerDocument.defaultView;
    if (frame && host) {
      const { paddingBottom, borderBottomWidth } = host.getComputedStyle(frame);
      space =
        host.innerHeight -
        frame.getBoundingClientRect().bottom +
        parseFloat(paddingBottom) +
        parseFloat(borderBottomWidth);
    }
  } catch {
    // A host on another origin cannot be measured. Keep the full inset.
  }
  document.documentElement.style.setProperty(
    "--frame-space-bottom",
    `${Math.max(0, space)}px`,
  );
}

export function watchFrameInset() {
  syncFrameInset();
  window.addEventListener("resize", syncFrameInset);
}
