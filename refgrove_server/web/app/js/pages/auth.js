// Auth & First-run setup: Sign in, Create owner account, and the one-question online lookup choice.

import { post, patch } from "../api.js";
import { state } from "../state.js";
import { h, fill, btn, input, field, toast, icon } from "../ui.js";

export function renderAuth(mount, { mode, onAuthed, navigate }) {
  const minLen = state.authState?.password_min || 10;
  const needsOwner = !!state.authState?.needs_owner;
  const openReg = state.authState?.registration === "open";
  let effectiveMode = mode || (needsOwner ? "register-owner" : "login");

  const card = h("div.auth-card");
  fill(mount, h("div.auth-wrap", card));

  const brand = h("div.auth-brand",
    h("img", { src: "./icon.svg", alt: "" }),
    h("div",
      h("div.name", "Refgrove"),
      h("div.tagline", "Every paper near its kin.")));

  function draw() {
    if (effectiveMode === "register-owner" || (effectiveMode === "register" && (needsOwner || openReg))) {
      drawRegister({ isOwner: needsOwner });
      return;
    }
    drawLogin();
  }

  function drawLogin() {
    const emailIn = input({ type: "email", placeholder: "you@example.com", autocomplete: "email", autofocus: true });
    const passIn = input({ type: "password", placeholder: "Password", autocomplete: "current-password" });
    const errEl = h("div.err-text", { style: { fontSize: "13px" }, hidden: true });
    const submitBtn = btn("Sign in", null, "primary", null, { type: "submit" });

    const form = h("form.stack-v", {
      onsubmit: async (e) => {
        e.preventDefault();
        errEl.hidden = true;
        submitBtn.disabled = true;
        try {
          const r = await post("/auth/login", { email: emailIn.value.trim(), password: passIn.value, device: "Web browser" });
          onAuthed(r.user);
        } catch (err) {
          errEl.textContent = err.message;
          errEl.hidden = false;
        } finally {
          submitBtn.disabled = false;
        }
      },
    },
      field("Email", emailIn),
      field("Password", passIn),
      errEl,
      submitBtn);

    fill(card, brand,
      h("h2", "Sign in"),
      form,
      openReg ? h("div.mut", { style: { fontSize: "13px" } },
        "No account yet? ",
        h("a.link", { href: "#/register", onclick: (e) => { e.preventDefault(); effectiveMode = "register"; draw(); } }, "Create one")) : null);
  }

  function drawRegister({ isOwner = false } = {}) {
    const emailIn = input({ type: "email", placeholder: "you@example.com", autocomplete: "email", autofocus: true });
    const nameIn = input({ placeholder: "Your name", autocomplete: "name" });
    const passIn = input({ type: "password", placeholder: `At least ${minLen} characters`, autocomplete: "new-password" });
    const errEl = h("div.err-text", { style: { fontSize: "13px" }, hidden: true });
    const submitBtn = btn(isOwner ? "Create owner account" : "Create account", null, "primary", null, { type: "submit" });

    const form = h("form.stack-v", {
      onsubmit: async (e) => {
        e.preventDefault();
        errEl.hidden = true;
        if (passIn.value.length < minLen) {
          errEl.textContent = `Password must be at least ${minLen} characters.`;
          errEl.hidden = false;
          return;
        }
        submitBtn.disabled = true;
        try {
          const r = await post("/auth/register", {
            email: emailIn.value.trim(),
            name: nameIn.value.trim() || undefined,
            password: passIn.value,
          });
          if (isOwner) {
            drawFirstRunLookup(r.user);
          } else {
            toast("Account created.");
            onAuthed(r.user);
          }
        } catch (err) {
          errEl.textContent = err.message;
          errEl.hidden = false;
        } finally {
          submitBtn.disabled = false;
        }
      },
    },
      field("Email", emailIn),
      field("Name", nameIn),
      field("Password", passIn, `At least ${minLen} characters.`),
      errEl,
      submitBtn);

    fill(card, brand,
      h("h2", isOwner ? "Create the owner account" : "Create account"),
      isOwner ? h("p.mut", { style: { fontSize: "13px" } }, "One owner per Refgrove server. Registration closes once this account is created.") : null,
      form,
      !isOwner ? h("div.mut", { style: { fontSize: "13px" } },
        "Already have an account? ",
        h("a.link", { href: "#/login", onclick: (e) => { e.preventDefault(); effectiveMode = "login"; navigate("/login"); draw(); } }, "Sign in")) : null);
  }

  function drawFirstRunLookup(user) {
    const errEl = h("div.err-text", { style: { fontSize: "13px" }, hidden: true });
    const finish = async (online) => {
      errEl.hidden = true;
      yesBtn.disabled = true;
      noBtn.disabled = true;
      try {
        await patch("/settings", { online });
        state.settings.online = online;
        onAuthed(user);
      } catch (err) {
        errEl.textContent = err.message;
        errEl.hidden = false;
        yesBtn.disabled = false;
        noBtn.disabled = false;
      }
    };
    const yesBtn = btn("Yes, look papers up online", () => finish(true), "primary", "check");
    const noBtn = btn("No, stay completely offline", () => finish(false), "", "lock");

    fill(card, brand,
      h("h2", "Look papers up online?"),
      h("p.mut", { style: { fontSize: "13.5px", lineHeight: "1.55" } },
        "Sends titles and DOIs to Crossref, OpenAlex and arXiv, never the PDFs."),
      h("p.mut", { style: { fontSize: "12.5px" } },
        "Gives venues, years, DOIs, citation counts, and published versions of preprints. You can change this any time in Settings."),
      errEl,
      h("div.onboard-choice", yesBtn, noBtn));
  }

  draw();
}
