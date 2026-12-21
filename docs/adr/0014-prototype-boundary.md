# Keep booking simulations outside the deployed application

Share design tokens and native controls with the real status page. Keep synthetic roles, data,
submissions and their browser journeys on a separate [prototype branch](https://github.com/jaypee-solutions/resource-booking/tree/088db5c93f/frontend).
This requires a separate checkout for review, but no production flag can expose a simulated
confirmation. The packaged browser check rejects prototype paths.

The [design review](https://github.com/jaypee-solutions/resource-booking/issues/21#issuecomment-7909111107)
identifies A (Tagesplan) as the preferred layout, not an accessibility sign-off. Implement real
booking screens against the authorized API only after review. Recheck keyboard, touch and
WCAG 2.2 AA with real flows; automated scans alone cannot establish conformance.
