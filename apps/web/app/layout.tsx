import "./globals.css";

export const metadata = {
  title: "Configura tu perfil | JOBN",
  description: "Perfil profesional local y cifrado para JOBN",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="es"><body>{children}</body></html>;
}
