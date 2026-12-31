import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import axios from "axios";
import App from "./App";
import { isBookingRequest } from "./bookingIntent";

jest.mock("axios", () => ({
  __esModule: true,
  default: { post: jest.fn(), get: jest.fn(), isAxiosError: () => true },
}));
let mockCloseCalendar;
jest.mock("./AppointmentBookingModal", () => ({
  __esModule: true,
  default: ({ onClose }) => {
    mockCloseCalendar = onClose;
    return <div>CALENDAR</div>;
  },
}));

const config = { business_name: "Test Co", welcome: "Hello.", faqs: [] };

beforeEach(() => {
  jest.clearAllMocks();
  window.localStorage.clear();
  Element.prototype.scrollTo = () => {};
  global.fetch = jest.fn(() =>
    Promise.resolve({ ok: true, json: () => Promise.resolve(config) }),
  );
});

async function openChat() {
  render(<App company="test" configUrl="" />);
  fireEvent.click(await screen.findByText("I agree, start chat"));
}

function send(text) {
  fireEvent.change(screen.getByLabelText("Type your message"), {
    target: { value: text },
  });
  fireEvent.click(screen.getByLabelText("Send message"));
}

test.each([
  ["book appointment", true],
  ["Can I schedule a call?", true],
  ["Do you have a Facebook page?", false],
  ["I run a notebook shop", false],
])("booking words: %s", (text, expected) => {
  expect(isBookingRequest(text)).toBe(expected);
});

test("a booking request opens the calendar", async () => {
  await openChat();
  send("book a call");
  expect(await screen.findByText("CALENDAR")).toBeInTheDocument();
  expect(axios.post).not.toHaveBeenCalled();
});

test("an answer that mentions scheduling goes to the chat, not the calendar", async () => {
  axios.post.mockResolvedValue({
    data: { response: "When suits you?", collecting_lead: true },
  });
  await openChat();
  send("I want the Pro plan");
  await screen.findByText(/When suits you/);
  send("schedule it for Friday");
  await waitFor(() => expect(axios.post).toHaveBeenCalledTimes(2));
  expect(screen.queryByText("CALENDAR")).toBeNull();
});

test("without a calendar the visitor's details are taken in the chat", async () => {
  axios.post.mockResolvedValue({ data: { response: "What is your name?" } });
  await openChat();
  send("book a call");
  await screen.findByText("CALENDAR");
  mockCloseCalendar("unavailable");
  await screen.findByText(/What is your name/);
  expect(screen.queryByText("CALENDAR")).toBeNull();
});

test("the rate limit message is shown to the visitor", async () => {
  axios.post.mockRejectedValue({
    response: { status: 429, data: { response: "Please wait a minute" } },
  });
  await openChat();
  send("hello");
  expect(await screen.findByText(/Please wait a minute/)).toBeInTheDocument();
});
