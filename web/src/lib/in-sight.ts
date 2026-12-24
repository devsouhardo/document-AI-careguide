/** Moves only this frame, never the window, until this part of it is in sight. */
export function bringInSight(frame: Element, part: Element | null | undefined) {
  if (!part) return;
  const { left, right, top, bottom } = frame.getBoundingClientRect();
  const one = part.getBoundingClientRect();
  if (one.left < left || one.right > right) {
    frame.scrollLeft += (one.left + one.right - left - right) / 2;
  }
  if (one.top < top || one.bottom > bottom) {
    frame.scrollTop += (one.top + one.bottom - top - bottom) / 2;
  }
}
