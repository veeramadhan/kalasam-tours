import type { Metadata } from "next";
import { Footer } from "@/components/layout/Footer";
import { Header } from "@/components/layout/Header";
import { WhatsAppButton } from "@/components/layout/WhatsAppButton";
import { SITE_URL } from "@/lib/site";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "Kalasam Tours | South India Spiritual DMC & Concierge",
    template: "%s | Kalasam Tours",
  },
  description:
    "Premium South India spiritual journeys, temple circuits and concierge coordination for families and travel partners.",
  metadataBase: new URL(SITE_URL),
  openGraph: {
    title: "Kalasam Tours | South India Spiritual DMC & Concierge",
    description:
      "Premium South India spiritual journeys, temple circuits and concierge coordination for families and travel partners.",
    type: "website",
    locale: "en_IN",
    siteName: "Kalasam Tours",
  },
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" data-scroll-behavior="smooth">
      <body>
        <Header />
        <main>{children}</main>
        <Footer />
        <WhatsAppButton />
      </body>
    </html>
  );
}
