"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";

import { type AccessKey, type AccessKeys, type AgentCall, type MadeKey, OUTCOMES } from "@/lib/agents";
import { sayWhy, useApi } from "@/lib/api";
import { moment } from "@/lib/documents";
import { useLoaded } from "@/lib/use-loaded";

import { Setup } from "./setup";

export function ConnectView() {
  const api = useApi();
  const keys = useLoaded<AccessKeys>("/agent-keys");
  const calls = useLoaded<AgentCall[]>("/agent-calls");
  const [made, setMade] = useState<MadeKey | null>(null);
  const [said, setSaid] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const list = useRef<HTMLHeadingElement>(null);
  const here = useRef<AbortController>(null);
  useEffect(() => {
    const control = new AbortController();
    here.current = control;
    return () => control.abort();
  }, []);

  const attempt = async (work: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    setProblem(null);
    setSaid("");
    try {
      await work();
      keys.reload();
    } catch (error) {
      setProblem(sayWhy(error));
    } finally {
      setBusy(false);
    }
  };
  const make = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    const { name, access } = Object.fromEntries(new FormData(form));
    void attempt(async () => {
      const body = JSON.stringify({ name, access });
      // A request can wait up to a minute for its turn. Without this, somebody who left by then
      // would get a key that nobody ever saw. A cancellation does go on.
      const signal = here.current?.signal;
      setMade(await api<MadeKey>("/agent-keys", { method: "POST", body, signal }));
      form.reset();
    });
  };
  const cancel = ({ id, name }: AccessKey) =>
    attempt(async () => {
      await api(`/agent-keys/${id}`, { method: "DELETE" });
      if (made?.id === id) setMade(null);
      setSaid(`“${name}” is cancelled and no longer works`);
      // The button that had the focus is about to go.
      list.current?.focus();
    });

  return (
    <div className="connect">
      <p>
        Let an agent such as Claude Code or Cursor search and compare your files. It sees what you
        see, with what still has to be checked. It can&apos;t approve or change a value, or delete
        anything. A comparison it makes is saved, as yours are.
      </p>
      <form onSubmit={make}>
        <label>
          Name of the key
          <input name="name" required maxLength={60} placeholder="Such as: Claude Code on my laptop" />
        </label>
        <fieldset>
          <legend>What it may do</legend>
          <label>
            <input type="radio" name="access" value="read_only" defaultChecked /> Read only
          </label>
          <label>
            <input type="radio" name="access" value="full" /> Full. It can also upload files and
            suggest corrections. You decide about each suggestion when you check the file
          </label>
        </fieldset>
        {/* Not `disabled`, which would lose the focus. */}
        <button type="submit" aria-disabled={busy}>
          Make a key
        </button>
      </form>
      {problem && <p role="alert">{problem}</p>}
      {made && <NewKey key={made.id} made={made} />}
      <Setup made={made?.key} />

      <section aria-labelledby="keys">
        <h2 id="keys" ref={list} tabIndex={-1}>
          Your keys
        </h2>
        <p role="status">{said}</p>
        <p className="quiet">
          Cancelling a key also takes away what its agent suggested and you haven&apos;t accepted.
        </p>
        {keys.problem && <p role="alert">{keys.problem}</p>}
        {keys.data?.keys.length === 0 && <p className="quiet">None yet.</p>}
        <ul className="files">
          {keys.data?.keys.map((key) => (
            <li key={key.id}>
              <span className="name" title={key.name}>
                {key.name}
              </span>
              <span className="state">
                {key.access === "full" ? "Full" : "Read only"}.{" "}
                {key.last_used_at ? `Last used ${moment(key.last_used_at)}` : "Never used"}
              </span>
              <button
                type="button"
                aria-disabled={busy}
                aria-label={`Cancel key “${key.name}”`}
                onClick={() => cancel(key)}
              >
                Cancel key
              </button>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="calls">
        <h2 id="calls">Recent calls</h2>
        {calls.problem && <p role="alert">{calls.problem}</p>}
        {calls.data?.length === 0 && <p className="quiet">No agent has asked anything yet.</p>}
        {calls.data && calls.data.length > 0 && (
          <>
            <p className="quiet">The latest 50. What was asked isn&apos;t kept.</p>
            <table className="calls">
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">Key</th>
                  <th scope="col">Tool</th>
                  <th scope="col">Result</th>
                </tr>
              </thead>
              <tbody>
                {calls.data.map((call, index) => (
                  <tr key={index}>
                    <td>{moment(call.at)}</td>
                    <td>{call.key_name}</td>
                    <td>{call.tool.replaceAll("_", " ")}</td>
                    <td>{OUTCOMES[call.outcome]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </section>
    </div>
  );
}

/** The only time the key is there to see. */
function NewKey({ made }: { made: MadeKey }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <section className="notice" aria-labelledby="made">
      <h2 id="made" ref={heading} tabIndex={-1}>
        Copy the key for “{made.name}” now
      </h2>
      <p>It isn&apos;t shown again. The setup below already has it in it.</p>
      <p>
        <code>{made.key}</code>
      </p>
      <p className="quiet">
        Whoever has it can read all your files here
        {made.access === "full" && ", and upload files and suggest corrections as your agent"}. Keep it out of shared projects, and cancel it
        when you no longer need it.
      </p>
    </section>
  );
}
