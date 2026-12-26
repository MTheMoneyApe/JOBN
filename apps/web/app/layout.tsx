import type { Metadata } from "next";
import type { ReactNode } from "react";

import { AppPreferencesProvider } from "./_components/app-preferences-provider";
import { AppShell } from "./_components/app-shell";
import "./globals.css";

export const metadata: Metadata = {
  title: "JOBN — Tu espacio profesional local",
  description: "Perfil profesional local y cifrado para JOBN",
};

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="es" data-theme="dark">
      <body>
        <AppPreferencesProvider>
          <AppShell>{children}</AppShell>
        </AppPreferencesProvider>
      </body>
    </html>
  );
}
