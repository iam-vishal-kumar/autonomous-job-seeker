import next from "eslint-config-next/core-web-vitals";
import typescript from "eslint-config-next/typescript";

const config = [
  ...next,
  ...typescript,
  { ignores: [".next/**", "src/lib/api-schema.d.ts", "src/components/ui/**", "playwright-report/**", "test-results/**"] },
];
export default config;
