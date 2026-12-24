import { Suspense } from "react";

import { Frame } from "../frame";
import { CompareView } from "./compare-view";

/** Two files side by side. The address names the comparison, or nothing until two are chosen. */
export default function ComparePage() {
  return (
    <Frame width="wide">
      <Suspense>
        <CompareView />
      </Suspense>
    </Frame>
  );
}
