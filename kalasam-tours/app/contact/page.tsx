import type { Metadata } from "next";
import { EnquiryForm } from "./EnquiryForm";

export const metadata: Metadata = {
  title: "Plan Your Journey",
  description:
    "Share your South India travel dates, temple preferences, ceremony and assistance requirements with Kalasam Tours.",
};

export default function ContactPage() {
  return (
    <section id="plan" className="section contact-section">
      <div className="container contact-layout">
        <div className="contact-heading">
          <div className="eyebrow">Begin Your Journey</div>
          <h1>Tell us where your heart wants to go.</h1>
          <p>
            Share your travel plans and requirements. Your details will be
            prepared for WhatsApp or email; they are not sent until you choose
            to send them from your messaging or email app.
          </p>
        </div>
        <EnquiryForm />
      </div>
    </section>
  );
}
