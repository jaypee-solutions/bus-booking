import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createRootRoute, createRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import { createRoot } from 'react-dom/client'
import { Calendar } from './Calendar'
import { Discovery, ResourcePage } from './Discovery'
import { de } from './de'
import { cleanDrafts } from './draft'
import { History } from './History'
import { InventoryPage } from './InventoryPage'
import { SessionPanel } from './SessionPanel'
import { StartPage } from './StartPage'
import './style.css'

cleanDrafts()
const layout = createRootRoute()
function home() {
  return (
    <StartPage>
      <a className="block py-4 font-semibold" href="/calendar">
        {de.calendar}
      </a>
      <Discovery />
      <SessionPanel />
    </StartPage>
  )
}
const detail = createRoute({
  getParentRoute: () => layout,
  path: '/resources/$slug',
  component: () => <ResourcePage slug={detail.useParams().slug} />,
})
const router = createRouter({
  routeTree: layout.addChildren([
    createRoute({ getParentRoute: () => layout, path: '/', component: home }),
    createRoute({ getParentRoute: () => layout, path: '/status', component: home }),
    createRoute({
      getParentRoute: () => layout,
      path: '/resources',
      component: () => <InventoryPage />,
    }),
    createRoute({ getParentRoute: () => layout, path: '/calendar', component: Calendar }),
    createRoute({ getParentRoute: () => layout, path: '/bookings', component: History }),
    detail,
  ]),
})

// A restored document can predate logout, a revoked grant or a publication change.
window.addEventListener('pageshow', (event) => {
  if (event.persisted) window.location.reload()
})

const root = document.getElementById('root')
if (!root) throw new Error('Missing application root')
createRoot(root).render(
  <QueryClientProvider client={new QueryClient()}>
    <RouterProvider router={router} />
  </QueryClientProvider>,
)
