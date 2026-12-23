"use client";

import { useSearchParams } from "next/navigation";

import { Answer } from "./answer";
import { Pick } from "./pick";

export function CompareView() {
  const query = useSearchParams();
  const id = query.get("id");
  if (id) return <Answer key={id} id={id} />;
  const left = query.get("left") ?? "";
  return <Pick key={left} first={left} />;
}
