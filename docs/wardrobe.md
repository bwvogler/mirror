# Wardrobe: today's outfit

An optional fourth view that shows today's outfit from
[Wardrowbe](https://github.com/Anyesh/wardrowbe), a self-hosted closet app. Wardrowbe keeps the
clothes, learns preferences and picks the outfit with its own model; the mirror only shows the
result and passes on a yes or no.

<img src="outfit.png" width="320" alt="The outfit view">

**Status.** Written against Wardrowbe's source and tested against a stand-in for its API. It has
not yet been run against a real Wardrowbe server, so expect to find a rough edge on first use.
Try `http://<host>:8080/demo?view=outfit` to see the view with sample data.

## What it does

- **Shows** the outfit Wardrowbe has for today: one you already accepted, otherwise the newest
  open suggestion (including the one from Wardrowbe's daily notification, if you use that).
- **Asks for one** if the day has none, but only once someone opens the outfit view, because a
  suggestion costs a minute or so of model time. The view says "Choosing an outfit…" meanwhile.
  Set `suggest = false` to only ever show what Wardrowbe made by itself.
- **Thumbs up** marks it accepted in Wardrowbe. **Thumbs down** rejects it and asks for another.
  Both feed Wardrowbe's learning. Wearing, washing and ratings stay in Wardrowbe's own app.
- Item pictures are fetched by this service, so the Mirror itself never talks to Wardrowbe and
  nothing about Wardrowbe needs to be reachable from it.

## Opening the view

- **Gesture:** from today, sweep an open palm **left** once (the outfit sits after "this week",
  so it is one step back). It stays up for `view_seconds` (5 minutes), then returns to today.
- **Without the camera:** `curl -X POST http://<host>:8080/control/view/outfit`, and
  `.../control/outfit/accept` or `.../control/outfit/reject` to answer. These make handy phone
  shortcuts.

## Setup

1. **Run Wardrowbe** by its own README (Docker Compose), on this host or another machine, and
   add at least a handful of clothes from a phone. It will not suggest outfits from an almost
   empty closet.
2. **Point the mirror at Wardrowbe's backend** (port 8000 by default, not the web page on 3000)
   in `config.toml`:
   ```
   [wardrobe]
   enabled = true
   base_url = "http://localhost:8000"
   email = "her-login@example.com"   # the account whose closet is shown
   ```
3. **Sign-in.** Wardrowbe has no API keys; a client signs in as a person and gets a token that
   lasts 7 days. The mirror signs in again by itself when it can:

   | How Wardrowbe is set up | What the mirror needs |
   | --- | --- |
   | Development login (`DEBUG=true`, its simple email login) | Only `email`, spelled exactly as typed on Wardrowbe's login page. |
   | Forward-auth (TinyAuth, Authelia) | `email`, `user = "<her proxy username>"`, and `WARDROWBE_FORWARD_AUTH_SECRET` in `.env` set to Wardrowbe's `FORWARD_AUTH_SECRET`. The mirror must reach the backend directly, not through the proxy. |
   | OIDC only | No unattended sign-in is possible. Paste a session token into `WARDROWBE_TOKEN` in `.env`; it stops working after 7 days. |

   With development login anyone on the network can sign in to Wardrowbe as anyone, which is
   Wardrowbe's own trade-off, not something the mirror adds. The forward-auth secret is as
   powerful as a password for every Wardrowbe account: keep it in `.env` only.
4. **Restart** the service and open the view.

## Troubleshooting

| You see | Cause |
| --- | --- |
| No outfit view at all | `enabled = false`, or neither `email` nor `WARDROWBE_TOKEN` is set. The log says so at start. |
| "Wardrobe unavailable" | Wardrowbe did not answer, or refused the sign-in. Check `base_url` with `curl <base_url>/api/v1/health`, then the log line starting `wardrobe failed`. |
| "No outfit yet. Add more clothes in Wardrowbe." | Wardrowbe refused to suggest: too few tagged items, or its AI is switched off. Not asked again until tomorrow or a restart. |
| "Choosing an outfit…" for minutes | Wardrowbe's model is slow. Raise `timeout_seconds` or use a faster model there. |
| "No outfit chosen for today" | `suggest = false` and Wardrowbe has nothing for today. |
| A new, empty account appeared in Wardrowbe | `email` does not match the login she uses. |
| Empty boxes instead of pictures | The item has no picture in Wardrowbe, or fetching it failed (see the log). |
