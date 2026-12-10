import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ResolveFlow AI",
  description: "Retail support operations workspace",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
