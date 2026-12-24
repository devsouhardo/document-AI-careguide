"use client";

import { cn } from "cn";
import { Check, ExternalLink, LoaderCircle } from "lucide-react";
import { type ReactNode, useEffect, useRef } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
import { type AgentId, AGENTS, type MadeKey, setupOf } from "@/lib/agents";

import { Copy } from "./copy";

const CODE =
  "m-0 block max-h-64 overflow-y-auto rounded-lg bg-muted px-3 py-2.5 font-mono text-[0.8125rem] leading-relaxed whitespace-pre-wrap wrap-anywhere";

export interface Made {
  key: MadeKey;
  agent: AgentId;
  /** Whether the command is on the clipboard already. Null when there is none. */
  isCopied: boolean | null;
}

/** The last steps with a new key. This is the only time that it can be seen. */
export function NewKey({
  made: { key, agent: id, isCopied },
  state,
  onLook,
  onClose,
}: {
  made: Made;
  /** `quiet` when it was given up to look for the first call. */
  state: "waiting" | "quiet" | "connected";
  onLook: () => void;
  onClose: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const agent = AGENTS.find((one) => one.id === id);
  if (!agent) return null;
  const { link, command, file, text } = setupOf(id, key.key);
  const isConnected = state === "connected";
  const byHand = (
    <div className="grid gap-3">
      <p className="m-0 text-[0.9375rem]">Add this to {file}.</p>
      <pre tabIndex={0} className={CODE}>
        <code>{text}</code>
      </pre>
      <Copy what="the file setup" text={text} />
      <p className="m-0 text-[0.8125rem] text-muted-foreground">
        The key alone: <code className="font-mono wrap-anywhere">{key.key}</code>
      </p>
    </div>
  );
  return (
    <section
      aria-labelledby="made"
      className="grid animate-enter gap-5 rounded-2xl bg-card p-5 shadow-sheet"
    >
      <div>
        <h2 id="made" ref={heading} tabIndex={-1} className="m-0 text-lg font-semibold wrap-anywhere outline-none">
          Finish connecting “{key.name}”
        </h2>
        <p className="mt-1 mb-0 text-sm text-muted-foreground">
          The key is shown only now. Whoever has it can read all your files here
          {key.access === "full" && ", and upload files and suggest corrections as your agent"}.
        </p>
      </div>
      <ol className="m-0 grid list-none gap-5 p-0">
        <Step isDone name="Key made" />
        <Step isDone={isConnected} name={link ? `Install it in ${agent.name}` : command ? "Paste this into a terminal" : "Give it to your agent"}>
          {link && (
            <div className="grid justify-items-start gap-2">
              <a href={link} className={buttonVariants()}>
                <ExternalLink aria-hidden="true" className="size-4" />
                Open {agent.name}
              </a>
              <p className="m-0 text-[0.8125rem] text-muted-foreground">
                {agent.then} Nothing opened? Press the button, or set it up by hand below.
              </p>
            </div>
          )}
          {command && (
            <div className="grid gap-2">
              <pre tabIndex={0} aria-label="The command" className={CODE}>
                <code>{command}</code>
              </pre>
              <Copy what="the command" text={command} isCopied={isCopied} />
              <p className="m-0 text-[0.8125rem] text-muted-foreground">{agent.then}</p>
            </div>
          )}
          {!link && !command && byHand}
        </Step>
        <Step isDone={isConnected} isBusy={state === "waiting"} name={isConnected ? "Connected" : "Wait for its first call"}>
          <p role="status" className="m-0 text-[0.9375rem] text-muted-foreground">
            {isConnected
              ? "It works. Ask it something, such as “Which of my invoices still need checking?”"
              : state === "waiting"
                ? "This page notices it by itself."
                : "Nothing has come yet."}
          </p>
          {state === "quiet" && (
            <Button variant="outline" size="sm" className="mt-2" onClick={onLook}>
              Look again
            </Button>
          )}
        </Step>
      </ol>
      {(link || command) && (
        <details className="group">
          <summary className="w-fit cursor-pointer rounded text-sm text-muted-foreground hover:text-foreground">
            Set it up by hand instead
          </summary>
          <div className="mt-3">{byHand}</div>
        </details>
      )}
      <Button variant={isConnected ? "default" : "outline"} className="justify-self-start" onClick={onClose}>
        {isConnected ? "Done" : "Hide the key and connect another"}
      </Button>
    </section>
  );
}

function Step({
  name,
  isDone,
  isBusy = false,
  children,
}: {
  name: string;
  isDone: boolean;
  isBusy?: boolean;
  children?: ReactNode;
}) {
  return (
    <li className="grid grid-cols-[1.5rem_minmax(0,1fr)] gap-x-3 gap-y-2">
      <span
        aria-hidden="true"
        className={cn(
          "grid size-6 place-items-center rounded-full",
          isDone ? "bg-success-fill/20 text-success" : "border-2 border-foreground/20",
          isBusy && "border-0",
        )}
      >
        {isDone ? <Check className="size-3.5" /> : isBusy && <LoaderCircle className="size-5 animate-spin" />}
      </span>
      <h3 className="m-0 text-[0.9375rem] leading-6 font-semibold">{name}</h3>
      {children && <div className="col-start-2">{children}</div>}
    </li>
  );
}
