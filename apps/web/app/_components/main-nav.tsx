"use client";

import Link from "next/link";

type MainNavProps = {
  current?:
    | "dashboard"
    | "jobs"
    | "matches"
    | "documents"
    | "applications"
    | "agent"
    | "communications"
    | "licensing"
    | "profile"
    | "settings";
};

const items = [
  { key: "dashboard", href: "/", label: "Dashboard" },
  { key: "jobs", href: "/jobs", label: "Empleos" },
  { key: "matches", href: "/matches", label: "Coincidencias" },
  { key: "documents", href: "/documents", label: "Documentos" },
  { key: "applications", href: "/applications", label: "Candidaturas" },
  { key: "agent", href: "/agent", label: "Agente" },
  { key: "communications", href: "/communications", label: "Comunicaciones" },
  { key: "licensing", href: "/licensing", label: "Licencia" },
  { key: "profile", href: "/#profile", label: "Perfil" },
  { key: "settings", href: "/settings", label: "Ajustes" },
] as const;

export function MainNav({ current }: MainNavProps) {
  return (
    <nav aria-label="Principal">
      {items.map((item) => (
        <Link
          key={item.key}
          href={item.href}
          aria-current={current === item.key ? "page" : undefined}
        >
          {item.label}
        </Link>
      ))}
    </nav>
  );
}
