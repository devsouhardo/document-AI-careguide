"use client";

import { useCallback, useEffect, useState } from "react";

import { useApi } from "./api";

export interface Picture {
  url: string;
  width: number;
  height: number;
}

/** Links that were already made, because most questions are about a page that is already open. */
const links = new Map<string, Promise<Picture>>();

/** The picture of one page, or nothing while `page` is null. */
export function usePicture(documentId: string, page: number | null) {
  const api = useApi();
  const path = `/documents/${documentId}/pages/${page}/image`;
  const [found, setFound] = useState<{ path: string; picture: Picture | null }>();
  const [times, setTimes] = useState(0);

  useEffect(() => {
    if (page === null) return;
    let left = false;
    const link = links.get(path) ?? api<Picture>(path);
    links.set(path, link);
    link.then(
      (picture) => !left && setFound({ path, picture }),
      () => {
        links.delete(path);
        if (!left) setFound({ path, picture: null });
      },
    );
    return () => {
      left = true;
    };
  }, [api, page, path, times]);

  // A link works for 15 minutes. After that a new one is made, but only once.
  const broken = useCallback(() => {
    links.delete(path);
    if (times > 0) return setFound({ path, picture: null });
    setTimes(times + 1);
  }, [path, times]);

  const now = found?.path === path ? found : undefined;
  const problem = now && !now.picture ? "The picture of this page couldn’t be loaded" : null;
  return { picture: now?.picture ?? null, problem, broken };
}
