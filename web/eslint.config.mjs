import coreWebVitals from "eslint-config-next/core-web-vitals";
import typescript from "eslint-config-next/typescript";

const config = [
  { ignores: [".next/", ".next-e2e/", "out/", ".wrangler/", "e2e/report/", "e2e/results/", "next-env.d.ts"] },
  ...coreWebVitals,
  ...typescript,
];

export default config;
