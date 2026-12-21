# Keep booking simulations outside the deployed application

Share design tokens and native controls with the real status page. Keep synthetic roles, data,
submissions and their browser journeys on a separate [prototype branch](https://github.com/jaypee-solutions/resource-booking/tree/088db5c93f/frontend).
This requires a separate checkout for review, but no production flag can expose a simulated
confirmation. The packaged browser check rejects prototype paths.

The [design approval](https://github.com/jaypee-solutions/resource-booking/issues/21#issuecomment-7910232093)
selects A (Tagesplan) for keyboard and touch. Implement booking screens against the authorized
API. Recheck keyboard, touch and
WCAG 2.2 AA with real flows; automated scans alone cannot establish conformance.
