"use client";

import { useState, type FormEvent } from "react";
import { createWhatsAppUrl } from "@/lib/whatsapp";

const EMAIL_ADDRESS = "hello@kalasamTours.com";

export function PartnerEnquiryForm() {
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    const form = event.currentTarget;
    if (!form.checkValidity()) {
      form.reportValidity();
      return;
    }

    const values = new FormData(form);
    const value = (name: string) => String(values.get(name) ?? "").trim();
    if (
      !value("name") ||
      !value("company") ||
      !value("country") ||
      !value("email") ||
      !value("interest")
    ) {
      setError("Please complete all required fields before preparing the enquiry.");
      return;
    }

    setMessage(
      [
        "Hello Kalasam Tourism, I would like to discuss a travel partnership.",
        "",
        `Contact name: ${value("name")}`,
        `Company / organisation: ${value("company")}`,
        `Country: ${value("country")}`,
        `Business email: ${value("email")}`,
        `Partnership interest: ${value("interest")}`,
        `Additional information: ${value("notes") || "None provided"}`,
      ].join("\n"),
    );
  }

  const emailHref = message
    ? `mailto:${EMAIL_ADDRESS}?subject=${encodeURIComponent("Kalasam Tours partner enquiry")}&body=${encodeURIComponent(message)}`
    : `mailto:${EMAIL_ADDRESS}?subject=${encodeURIComponent("Kalasam Tours partner enquiry")}`;

  return (
    <div className="enquiry-panel" id="partner-enquiry">
      <h2>Partner enquiry</h2>
      <p className="form-note">
        Share your details to prepare a message. The website does not submit it
        automatically.
      </p>
      <form
        className="enquiry-form"
        onSubmit={handleSubmit}
        onInvalidCapture={() => {
          setMessage(null);
          setError("Please complete all required fields.");
        }}
        onChange={() => {
          setMessage(null);
          setError(null);
        }}
      >
        <div className="form-grid">
          <label className="form-field">
            <span>Contact name <span aria-hidden="true">*</span></span>
            <input autoComplete="name" name="name" required />
          </label>
          <label className="form-field">
            <span>Company / organisation <span aria-hidden="true">*</span></span>
            <input autoComplete="organization" name="company" required />
          </label>
          <label className="form-field">
            <span>Country <span aria-hidden="true">*</span></span>
            <input autoComplete="country-name" name="country" required />
          </label>
          <label className="form-field">
            <span>Business email <span aria-hidden="true">*</span></span>
            <input autoComplete="email" name="email" type="email" required />
          </label>
          <label className="form-field form-field--wide">
            <span>Partnership interest <span aria-hidden="true">*</span></span>
            <select defaultValue="" name="interest" required>
              <option value="">Select an enquiry type</option>
              <option value="Ground-handling services">Ground-handling services</option>
              <option value="Net-rate enquiry">Net-rate enquiry</option>
              <option value="Itinerary coordination">Itinerary coordination</option>
              <option value="Other partnership discussion">Other partnership discussion</option>
            </select>
          </label>
          <label className="form-field form-field--wide">
            <span>Additional information</span>
            <textarea name="notes" rows={4} />
          </label>
        </div>
        {error && (
          <p className="form-feedback form-feedback--error" role="alert">
            {error}
          </p>
        )}
        {message ? (
          <div className="form-result" role="status">
            <p>
              Your details are ready. The enquiry is not sent until you send it
              from WhatsApp or your email app.
            </p>
            <div className="form-result__actions">
              <a
                className="button button-gold"
                href={createWhatsAppUrl(message)}
                target="_blank"
                rel="noopener noreferrer"
              >
                Continue to WhatsApp
              </a>
              <a className="button button-email" href={emailHref}>
                Open prefilled email
              </a>
            </div>
          </div>
        ) : (
          <button className="button button-gold form-submit" type="submit">
            Prepare partner enquiry
          </button>
        )}
      </form>
    </div>
  );
}
