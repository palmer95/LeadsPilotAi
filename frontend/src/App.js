// src/App.js
import React, { useState, useEffect, useRef } from "react";
import axios from "axios";
import AppointmentBookingModal from "./AppointmentBookingModal";
import { isBookingRequest } from "./bookingIntent";
import "./App.css";

const API_BASE_URL = "https://leadspilotai-backend-production.up.railway.app";
const LEADSPILOT_PRIVACY_URL = "https://www.leadspilotai.com/privacy";

// Bump this whenever the consent notice text changes in a meaningful way, so
// returning visitors are shown (and accept) the new notice.
const CONSENT_VERSION = "2026-11-09";
const consentStorageKey = (company) => `lp_chat_consent:${company}`;

// Returns the stored consent record if it matches the current notice version.
// Storage can be blocked (private mode, sandboxed iframes), so fail closed.
function readStoredConsent(company) {
  try {
    const raw = window.localStorage.getItem(consentStorageKey(company));
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return parsed?.version === CONSENT_VERSION ? parsed : null;
  } catch {
    return null;
  }
}

function storeConsent(company, record) {
  try {
    window.localStorage.setItem(
      consentStorageKey(company),
      JSON.stringify(record),
    );
  } catch {
    // Consent still applies for this page view; it just won't be remembered.
  }
}

const welcomeMessage = (config) =>
  `Hi, I'm Clyde, ${config.business_name}'s AI assistant. ${config.welcome} Type 'book' to schedule an appointment!`;

