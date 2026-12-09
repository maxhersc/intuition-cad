# Sign-in and accounts for the model gateway — design note

> **2026-12-09:** Not needed as planned: since 2026-12-08 Intuition CAD is a local MCP server on the person's own Claude login and calls no model (`MCP_ONLY.md`), so there is no gateway to sign in to.

Status: **a plan, nothing built.** It answers one question from FRONTIER.md
§6.11: users do not bring API keys (Q12), every model call goes through
Intuition CAD's gateway, so the gateway has to know who is calling. Can that be
Google sign-in, and what does it take?

**Yes.** The app opens the system browser, the user signs in with Google, the
gateway ends up with a verified user id, and the app holds a short-lived
session token in the Keychain. A hosted auth service (recommended: Supabase
Auth) does the account part, so Intuition CAD does not build accounts.

Not in this note: what the gateway meters, what a plan costs, the privacy
policy, the model picker (MAX-34, MAX-36, MAX-37, MAX-35). Refs MAX-34.

## 1. What the user sees

- **First launch.** The onboarding's "Models" card (`OnboardingView.swift`,
  `ConnectScene`) today asks for an NVIDIA key. It becomes one button,
  **Continue with Google**. The system browser sheet opens, the user picks
  an account, the sheet closes and the card reads "Signed in as
  name@gmail.com. Models run in the cloud." No key field, no account form.
- **Settings.** A new **Account** tab (`SettingsView.swift`, beside General,
  Models, CAD): the email, a **Sign Out** button, and later the plan and usage
  (MAX-37, not here). Signed out, the tab shows the same Google button.
- **Sign out.** Deletes the Keychain items and tells the bridge to forget the
  token. Designs, projects and `.athena` files are untouched; they are local.
  Anything that needs a model says "Sign in to continue".
- **Expired sign-in is a notice, never a failed run.** §6.11 already requires
  this. The session token is renewed in the background with the refresh token
  before it expires. If renewal fails (the user revoked access, or the
  refresh token is gone), the gateway answers 401, and the run does not end:
  it stops at the call that was refused, using the pause the app already has
  for a question, and the app shows "Your sign-in expired. Sign in again to
  continue." On sign-in the same call is made again. A run is never recorded
  as failed because of it.
- **Offline.** Being signed in is local state, so the app opens and everything
  that needs no model works (open a design, hand edits, rewind, undo, export).
  A model call says "Can't reach Intuition CAD" and pauses the same way. A renewal
  that fails because the network is down is **not** a sign-out: only the
  server saying the refresh token is invalid is.
- **Developers keep `.env`.** If `NVIDIA_API_KEY` or `ANTHROPIC_API_KEY` is set,
  the provider switch uses it exactly as today and the app does not ask
  anyone to sign in (§6.11 point 5). The gateway is one more `Provider`, not
  the only one. Whether a shipped build shows the key field at all is Q-S4.

## 2. The flow, end to end

With a hosted auth service (§3 recommends Supabase), Google talks to the
service, not to Intuition CAD's code:

1. The user clicks **Continue with Google**. The app makes a random PKCE
   verifier and a `state`, and opens the auth service's authorize URL for
   Google in an `ASWebAuthenticationSession` (the system browser sheet).
2. The browser goes to Google. The user signs in and agrees. Google redirects
   to the **auth service's** `https` callback, with a code.
3. The auth service checks the code with Google and itself redirects to
   Intuition CAD's own URL scheme (`athena://auth-callback?code=…`).
   `ASWebAuthenticationSession` hands that URL back to the app.
4. The app checks `state`, and swaps the code plus the PKCE verifier for a
   **session**: an access token (short-lived) and a refresh token.
5. Both go to the **Keychain**, never to `.env`, the project folder or a log.
6. The app gives the access token to the Python bridge (a new bridge
   command, in memory only). The bridge builds the gateway `Provider`
   (below). Each model call sends the token; the gateway verifies it and
   knows the user.
7. Before it expires, and whenever the gateway answers 401, the app renews it
   with the refresh token and gives the bridge the new one.

Google never sees Intuition CAD's scheme and the app never sees Google's tokens.
Google's rule that desktop apps use a loopback redirect (§5) applies only
if Intuition CAD talks to Google itself, which this flow avoids.

