import { Suspense } from "react";

import { DocumentList } from "./documents/document-list";
import { Frame } from "./frame";

export default function Home() {
  return (
    <Frame width="full">
      <Suspense>
        <DocumentList />
      </Suspense>
    </Frame>
  );
}
