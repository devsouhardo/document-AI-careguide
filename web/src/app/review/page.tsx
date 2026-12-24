import { Suspense } from "react";

import { Frame } from "../frame";
import { ReviewView } from "./review-view";

/** What is left to check in one file, one question at a time. The file is in the address. */
export default function ReviewPage() {
  return (
    <Frame width="wide">
      <Suspense>
        <ReviewView />
      </Suspense>
    </Frame>
  );
}
