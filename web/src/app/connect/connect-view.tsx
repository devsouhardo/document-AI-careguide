"use client";

import { cn } from "cn";
import { Check, Eye, KeyRound, ShieldCheck, Upload } from "lucide-react";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  type AccessKey,
  type AccessKeys,
  type AgentCall,
  type AgentId,
  agentOf,
  AGENTS,
  type MadeKey,
  OUTCOMES,
  setupOf,
} from "@/lib/agents";
import { sayWhy, useApi } from "@/lib/api";
import { moment } from "@/lib/documents";
import { useLoaded } from "@/lib/use-loaded";
import { usePolled } from "@/lib/use-polled";

import { AgentIcon } from "./agent-icon";
import { copied } from "./copy";
import { type Made, NewKey } from "./new-key";

const LOOK_MS = 3000;
/** Each look keeps the database awake, so a page that is left open stops at some point. */
const LOOKS = 200;

const WAYS = { link: "One click", command: "One command", hand: "By hand" };

const ACCESS = [
  { value: "read_only", name: "Read only", what: "Search, read and compare your files", Sign: Eye },
  {
    value: "full",
    name: "Full",
    what: "Also upload files and suggest corrections. You decide about each one",
    Sign: Upload,
  },
];

export function ConnectView() {
  const api = useApi();
  const [made, setMade] = useState<Made | null>(null);
  const looks = useRef(0);
  const waitsFor = made?.key.id;
  const newsIn = useCallback(
    ({ keys }: AccessKeys) => {
      const key = keys.find((one) => one.id === waitsFor);
      return key && !key.last_used_at && looks.current++ < LOOKS ? LOOK_MS : null;
    },
    [waitsFor],
  );
  const { data, problem: noKeys, reload } = usePolled<AccessKeys>("/agent-keys", newsIn);
  const calls = useLoaded<AgentCall[]>("/agent-calls");
  const [chosen, setChosen] = useState<AgentId>("claude-code");
  const [named, setNamed] = useState<string | null>(null);
  const [isQuiet, setIsQuiet] = useState(false);
  const [said, setSaid] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const list = useRef<HTMLHeadingElement>(null);
  const top = useRef<HTMLHeadingElement>(null);
  const here = useRef<AbortController>(null);
  useEffect(() => {
    const control = new AbortController();
    here.current = control;
    return () => control.abort();
  }, []);

  const keys = data?.keys ?? [];
  const isConnected = Boolean(keys.find((key) => key.id === waitsFor)?.last_used_at);
  const reloadCalls = calls.reload;
  useEffect(() => {
    if (isConnected) reloadCalls();
  }, [isConnected, reloadCalls]);
  useEffect(() => {
    if (!waitsFor || isConnected || isQuiet) return;
    const timer = setTimeout(() => setIsQuiet(true), LOOKS * LOOK_MS);
    return () => clearTimeout(timer);
  }, [waitsFor, isConnected, isQuiet]);

  const agent = AGENTS.find(({ id }) => id === chosen) ?? AGENTS[0]!;
  const earlier = keys.filter((key) => agentOf(key)?.id === chosen).length;
  const base = chosen === "other" ? "My agent" : agent.name;
  const name = named ?? (earlier > 0 ? `${base} ${earlier + 1}` : base);

  const attempt = async (work: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    setProblem(null);
    setSaid("");
    try {
      await work();
      reload();
    } catch (error) {
      setProblem(sayWhy(error));
    } finally {
      setBusy(false);
    }
  };
  const connect = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const { access } = Object.fromEntries(new FormData(event.currentTarget));
    void attempt(async () => {
      const body = JSON.stringify({ name, access });
      // A request can wait up to a minute for its turn. Without this, somebody who left by then
      // would get a key that nobody ever saw. A cancellation does go on.
      const signal = here.current?.signal;
      const key = await api<MadeKey>("/agent-keys", { method: "POST", body, signal });
      const { link, command } = setupOf(chosen, key.key);
      const isCopied = command ? await copied(command) : null;
      looks.current = 0;
      setIsQuiet(false);
      setNamed(null);
      setMade({ key, agent: chosen, isCopied });
      // The program itself asks before it installs anything.
      if (link) window.location.href = link;
    });
  };
  const cancel = ({ id, name }: AccessKey) =>
    attempt(async () => {
      await api(`/agent-keys/${id}`, { method: "DELETE" });
      if (waitsFor === id) setMade(null);
      setSaid(`“${name}” is cancelled and no longer works`);
      // The button that had the focus is about to go.
      list.current?.focus();
    });

  return (
    <div className="grid gap-8">
      <div>
        <h1 ref={top} tabIndex={-1} className="m-0 text-3xl tracking-tighter outline-none sm:text-4xl">
          Connect an agent
        </h1>
        <p className="mt-2 mb-0 max-w-2xl text-muted-foreground">
          Let your AI agent search and compare your files for you. It sees what you see, with what
          still has to be checked.
        </p>
      </div>
      <div className="grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_21rem]">
        {made ? (
          <NewKey
            key={made.key.id}
            made={made}
            state={isConnected ? "connected" : isQuiet ? "quiet" : "waiting"}
            onLook={() => {
              looks.current = 0;
              setIsQuiet(false);
              reload();
            }}
            onClose={() => {
              setMade(null);
              top.current?.focus();
            }}
          />
        ) : (
          <form onSubmit={connect} className="grid gap-6">
            <fieldset className="m-0 min-w-0 border-0 p-0">
              <legend className="mb-3 p-0 font-semibold">Which agent do you use?</legend>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                {AGENTS.map(({ id, name, way }) => {
                  const isOn = keys.some((key) => key.last_used_at && agentOf(key)?.id === id);
                  return (
                    <label key={id} className={CARD}>
                      <input
                        type="radio"
                        name="agent"
                        value={id}
                        checked={chosen === id}
                        onChange={() => setChosen(id)}
                        className="sr-only"
                      />
                      <AgentIcon mark={id} className="size-8" />
                      <span>
                        <span className="block text-[0.9375rem] font-medium">{name}</span>
                        <span className="flex items-center gap-1 text-[0.8125rem] text-muted-foreground">
                          {isOn && <Check aria-hidden="true" className="size-3.5 text-success" />}
                          {isOn ? "Connected" : WAYS[way]}
                        </span>
                      </span>
                    </label>
                  );
                })}
              </div>
            </fieldset>
            <fieldset className="m-0 min-w-0 border-0 p-0">
              <legend className="mb-3 p-0 font-semibold">What may it do?</legend>
              <div className="grid gap-3 sm:grid-cols-2">
                {ACCESS.map(({ value, name, what, Sign }, index) => (
                  <label key={value} className={cn(CARD, "flex-row items-start gap-3")}>
                    <input
                      type="radio"
                      name="access"
                      value={value}
                      defaultChecked={index === 0}
                      className="sr-only"
                    />
                    <Sign aria-hidden="true" className="mt-0.5 size-5 flex-none text-muted-foreground" />
                    <span>
                      <span className="block text-[0.9375rem] font-medium">{name}</span>
                      <span className="block text-[0.8125rem] text-muted-foreground">{what}</span>
                    </span>
                  </label>
                ))}
              </div>
              <p className="mt-3 mb-0 flex gap-2 text-[0.8125rem] text-muted-foreground">
                <ShieldCheck aria-hidden="true" className="mt-0.5 size-4 flex-none text-success" />
                It can never approve or change a value, or delete anything. A comparison it makes is
                saved, as yours are.
              </p>
            </fieldset>
            <div className="grid gap-4 sm:flex sm:items-end">
              <label className="grid gap-1.5 text-[0.8125rem] text-muted-foreground sm:w-64">
                Name of the key
                <input
                  required
                  maxLength={60}
                  value={name}
                  onChange={(event) => setNamed(event.target.value)}
                  className="h-12 rounded-xl border border-[var(--edge)] bg-card px-3 text-base text-foreground"
                />
              </label>
              {/* Not `disabled`, which would lose the focus. */}
              <Button type="submit" size="lg" aria-disabled={busy}>
                <AgentIcon mark={chosen} className="size-5" />
                {chosen === "other" ? "Make a key" : `Connect ${agent.name}`}
              </Button>
            </div>
            <p className="-mt-3 mb-0 text-[0.8125rem] text-muted-foreground">
              {agent.way === "link"
                ? `Makes a key and opens ${agent.name}, which asks before it installs.`
                : agent.way === "command"
                  ? "Makes a key and copies one command, ready to paste into a terminal."
                  : "Makes a key and shows the settings for it."}
            </p>
            {problem && (
              <p role="alert" className="m-0 text-destructive">
                {problem}
              </p>
            )}
          </form>
        )}

        <section aria-labelledby="keys" className="min-w-0 rounded-2xl bg-card p-5 shadow-sheet">
          <h2 id="keys" ref={list} tabIndex={-1} className="m-0 text-base font-semibold outline-none">
            Your keys
          </h2>
          <p role="status" className="m-0 text-[0.8125rem] wrap-anywhere text-muted-foreground empty:hidden">
            {said}
          </p>
          {made && problem && <p role="alert">{problem}</p>}
          {noKeys && <p role="alert">{noKeys}</p>}
          {data && keys.length === 0 && (
            <p className="mt-2 mb-0 text-sm text-muted-foreground">None yet.</p>
          )}
          {keys.length > 0 && (
            <>
              <ul className="m-0 mt-3 grid list-none grid-cols-1 gap-1 p-0">
                {keys.map((key) => (
                  <Key key={key.id} of={key} busy={busy} onCancel={() => cancel(key)} />
                ))}
              </ul>
              <p className="mt-3 mb-0 text-[0.8125rem] text-muted-foreground">
                Cancelling a key also takes away what its agent suggested and you haven&apos;t
                accepted.
              </p>
            </>
          )}
        </section>
      </div>

      <section aria-labelledby="calls">
        <h2 id="calls" className="m-0 text-base font-semibold">
          Recent calls
        </h2>
        {calls.problem && <p role="alert">{calls.problem}</p>}
        {calls.data?.length === 0 && (
          <p className="mt-1 mb-0 text-sm text-muted-foreground">No agent has asked anything yet.</p>
        )}
        {calls.data && calls.data.length > 0 && <Calls calls={calls.data} />}
      </section>
    </div>
  );
}

