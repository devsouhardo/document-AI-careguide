"use client";

import { useState } from "react";

import { setups } from "@/lib/agents";

/** How to connect each agent. With the new key in it, or a word that says where a key goes. */
export function Setup({ made }: { made: string | undefined }) {
  return (
    <section aria-labelledby="setup">
      <h2 id="setup">Set up your agent</h2>
      {!made && <p className="quiet">Make a key first. It then replaces YOUR_KEY here.</p>}
      {setups(made ?? "YOUR_KEY").map(({ agent, how, text }) => (
        <div key={agent}>
          <h3>{agent}</h3>
          <p>{how}</p>
          <pre>
            <code>{text}</code>
          </pre>
          <Copy key={text} what={agent} text={text} />
        </div>
      ))}
    </section>
  );
}

function Copy({ what, text }: { what: string; text: string }) {
  const [said, setSaid] = useState("");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setSaid("Copied");
    } catch {
      setSaid("It couldn’t be copied. Select the text instead");
    }
  };
  return (
    <p className="copy">
      <button type="button" className="plain" onClick={copy} aria-label={`Copy the setup for ${what}`}>
        Copy
      </button>
      <span role="status">{said}</span>
    </p>
  );
}
