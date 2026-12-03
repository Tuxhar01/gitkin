/// <reference types="vite/client" />

declare const __MODE__: string;

interface ImportMetaEnv {
  readonly VITE_APP_URL?: string;
  readonly VITE_BASE?: string;
}
