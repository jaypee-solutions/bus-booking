---
type: Decision
title: Resource booking platform
description: Resource boundaries, Sportbus launch scope and browser deployment.
tags: [resource, frontend, deployment]
timestamp: "2026-12-20T00:00:00Z"
sources:
  - id: resources
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/adr/0006-exclusive-resources.md
    title: Reserve one exclusive resource per booking
  - id: frontend
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/adr/0007-react-fastapi.md
    title: Build the browser interface separately and deploy it with FastAPI
---

# Resource booking platform

One installation serves one organization. Each booking exclusively reserves one resource.
Overlaps conflict only within that resource. The [first deployment](launch-and-migration.md)
provisions only the Sportbus; a room is a test case, not launch inventory.[^resources]

The planned React and TypeScript frontend uses Vite and a typed FastAPI contract. Serve the
compiled files and API from one image and origin. Enforce [visibility](access-and-visibility.md)
on the server, not by hiding fields in the browser.[^frontend]

[^resources]: Reserve one exclusive resource per booking
[^frontend]: Build the browser interface separately and deploy it with FastAPI
