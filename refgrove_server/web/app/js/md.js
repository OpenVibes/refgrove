// Safe Markdown renderer for notes and Ask answers (marked + DOMPurify).

import { marked } from "../vendor/marked.js";
import DOMPurify from "../vendor/purify.js";
import { h } from "./ui.js";

marked.setOptions({ gfm: true, breaks: true });

DOMPurify.addHook("afterSanitizeAttributes", (node) => {
  if (node.tagName === "A") {
    const href = node.getAttribute("href") || "";
    if (!href.startsWith("#")) {
      node.setAttribute("target", "_blank");
      node.setAttribute("rel", "noopener noreferrer");
    }
  }
  if (node.tagName === "IMG") {
    const src = node.getAttribute("src") || "";
    if (!/^(data:|\/)/.test(src)) {
      const a = document.createElement("a");
      a.href = src || "#";
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = node.getAttribute("alt") || "image";
      node.replaceWith(a);
    }
  }
});

export function renderMarkdownHtml(text) {
  const raw = marked.parse(text || "");
  return DOMPurify.sanitize(raw, {
    USE_PROFILES: { html: true },
    FORBID_TAGS: ["style", "form", "input", "button", "textarea", "select", "iframe"],
    FORBID_ATTR: ["style", "class", "id"],
  });
}

export function markdownEl(text, cls = "md") {
  return h("div", { class: cls, html: renderMarkdownHtml(text) });
}