export default function App({ company, configUrl }) {
  const [config, setConfig] = useState(null);
  const [consent, setConsent] = useState(() => readStoredConsent(company));
  const [query, setQuery] = useState("");
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [showBookingModal, setShowBookingModal] = useState(false);
  const chatBoxRef = useRef(null);
  // True while the backend is part-way through collecting a lead's details.
  const collectingLeadRef = useRef(false);
  const sessionIdRef = useRef(
    `${Date.now()}-${Math.random().toString(36).slice(2)}`,
  );

  // Load client config JSON
  useEffect(() => {
    if (!company) return;
    (async () => {
      try {
        const res = await fetch(`${configUrl}/client-configs/${company}.json`);
        if (!res.ok) throw new Error(res.statusText);
        setConfig(await res.json());
      } catch (err) {
        console.error("Failed to load client config:", err);
      }
    })();
  }, [company, configUrl]);

  // Seed welcome message
  useEffect(() => {
    if (!config) return;
    setMessages([{ user: "", bot: welcomeMessage(config) }]);
  }, [config]);

  // Auto-scroll
  useEffect(() => {
    chatBoxRef.current?.scrollTo({
      top: chatBoxRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [messages]);

  // Core send logic
  const sendMessage = async (msg, { skipCalendar = false } = {}) => {
    if (!msg.trim() || !config || !consent) return;
    setMessages((m) => [...m, { user: msg, bot: "…" }]);
    setLoading(true);

    try {
      // Open the calendar, unless this is an answer to one of Clyde's questions
      // (e.g. "schedule it for Friday").
      if (!skipCalendar && !collectingLeadRef.current && isBookingRequest(msg)) {
        setShowBookingModal(true);
        setMessages((m) => {
          const last = m[m.length - 1];
          last.bot =
            "I have opened our booking system to the left once you select a time confirmation emails will be sent to you and our team. Then you can return talking to me regularly. 😄";
          return [...m.slice(0, -1), last];
        });
        setLoading(false);
        return;
      }

      const res = await axios.post(`${API_BASE_URL}/api/chat`, {
        query: msg,
        company,
        session_id: sessionIdRef.current,
        consent,
      });
      collectingLeadRef.current = Boolean(res.data.collecting_lead);
      setMessages((m) => {
        const last = m[m.length - 1];
        last.bot = res.data.response;
        return [...m.slice(0, -1), last];
      });
    } catch (err) {
      console.error("Chat error:", err);
      setMessages((m) => {
        const last = m[m.length - 1];
        // Set when the visitor is sending messages too quickly.
        last.bot = err.response?.data?.response || "Something went wrong!";
        return [...m.slice(0, -1), last];
      });
    } finally {
      setLoading(false);
    }
  };

  // Form submit
  const handleSubmit = (e) => {
    e.preventDefault();
    sendMessage(query);
    setQuery("");
  };

  // FAQ click
  const handleFAQClick = (faq) => {
    sendMessage(faq);
  };

  // Booking button click
  const handleBookClick = () => {
    sendMessage("book appointment");
  };

  // Reset chat
  const handleReset = async () => {
    setMessages([]);
    setQuery("");
    setShowBookingModal(false);
    collectingLeadRef.current = false;
    try {
      await axios.post(`${API_BASE_URL}/api/reset`, {
        session_id: sessionIdRef.current,
        company,
      });
    } catch (err) {
      console.error("Reset failed:", err);
    }
    setTimeout(() => setMessages([{ user: "", bot: welcomeMessage(config) }]), 200);
  };

  // Visitor accepts the recording notice
  const handleAcceptConsent = () => {
    const record = {
      version: CONSENT_VERSION,
      accepted_at: new Date().toISOString(),
    };
    storeConsent(company, record);
    setConsent(record);
  };

  // Modal close
  const handleModalClose = (status) => {
    setShowBookingModal(false);
    if (status === "unavailable") {
      // No calendar to show, so take the visitor's details in the chat instead.
      sendMessage("I'd like to book", { skipCalendar: true });
    }
    if (status === "success") {
      setMessages((m) => [
        ...m,
        {
          user: "",
          bot: "Your appointment has been booked! Check your email for confirmation.",
        },
      ]);
    }
  };

  if (!config) {
    return <div className="chat-container">Loading…</div>;
  }

  // Shown before any message can be sent, so no conversation is recorded or
  // sent to AI providers until the visitor has agreed.
  if (!consent) {
    const businessName = config.business_name;
    return (
      <div className="chat-container">
        <h2 className="chat-header">{businessName} Chat</h2>
        <div className="chat-consent" role="dialog" aria-labelledby="chat-consent-title">
          <h3 id="chat-consent-title" className="chat-consent-title">
            Before we start
          </h3>
          <p>
            You&apos;ll be chatting with <strong>Clyde, an AI assistant</strong>,
            not a person.
          </p>
          <p>
            This chat is <strong>recorded and stored</strong> by LeadsPilotAI on
            behalf of {businessName}, and your messages are processed by our AI
            provider (OpenAI) to generate replies. {businessName} can review the
            conversation and any contact details you share, to follow up with you.
          </p>
          <p>Please don&apos;t share sensitive information like passwords, card numbers, or health details.</p>
          <p className="chat-consent-links">
            {config.privacy_policy_url && (
              <>
                <a
                  href={config.privacy_policy_url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {businessName} Privacy Policy
                </a>
                {" · "}
              </>
            )}
            <a
              href={LEADSPILOT_PRIVACY_URL}
              target="_blank"
              rel="noopener noreferrer"
            >
              LeadsPilotAI Privacy Policy
            </a>
          </p>
          <button
            type="button"
            className="chat-consent-accept"
            onClick={handleAcceptConsent}
          >
            I agree, start chat
          </button>
          <p className="chat-consent-fineprint">
            By selecting &quot;I agree, start chat&quot;, you consent to this chat being
            recorded and processed as described above. If you don&apos;t agree,
            just close this window.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="chat-container">
      <h2 className="chat-header">{config.business_name} Chat</h2>

      <div className="chat-box" ref={chatBoxRef} aria-live="polite">
        {messages.map((m, i) => (
          <div key={i} className="message-pair">
            {m.user && (
              <div className="user-msg">
                <span className="message-label">You:</span> {m.user}
              </div>
            )}
            {m.bot && (
              <div className="bot-msg">
                <span className="message-label">Clyde:</span> {m.bot}
              </div>
            )}
          </div>
        ))}

        {loading && (
          <div className="loading">
            Clyde is typing<span className="loading-dots">...</span>
          </div>
        )}

        {messages.length === 1 && (
          <>
            <div className="faq-divider">Options:</div>
            <div className="faq-buttons">
              {config.faqs.map((q, idx) => (
                <button
                  key={idx}
                  onClick={() => handleFAQClick(q)}
                  className="faq-button"
                  disabled={loading}
                  aria-label={`Ask: ${q}`}
                >
                  {q}
                </button>
              ))}
              <button
                onClick={handleBookClick}
                className="faq-button"
                disabled={loading}
                aria-label="Book an appointment"
              >
                Book a phone call
              </button>
            </div>
          </>
        )}
      </div>

      <form onSubmit={handleSubmit} className="chat-form">
        <input
          className="chat-input"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Ask something…"
          disabled={loading}
          aria-label="Type your message"
        />

        <div className="chat-form-buttons">
          <button
            type="button"
            onClick={handleReset}
            disabled={loading}
            aria-label="Reset chat"
          >
            Reset Chat
          </button>
          <button
            type="submit"
            disabled={!query.trim() || loading}
            aria-label="Send message"
          >
            Send
          </button>
        </div>

        <div className="branding">
          <a
            href="https://www.leadspilotai.com/"
            target="_blank"
            rel="noopener noreferrer"
            className="branding-link"
          >
            Powered by LeadsPilotAI
          </a>
          {" · AI assistant · Chats are recorded · "}
          <a
            href={config.privacy_policy_url || LEADSPILOT_PRIVACY_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="branding-link"
          >
            Privacy
          </a>
        </div>
      </form>

      {showBookingModal && (
        <AppointmentBookingModal onClose={handleModalClose} company={company} />
      )}
    </div>
  );
}
