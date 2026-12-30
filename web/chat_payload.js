/* Build a UTF-8 byte-bounded chat request, dropping oldest history first. */
(() => {
  "use strict";
  const DEFAULT_MAX_JSON_BODY_BYTES = 128 * 1024;

  function buildChatPayload(message, history, responseLanguage, maxBytes = DEFAULT_MAX_JSON_BODY_BYTES) {
    const encoder = new TextEncoder();
    const retained = Array.isArray(history) ? history.slice() : [];
    const makeBody = () => JSON.stringify({
      message,
      history: retained,
      response_language: responseLanguage || "auto",
    });
    let body = makeBody();
    let bytes = encoder.encode(body).byteLength;
    while (bytes > maxBytes && retained.length) {
      retained.shift();
      body = makeBody();
      bytes = encoder.encode(body).byteLength;
    }
    if (bytes > maxBytes) {
      throw new RangeError("Chat message exceeds MAX_JSON_BODY_BYTES");
    }
    return { body, bytes, history: retained };
  }

  globalThis.buildChatPayload = buildChatPayload;
  if (typeof module !== "undefined" && module.exports) module.exports = buildChatPayload;
})();