/** A choice that is a whole card. The ring is what says which one is taken. */
const CARD =
  "relative flex cursor-pointer flex-col gap-3 rounded-xl border border-border bg-card p-4 transition-colors duration-150 hover:border-foreground/40 has-checked:border-foreground has-checked:ring-1 has-checked:ring-foreground has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring";

function Key({
  of: key,
  busy,
  onCancel,
}: {
  of: AccessKey;
  busy: boolean;
  onCancel: () => void;
}) {
  const agent = agentOf(key);
  return (
    <li className="flex items-center gap-3 py-1.5">
      <span aria-hidden="true" className="grid size-9 flex-none place-items-center rounded-lg bg-muted">
        {agent ? <AgentIcon mark={agent.id} className="size-5" /> : <KeyRound className="size-4" />}
      </span>
      <span className="min-w-0 flex-1 text-[0.8125rem] leading-snug">
        <span className="block truncate text-sm font-medium" title={key.name}>
          {key.name}
        </span>
        <span className="text-muted-foreground">
          {key.access === "full" ? "Full" : "Read only"}.{" "}
          {key.last_used_at ? `Last used ${moment(key.last_used_at)}` : "Never used"}
        </span>
      </span>
      <Button
        variant="outline"
        size="sm"
        aria-disabled={busy}
        aria-label={`Cancel key “${key.name}”`}
        onClick={onCancel}
      >
        Cancel
      </Button>
    </li>
  );
}

const CELL = "border-b border-border py-2 pr-3 text-left align-top font-normal wrap-anywhere";

function Calls({ calls }: { calls: AgentCall[] }) {
  return (
    <>
      <p className="mt-1 mb-2 text-sm text-muted-foreground">
        The latest 50. What was asked isn&apos;t kept.
      </p>
      <table className="w-full border-collapse text-sm">
        <thead className="text-muted-foreground">
          <tr>
            {["When", "Key", "Tool", "Result"].map((name) => (
              <th key={name} scope="col" className={CELL}>
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {calls.map((call, index) => (
            <tr key={index}>
              <td className={cn(CELL, "text-muted-foreground")}>{moment(call.at)}</td>
              <td className={CELL}>{call.key_name}</td>
              <td className={CELL}>{call.tool.replaceAll("_", " ")}</td>
              <td className={cn(CELL, call.outcome !== "ok" && "text-destructive")}>
                {OUTCOMES[call.outcome]}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
