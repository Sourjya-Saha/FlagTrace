import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Atelier Store | E-Commerce Storefront & Checkout",
  description: "Full-stack e-commerce storefront and checkout powered by Flagsmith feature flags",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="bg-[#f5f5f5]">
      <body className="min-h-screen bg-[#f5f5f5] text-[#292524] antialiased selection:bg-[#292524] selection:text-white">
        {children}
      </body>
    </html>
  );
}
