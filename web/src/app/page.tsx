import { DocumentList } from "./documents/document-list";
import { Frame } from "./frame";

export default function Home() {
  return (
    <Frame>
      <h1>Your files</h1>
      <DocumentList />
    </Frame>
  );
}
