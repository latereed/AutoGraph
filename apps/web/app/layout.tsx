import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AutoGraph Workbench",
  description: "Evidence-grounded scientific figure workspace",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
