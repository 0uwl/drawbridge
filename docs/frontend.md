# Frontend

Drawbridge's management UI is a Vue 3 + Vite single-page app in `frontend/`,
built at image-build time and baked into the same container as the Flask
backend — there is no separate frontend server, port, or process in
production. It talks to the existing JSON API documented in
[api.md](api.md) and sits behind the same `@login_required` sessions
described in [authentication.md](authentication.md).

## Layout

```
frontend/
├── index.html          ← Vite entry HTML
├── package.json
├── tsconfig.json        ← strict TS config for src/**/*.ts and *.vue
├── vite.config.js       ← build output path + dev-server proxy (see below)
├── public/
│   └── favicon.svg
└── src/
    ├── main.ts          ← mounts App, installs Pinia + Vue Router
    ├── App.vue          ← navbar shell + <router-view/>
    ├── style.css        ← Tailwind/DaisyUI entry point (see Styling below)
    ├── types.ts         ← shared domain types (API models, unions, ApiError)
    ├── api/             ← typed axios clients: client.ts (/api/v1), filesClient.ts (/files)
    ├── stores/          ← one Pinia store per domain; the only code that calls the API
    ├── components/      ← shared components
    ├── composables/     ← shared composition functions (polling)
    ├── utils/           ← formatting, file type and provisioning state helpers
    ├── router/          ← routes + the auth navigation guard
    └── views/           ← one component per page
```

`frontend/node_modules/` and `frontend/dist/` are gitignored and
dockerignored — never commit installed packages or build output.

## TypeScript

All of `src/` is TypeScript (`.ts` modules, `.vue` files use
`<script setup lang="ts">`) — new files should follow the same convention.
Shared types live in `src/types.ts`; components/stores import from there
rather than redefining a shape locally. `npm run type-check` runs
`vue-tsc --noEmit` and is part of CI (`.github/workflows/ci.yml`'s
`frontend` job).

`typescript` is pinned to `^6.0.3`, not the TypeScript 7 line, even though
TS7 has shipped stably as `typescript@7`: TS7's package dropped the classic
compiler-API surface (`lib/tsc`-style internals) that `vue-tsc` — the tool
that type-checks `.vue` SFCs — still depends on, so `vue-tsc --noEmit`
currently fails outright against `typescript@7` with
`ERR_PACKAGE_PATH_NOT_EXPORTED`. Revisit the pin once `vue-tsc`/
`@vue/language-tools` ship support for TS7's new API surface.

## Styling

The UI is styled with **Tailwind CSS v4** and **DaisyUI v5** components
(`table`, `btn`, `modal`, `navbar`, `alert`, `badge`, etc.).
Setup uses Tailwind v4's CSS-first configuration — no `tailwind.config.js`
or `postcss.config.js`:

- `vite.config.js` adds the `@tailwindcss/vite` plugin alongside `vue()`.
- `src/style.css` is just:
  ```css
  @import "tailwindcss";
  @plugin "daisyui";
  ```

DaisyUI v5 dropped several v4 classes without an error, so `form-control`,
`label-text`, `input-bordered`, `select-bordered`, `tabs-boxed` and `hover`
(on table rows) do nothing. Use `flex flex-col` labels, `tabs-box` and
`row-hover`.

## Dialogs

Every dialog uses `components/AppDialog.vue`. It opens with `showModal()`,
so the browser moves focus in, blocks the page behind, closes on Escape and
returns focus. A `<dialog :open>` does none of that, so don't use one. Put a
form's error inside its dialog, because the dialog covers the page.

## Device status

The Devices page derives each status in `utils/provisioningStates.ts`: the
active session's state if there is one, otherwise the newest provisioning log
entry. "No run recorded" also covers runs already purged by log retention.
A completed run reads "Config applied", not "Provisioned", because installing
images is disabled (see [architecture.md](architecture.md)).

## Saving and polling

A store that is polled keeps save state (`saving`, `saveError`) apart from
the state `list()` resets (`loading`, `error`). Otherwise the next poll
erases a save's error. A view can also copy the error into a local ref, as
the session cancel dialog does.

`usePolling` skips a tick while the previous one is still pending, so its
callback should return a promise. The `/api/v1` client times out after 30
seconds so a hung request can't stop polling. The files client has no
timeout, because image uploads run long. The device log store also merges
overlapping `poll()` calls, since Devices.vue calls it from more than one
place.

A table that has had no successful fetch yet shows "Loading…" or "could not
be loaded", not its empty message. Polled stores track this with `loaded`
(`hasFetched` in the device log store).

The client turns network failures, timeouts and error pages without a JSON
body into messages that say what to do next. A JSON `message` from the
server is shown as is.

## API access

API access stays centralized in the Pinia stores under `stores/` —
components call store actions and read store state, never import `axios`
directly.

