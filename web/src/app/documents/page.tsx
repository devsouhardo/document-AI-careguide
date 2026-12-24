import { Suspense } from "react";

import { Frame } from "../frame";
import { DocumentView } from "./document-view";

/** One file, named in the address as `?id=`, because the site is static files. */
export default function DocumentPage() {
  return (
    <Frame width="wide">
      <Suspense>
        <DocumentView />
      </Suspense>
    </Frame>
  );
}