**What the gateway stores about a user**: the minimum metering and billing
need, which is also what MAX-36 promises ("keeps what metering needs and
nothing else"):

- the auth service's user id (for Google that service keeps Google's `sub`,
  the stable id; never use the email as the key);
- the email, because billing and "who is this" need one address;
- the plan and the usage rows MAX-34 defines;
- **not** the name, photo, Google tokens, brief text, files or renders.

The `profile` scope (name and photo) is not needed for any of it (Q-S2).

**How the `Provider` presents the token.** FRONTIER.md §6.11 says the gateway
is an OpenAI-compatible `/v1`, so it is a `Provider` whose `base_url` is the
gateway (`providers.py`; `llm._get_client` builds `OpenAI(base_url=…,
api_key=…)` from it, `anthropic_client.build_client` the same for the
native SDK). Two small changes, no new call path:

- The key comes from the session token, not an environment variable. The
  provider's `api_key()` today reads `key_env`; the gateway provider reads
  one in-memory value the bridge sets and clears. Both SDKs send it as a
  bearer token. No provider key exists in the app, on disk or in the bridge.
- `llm._client` is built once and cached, so a renewed token needs a new
  client. The simplest design is to drop the cached client when the token
  changes. (The `openai` SDK may accept a callable for the key, which would
  avoid that; not checked, and not needed.)

A 401 from the gateway raises one named error that the harness turns into the
pause in §1; it must not reach the builder's retry loops, which would count
it as a failed attempt.

## 3. Build or buy

What the gateway needs is small: given a request, **which user is this**.
Everything else (login screens, Google's quirks, refresh, revoking, adding
more sign-in methods) is the cost of doing it ourselves.

| | Free tier | Next step | Google | App fit |
|---|---|---|---|---|
| **Supabase Auth** | 50,000 MAU | Pro $25/mo with 100,000 MAU, then $0.00325 per extra | Yes; its docs set up Google with a **Web application** OAuth client and the service's callback URL, and say desktop (macOS) uses that same setup | `supabase-swift` lists macOS 13+ and PKCE |
| **Clerk** | 50,000 MRU (retained users) | Pro from $25/mo ($20 annual), $0.02 per MRU past 50,000 | Its pricing page names Google as a social connection, within a cap of 3 on the free plan | `clerk-ios` lists macOS 14+; Google sign-in in it not confirmed |
| **WorkOS AuthKit** | first 1,000,000 MAU | $2,500/mo per further million | Social login included; Google not named on the page | no Swift SDK found; for native apps its docs point to the device flow |
| **Hand-rolled** | $0 | — | Google "Desktop app" client, loopback redirect, verify Google's ID token ourselves | everything is ours |

The first three are the real candidates; their prices are far past what
Intuition CAD needs for a long time, so **price does not decide**.

Hand-rolled is not hard for Google alone: verify the ID token against
Google's published keys (signature, `iss`, `aud`, `exp`, `nonce`), take
`sub`, make a user row, issue our own token, build refresh and revocation.
The next sign-in method is the same work again. That is the part to avoid.

**Recommendation: Supabase Auth.** Reasons, in order:

