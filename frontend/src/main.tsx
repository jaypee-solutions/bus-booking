import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createRootRoute, createRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import { createRoot } from 'react-dom/client'
import { InventoryPage } from './InventoryPage'
import { SessionPanel } from './SessionPanel'
import { StartPage } from './StartPage'
import './style.css'

const layout = createRootRoute()
function home() {
  return (
    <StartPage>
      <SessionPanel />
    </StartPage>
  )
}
const detail = createRoute({
  getParentRoute: () => layout,
  path: '/resources/$slug',
  component: ResourcePage,
})
function ResourcePage() {
  const { slug } = detail.useParams()
  return <InventoryPage slug={slug} />
}
const router = createRouter({
  routeTree: layout.addChildren([
    createRoute({ getParentRoute: () => layout, path: '/', component: home }),
    createRoute({ getParentRoute: () => layout, path: '/status', component: home }),
    createRoute({
      getParentRoute: () => layout,
      path: '/resources',
      component: () => <InventoryPage />,
    }),
    detail,
  ]),
})

const root = document.getElementById('root')
if (!root) throw new Error('Missing application root')
createRoot(root).render(
  <QueryClientProvider client={new QueryClient()}>
    <RouterProvider router={router} />
  </QueryClientProvider>,
)