## Why one container, no separate frontend server

The SPA is just static HTML/CSS/JS once built — there's no Node.js runtime
needed to *serve* it, only to *build* it. So:

- The Containerfile's first stage builds the frontend with Node and produces
  plain static files.
- Those files get copied into the Flask package's `static/` directory in
  the final image.
- Gunicorn (already running the Flask app — see [deployment.md](deployment.md))
  serves both the API and the SPA's static assets from the same process and
  port. No nginx, no second container, no extra port to publish or secure.

This matches the existing single-container, rootless-Podman, read-only-root
deployment model: the built assets are baked into the image like the rest
of the app code, not bind-mounted, and don't change unless the image is
rebuilt.

## Build output path

`vite.config.js` sets `build.outDir` to `../drawbridge/static` (relative to
`frontend/`, i.e. the Flask package's static folder) with `emptyOutDir:
true`. This one setting is what makes both of the following true without
any extra plumbing:

- Running `npm run build` locally always leaves `drawbridge/static/` ready
  to serve immediately — useful for checking the real build without
  spinning up a container.
- The Containerfile's frontend-build stage produces output at the exact
  path the final stage's `COPY --from=frontend-build` instruction expects.

## Flask integration (`drawbridge/main.py`)

`create_app()` passes `static_folder=None` to the `Flask()` constructor.
This disables Flask's *implicit* static route — if left enabled, it would
register its own rule on the same `/<path:filename>` URL pattern as the
catch-all route below, and having two rules competing for the same pattern
is exactly the kind of ambiguity worth avoiding outright rather than relying
on Werkzeug's tie-breaking.

Instead, a `FRONTEND_DIST` constant points directly at
`drawbridge/static/`, and a catch-all route (`serve_frontend()`) serves from
it:

- A request for a real built file (e.g. `/assets/index-abc123.js`) serves
  that file directly.
- Anything else (e.g. `/devices`, a client-side route with no matching
  file) falls back to `index.html`, so a hard refresh on a deep SPA route
  still works once client-side routing is added.
- This route is registered last in `create_app()`, but registration order
  doesn't actually matter: Werkzeug sorts routes by specificity, so a
  literal/blueprint route like `/api/provision-request` always matches ahead of
  the `/<path:path>` catch-all regardless of where each is added.
- If `drawbridge/static/` doesn't exist (frontend never built — the normal
  state during backend-only local dev, see below), requests here 404. That's
  expected and harmless; you're not meant to hit Flask directly for the UI
  in that mode.

## Development workflow

Two distinct workflows, depending on what you're changing:

**Frontend work (the common case) — `./dev.sh`:**

`dev.sh` builds and runs `Containerfile.dev` (Python + Node + Playwright,
not the production `Containerfile`), which starts both Flask (debug/reload)
and the Vite dev server (HMR) together inside the container, with the repo
bind-mounted in and `frontend/node_modules` backed by a named volume so
installed packages don't land in the host tree. No local Python/Node
install needed. Browse `http://localhost:5173` (Vite's dev server), not the
backend port directly.

Running the two dev servers by hand (no container) works the same way, if
preferred:

```bash
# terminal 1: the real backend
flask run --port ${DRAWBRIDGE_PORT:-8080}

# terminal 2: the frontend, with hot module reload
cd frontend
npm install   # first time only
npm run dev
```

Vite's `server.proxy` config forwards `/api`, `/files`, and `/health`
requests to `http://127.0.0.1:$DRAWBRIDGE_PORT` (default `8080` if unset —
see [deployment.md](deployment.md)), so the SPA calls the real Flask
backend while you get instant HMR for `.vue` component changes. `dev.sh`
exports `DRAWBRIDGE_PORT` before starting both processes (inside the
container or, when run by hand, in each terminal), so this matches
automatically.

For a real-browser check that frontend behavior actually renders as
expected (not just that the API returns the right status), see
`tests/browser-integration/README.md` — it runs a headless Chromium
against a live `dev.sh` session using the Playwright install already baked
into `Containerfile.dev`.

**Checking the fully-baked integration — build once, serve through Flask:**

```bash
cd frontend
npm run build      # writes straight into ../drawbridge/static
cd ..
flask run --port ${DRAWBRIDGE_PORT:-8080}
```

Browse `http://localhost:$DRAWBRIDGE_PORT` directly. This is the same code path
production uses (`serve_frontend` above), just without the container —
useful for confirming the catch-all route and built asset paths behave
before doing a full container build.

## Container build

The `Containerfile`'s first stage (`frontend-build`) builds the frontend; the
final stage copies the result into `drawbridge/static/`.

`npm ci` (not `npm install`) is used in the build stage for a reproducible
install from the lockfile. The final image never has Node.js in it — only
the static output survives into the runtime stage.
