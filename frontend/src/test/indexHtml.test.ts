import { describe, expect, it } from "vitest";

import html from "../../index.html?raw";
import { injectCsp } from "../lib/csp";

describe("index.html", () => {
  it("has a real title, a favicon, a description and no referrer", () => {
    expect(html).toContain("<title>Mantle AI: local LLM workspace</title>");
    expect(html).toContain('<link rel="icon" type="image/svg+xml" href="/favicon.svg" />');
    expect(html).toMatch(/<meta\s+name="description"\s+content="[^"]+"/);
    expect(html).toContain('<meta name="referrer" content="no-referrer" />');
  });

  it("gets the CSP meta tag at build time", () => {
    expect(injectCsp(html, "http://127.0.0.1:8000")).toContain(
      '<meta http-equiv="Content-Security-Policy"',
    );
  });
});
