"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";

import { addressFor, queryOf } from "@/lib/search";

/** The search had a page of its own. It is part of the files now, and old links still work. */
export default function SearchPage() {
  return (
    <Suspense>
      <ToTheFiles />
    </Suspense>
  );
}

function ToTheFiles() {
  const { replace } = useRouter();
  const params = useSearchParams();
  useEffect(() => replace(addressFor(queryOf((part) => params.get(part)))), [replace, params]);
  return null;
}
