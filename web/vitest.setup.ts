import { MotionGlobalConfig } from "motion/react";

// jsdom can't animate. So the tests are a person who prefers less motion.
MotionGlobalConfig.skipAnimations = true;
window.matchMedia = (query) =>
  Object.assign(new EventTarget(), {
    matches: query.includes("prefers-reduced-motion: reduce"),
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
  });
Element.prototype.getAnimations = () => [];

// Nothing is ever scrolled into view, so no pictures are fetched for the list.
window.IntersectionObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
  takeRecords() {
    return [];
  }
} as unknown as typeof IntersectionObserver;
Element.prototype.scrollIntoView = () => {};
Element.prototype.scrollTo = () => {};
