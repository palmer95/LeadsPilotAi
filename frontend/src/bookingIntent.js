// Whole words only, so "Facebook" or "notebook" doesn't open the calendar.
const BOOKING_WORDS = /\b(book|booking|schedule|scheduling|appointments?)\b/i;

export function isBookingRequest(message) {
  return BOOKING_WORDS.test(message);
}
