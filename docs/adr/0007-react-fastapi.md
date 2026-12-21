# Build the browser interface separately and deploy it with FastAPI

Use React and TypeScript with Vite instead of the planned NiceGUI interface. A typed client based
on FastAPI's OpenAPI schema lets the browser evolve independently of the Python service. This adds
a frontend build and contract checks, but does not require another production service.

## Consequences

Build static assets in a separate image stage. Serve them and the JSON API from one origin in one
runtime image. Keep identity callbacks, cookie sessions, authorization, privacy filtering and
booking decisions on the server. No Vite server, Node runtime or browser-held provider tokens are
required in production.

Verify the packaged browser routes and API together. Keep the existing Pocket ID and health routes
reachable without interference from frontend navigation. The decision concerns the target design;
the current sign-in landing page is not the finished administration interface.
