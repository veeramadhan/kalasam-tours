"use client";

import { useState, type FormEvent } from "react";
import { createWhatsAppUrl } from "@/lib/whatsapp";

const EMAIL_ADDRESS = "hello@kalasamTours.com";

export function EnquiryForm() {
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setMessage(null);
    setError(null);

    const form = event.currentTarget;
    if (!form.checkValidity()) {
      form.reportValidity();
      setError("Please complete the required fields and check the phone details.");
      return;
    }

    const values = new FormData(form);
    const value = (name: string) => String(values.get(name) ?? "").trim();
    const phoneDigits = value("phone").replace(/\D/g, "");
    const requiredValues = [
      value("name"),
      value("country"),
      value("countryCode"),
      value("phone"),
      value("travellers"),
      value("date"),
      value("destination"),
      value("purpose"),
    ];

    if (requiredValues.some((requiredValue) => !requiredValue)) {
      setError("Please complete all required fields before preparing your enquiry.");
      return;
    }

    if (
      !/^\+[1-9]\d{0,2}$/.test(value("countryCode")) ||
      phoneDigits.length < 6 ||
      phoneDigits.length > 15
    ) {
      setError(
        "Enter a valid country calling code and a phone number with 6 to 15 digits.",
      );
      return;
    }

    setMessage(
      [
        "Hello Kalasam Tourism, I would like to enquire about a South India journey.",
        "",
        `Name: ${value("name")}`,
        `Country: ${value("country")}`,
        `WhatsApp: ${value("countryCode")} ${value("phone")}`,
        `Traveller count: ${value("travellers")}`,
        `Preferred date: ${value("date")}`,
        `Temple / destination: ${value("destination")}`,
        `Visit purpose: ${value("purpose")}`,
        `Pariharam / Special Pooja interest: ${value("pooja") || "Not specified"}`,
        `Family ceremony: ${value("ceremony") || "Not specified"}`,
        `Senior assistance: ${value("seniorAssistance") || "Not specified"}`,
        `Additional requirements: ${value("notes") || "None provided"}`,
      ].join("\n"),
    );
  }

  const emailHref = message
    ? `mailto:${EMAIL_ADDRESS}?subject=${encodeURIComponent("Kalasam Tours enquiry")}&body=${encodeURIComponent(message)}`
    : `mailto:${EMAIL_ADDRESS}?subject=${encodeURIComponent("Kalasam Tours enquiry")}`;

  return (
    <div className="enquiry-panel" id="enquiry">
      <form
        className="enquiry-form"
        onSubmit={handleSubmit}
        onInvalidCapture={() =>
          setError("Please complete the required fields and check the highlighted details.")
        }
        onChange={() => {
          setMessage(null);
          setError(null);
        }}
      >
        <div className="form-grid">
          <label className="form-field">
            <span>Name <span aria-hidden="true">*</span></span>
            <input autoComplete="name" name="name" required />
          </label>

          <label className="form-field">
            <span>Country <span aria-hidden="true">*</span></span>
            <input autoComplete="country-name" name="country" required />
          </label>

          <div className="form-field form-field--phone">
            <span>WhatsApp number <span aria-hidden="true">*</span></span>
            <div className="phone-fields">
              <label>
                <span className="sr-only">Country calling code</span>
                <input
                  aria-label="WhatsApp country calling code"
                  autoComplete="tel-country-code"
                  inputMode="tel"
                  name="countryCode"
                  pattern="[+][1-9][0-9]{0,2}"
                  placeholder="+91"
                  required
                  title="Enter a country calling code starting with +, such as +91."
                />
              </label>
              <label>
                <span className="sr-only">WhatsApp phone number</span>
                <input
                  aria-label="WhatsApp phone number"
                  autoComplete="tel-national"
                  inputMode="tel"
                  name="phone"
                  pattern="[0-9]{6,15}"
                  placeholder="Phone number"
                  required
                  title="Enter a phone number containing 6 to 15 digits."
                />
              </label>
            </div>
          </div>

          <label className="form-field">
            <span>Number of travellers <span aria-hidden="true">*</span></span>
            <input min="1" name="travellers" type="number" required />
          </label>

          <label className="form-field">
            <span>Preferred date <span aria-hidden="true">*</span></span>
            <input name="date" type="date" required />
          </label>

          <label className="form-field">
            <span>Temple / destination <span aria-hidden="true">*</span></span>
            <input name="destination" required />
          </label>

          <label className="form-field">
            <span>Visit purpose <span aria-hidden="true">*</span></span>
            <input name="purpose" required />
          </label>

          <label className="form-field">
            <span>Pariharam / Special Pooja interest</span>
            <select defaultValue="" name="pooja">
              <option value="">Select if applicable</option>
              <option value="Pariharam">Pariharam</option>
              <option value="Special Pooja">Special Pooja</option>
              <option value="Both">Both</option>
              <option value="Not sure yet">Not sure yet</option>
              <option value="None">None</option>
            </select>
          </label>

          <label className="form-field">
            <span>Family ceremony, if applicable</span>
            <input name="ceremony" />
          </label>

          <label className="form-field">
            <span>Senior assistance</span>
            <select defaultValue="" name="seniorAssistance">
              <option value="">Select an option</option>
              <option value="Yes">Yes</option>
              <option value="No">No</option>
              <option value="Please discuss">Please discuss</option>
            </select>
          </label>

          <label className="form-field form-field--wide">
            <span>Additional requirements</span>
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
              Your enquiry details are ready. Choose WhatsApp or email below.
              This website has not sent the enquiry; it will only be delivered
              if you send it from the app that opens.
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
            Prepare enquiry
          </button>
        )}

        <p className="form-note">
          Required fields are marked with *. No enquiry is sent until you
          confirm it in WhatsApp or your email app.
        </p>
      </form>
    </div>
  );
}
