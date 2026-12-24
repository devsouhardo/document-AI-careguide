import { Frame } from "../frame";
import { ConnectView } from "./connect-view";

/** Where a person lets an agent ask about their files, and takes that back. */
export default function ConnectPage() {
  return (
    <Frame>
      <h1>Connect an agent</h1>
      <ConnectView />
    </Frame>
  );
}
