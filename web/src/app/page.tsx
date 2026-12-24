import { DocumentList } from "./documents/document-list";
import { Frame } from "./frame";

export default function Home() {
  return (
    <Frame width="list">
      <DocumentList />
    </Frame>
  );
}