1. Smallest thing that works: Google is a setting, there is a Swift client for
   macOS with PKCE, and the access token is a JWT the gateway verifies from
   the service's published keys, so the gateway keeps **no session table** and
   needs no secret from the service. (That the keys are published that way
   is Supabase's design as I know it; confirm in slice 1.)
2. Apple and email link (§4) are switches in the same dashboard.
3. Clerk is comparable but its SDK floor is higher and its free count is of
   retained users; WorkOS has the best price and the least evidence of a
   native macOS path.

What it costs: the session token is the service's, not Intuition CAD's own, and the
app depends on its SDK. The exit stays open because the gateway verifies the
token in one function (slice 1) and the app talks to the service through one
class (`AccountModel`); our own issuer would change only those two.

## 4. Other sign-in methods, and Apple

- **Order**: Google first. **Email link** (no password) second, because
  someone without a Google account must be able to use Intuition CAD, and it needs
  an email sender, which the auth service provides. **Apple** third.
- **Is Apple required?** Not for the plan in the owner's notes: direct download
  with Sparkle (MAX-69), which is Developer ID signing plus notarization, not
  the App Store. Apple's guideline 4.8 (Login Services) says an app that uses
  Google or another third-party login for the user's primary account must
  also offer an equivalent login that limits data to name and email, lets the
  user hide the email, and does not track for advertising. Sign in with Apple
  is the usual answer. Sparkle's docs describe distribution on your own
  website; the guideline is App Review's. **If Intuition CAD ever goes to the Mac App
  Store, Apple becomes required** (and App Store payment rules would then
  matter for MAX-37; not checked). Whether 4.8 reaches a Developer ID build
  through notarization is unconfirmed (§8).
- Adding Apple later changes the Account tab and the auth service's settings,
  not the gateway: the gateway sees the same token shape.

## 5. What Google requires from us

Two situations, because they differ.

**With a hosted auth service (the recommendation).** One OAuth client of type
**Web application** in a Google Cloud project, with the service's callback URL
as the authorized redirect (Supabase's Google guide). The client id and
secret live in the auth service's dashboard, **never in the app**. The app
needs no Google registration at all.

**Hand-rolled.** An OAuth client of type **Desktop app**. PKCE (S256) is
required in practice, plus a `state`. For macOS Google recommends a
**loopback** redirect (`http://127.0.0.1:port`) and says custom URI schemes
are no longer supported for it. A loopback needs a local listener in the app,
which `ASWebAuthenticationSession` does not provide (it returns an `https` or
custom-scheme callback), so the app would need its own tiny listener and
`NSWorkspace.open`. Google says a desktop client cannot keep a secret; PKCE is
what protects the exchange.

**Consent screen and verification.** The scopes `openid`, `email` and `profile`
are the basic identity scopes. Google's help says an app that uses only
non-sensitive scopes is **not required to complete verification**; brand
verification (name and logo on the screen) is optional. In "Testing", users
need to be on a list and their access lapses after 7 days, **except** for
apps requesting only email, profile or openid, which are exempt; Google
lists "In production" as available to any Google account. The consent screen
still needs an app name, support email and, for production, a privacy policy
URL and home page, which MAX-36 has to supply first (details in §8).

## 6. Slices

Small, in this order. **Agent** = can be built and tested without the app, a
real account or a deployed service. **Owner** = only the owner can do it.
The gateway's language and host are MAX-34's call; the slices say "gateway
code" and are written to be moved.

| # | Slice | Who | How it is tested |
|---|---|---|---|
| 1 | **Token verifier**: one pure function, `verify(token, keys, now, audience, issuer)` returning a user id and email or a named refusal | Agent | Fixtures: a locally generated key pair signs valid, expired, wrong-audience, wrong-issuer, unsigned and tampered tokens; each refusal broken on purpose to see its test fail |
| 2 | **Gateway `Provider`**: the in-memory token, `api_key()` from it, cached client dropped on change, one named 401 error | Agent | A fake local `/v1` that checks the bearer header and answers 401; both SDK paths |
| 3 | **Bridge commands** `session` (set token) and `sign_out`, and the expired-sign-in pause and notice | Agent | A scripted run that gets a 401 at the third call, pauses, gets a new token and finishes; it is never recorded as failed |
| 4 | **No key in the bundle**: the test FRONTIER §6.11 asks for, searching for key patterns, broken on purpose by planting one | Agent | itself |
| 5 | **Keychain store** and the Account tab and Connect card in Swift | Agent writes, owner looks | Store and state model unit-tested; the views are only parsed (as `ParameterList.swift` was) and never seen until the owner opens the app |
| 6 | **Google Cloud project**, consent screen, Web OAuth client | Owner | — |
| 7 | **Create the auth service project**, switch Google on, record the URLs | Owner | — |
| 8 | **Deploy** the gateway with the service's keys URL (MAX-34) | Owner | — |
| 9 | **`AccountModel`**: `ASWebAuthenticationSession`, code exchange, renewal | Agent writes against a fake service; owner runs it once | Real flow only with 6–8 done; first live sign-in is the owner's |
| 10 | Email link, then Apple | Agent writes, owner configures | after 9 |

Slices 1–4 are the ones that carry the risk (a wrong token accepted, a key
shipped, a failed run on expiry) and need nothing outside the repo.

## 7. Questions for the owner

Each is a real decision; the recommended default is stated.

- **Q-S1. Hosted service or our own Google verification?** Default:
  **Supabase Auth** (§3). Alternative: hand-rolled Google only, accepting
  that Apple and email link are more of the same.
- **Q-S2. Which scopes?** Default: `openid email`, and show the email in
  Settings. `profile` would add a name and photo we would then be asked to
  explain in the privacy policy (MAX-36) for a nicer Settings tab. Google
  treats all three alike for verification.
- **Q-S3. Is Google-only enough for the first users?** Default: yes. Email
  link follows (§4) if someone cannot use Google; Apple only if the Mac App
  Store is ever chosen.
- **Q-S4. Does a shipped build still show the API-key field?** Q12 says users
  do not bring keys. Default: remove it from onboarding and Settings, keep
  the provider switch, and show it only when `.env` already holds a key.
- **Q-S5. May anyone sign in, or an invite list first?** Default: anyone,
  with the free plan's limits (MAX-37, Q15).
- **Q-S6. Who owns the Google Cloud project and the auth service account?**
  Default: one account used for Intuition CAD only, not a personal one, so the
  consent screen shows the right name.

## 8. Not verified

Facts used here and where they came from; **all retrieved 2026-10-28.**

- Google desktop client, PKCE, loopback recommended, custom schemes not
  supported, no client secret kept:
  https://developers.google.com/identity/protocols/oauth2/native-app
- ID-token checks (`iss`, `aud`, `exp`, `nonce`, JWKS, use `sub` not email):
  https://developers.google.com/identity/openid-connect/openid-connect
- Verification not required for non-sensitive scopes:
  https://support.google.com/cloud/answer/13463073
- Testing vs production, the exemption for email, profile and openid:
  https://support.google.com/cloud/answer/15549945
- Guideline 4.8 and its exemptions:
  https://developer.apple.com/app-store/review/guidelines/#sign-in-with-apple
- Supabase prices: https://supabase.com/pricing; Google setup (Web client,
  macOS the same): https://supabase.com/docs/guides/auth/social-login/auth-google;
  Swift platforms and PKCE: https://github.com/supabase/supabase-swift
- Clerk prices: https://clerk.com/pricing; platforms:
  https://github.com/clerk/clerk-ios
- WorkOS prices: https://workos.com/pricing; native flows:
  https://workos.com/docs/user-management/pkce
- Sparkle and your own website: https://sparkle-project.org/documentation/

**Could not confirm, and nothing above depends on it being true except where
said:**

- `ASWebAuthenticationSession` and macOS 10.15, the custom-scheme and `https`
  callback forms, and `prefersEphemeralWebBrowserSession`: Apple's page
  (https://developer.apple.com/documentation/authenticationservices/aswebauthenticationsession)
  returned only its title, so these come from general knowledge. Check before
  slice 9, including whether the scheme must be registered in the app's
  `Info.plist` (`gui/build-app.sh` writes it).
- That the service's access token is a JWT verifiable from published keys
  with no secret, its lifetime, and the refresh behaviour: Supabase's page was
  not read for this. Slice 1 has to confirm it from their docs first.
- Whether `supabase-swift` runs `signInWithOAuth` through
  `ASWebAuthenticationSession` on macOS: its reference page showed it for the
  code sample, but did not name the platforms. The README confirms macOS 13+,
  and notes it needs Xcode 26 and Swift 6.2.
- That Clerk's Swift SDK signs in with Google, and that Google is on WorkOS's
  free plan: neither page says so.
- Whether guideline 4.8 applies to a Developer ID, notarized macOS app. The
  page says its notarization marker concerns iOS and iPadOS; I could not
  find the macOS case.
- What a production consent screen asks for (privacy policy URL, home page,
  authorized domain) without verification: the help pages fetched did not
  list it. MAX-36 should assume it does.
- That MAX-69 (Sparkle) is decided: I have it from the owner's notes; there
  is no mention of Sparkle in the repo.
- The gateway's host and language: MAX-34's open question. Nothing here ran.
- This note has not been run, built or looked at. No account was created.
