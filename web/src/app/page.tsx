import { ApiStatus } from "./api-status";

export default function Home() {
  return (
    <main>
      <h1>Careguide</h1>
      <p>Upload invoices and check only what couldn&apos;t be confirmed.</p>
      <ApiStatus />
    </main>
  );
}
