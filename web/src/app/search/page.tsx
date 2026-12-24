import { Suspense } from "react";

import { Frame } from "../frame";
import { SearchView } from "./search-view";

/** Finds invoices. What is searched for is in the address, so it can be reloaded and kept. */
export default function SearchPage() {
  return (
    <Frame>
      <h1>Search</h1>
      <Suspense>
        <SearchView />
      </Suspense>
    </Frame>
  );
}
