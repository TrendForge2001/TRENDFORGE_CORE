import type { ReactNode } from "react";

export function Facts({ label, rows }: { label: string; rows: [string, ReactNode][] }) {
  return <table className="tf-facts" aria-label={label}><tbody>
    {rows.map(([key, value]) => <tr key={key}><th scope="row">{key}</th><td>{value ?? "—"}</td></tr>)}
  </tbody></table>;
}

function flatten(value: unknown, field: string): [string, ReactNode][] {
  if (value === null || value === undefined) return [[field, "—"]];
  if (typeof value === "boolean") return [[field, value ? "Yes" : "No"]];
  if (typeof value !== "object") return [[field, String(value)]];
  const entries = Object.entries(value);
  if (!entries.length) return [[field, "—"]];
  return entries.flatMap(([key, child]) =>
    flatten(child, field ? `${field} / ${key.replaceAll("_", " ")}` : key.replaceAll("_", " ")),
  );
}

export function DataTable({ label, value }: { label: string; value: unknown }) {
  return <Facts label={label} rows={flatten(value, "")} />;
}
