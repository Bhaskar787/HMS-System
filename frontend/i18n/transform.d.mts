import type { Plugin } from "vite";
export function translateSource(code: string, file: string, onKey?: (key: string, file: string) => void): string | null;
export function translatable(id: string): boolean;
export default function translatePages(): Plugin;
